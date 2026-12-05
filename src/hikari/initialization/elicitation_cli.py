"""CLI access to the same guided-intake services as the operator workbench."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.adaptation.ledger import KnowledgeLedger
from hikari.backends.base import ReasoningBackend
from hikari.demonstrations.episode_selection import TrainingSelection
from hikari.demonstrations.episodes import EpisodeAnnotations
from hikari.demonstrations.supervision import SupervisionKind, SupervisionRepresentation
from hikari.initialization.counterexamples import load_development_suite
from hikari.initialization.design_replay import DesignReplayCase
from hikari.initialization.design_review import (
    MAX_DESIGN_REVISIONS,
    DesignReviewOptions,
    methods_research_budget,
    methods_web_provider,
)
from hikari.initialization.domain_research import PublicResearchScope
from hikari.initialization.elicitation import MAX_ARTIFACT_BYTES, Elicitation
from hikari.initialization.elicitation_models import (
    IntakeInput,
    IntakeResource,
    IntakeSession,
    ProjectConventions,
    ScientistResponse,
)
from hikari.initialization.exploration import explore_intake
from hikari.initialization.guided import (
    approve_workflow_candidate,
    build_guided_workflow,
    require_current_intake_for_approval,
)
from hikari.initialization.hypothesis_generation import HYPOTHESIS_STRATEGIES
from hikari.initialization.service import InitializationOutcome
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry, PackageState
from hikari.projects.loader import load_project_package, package_digest
from hikari.workbench.shared import codex_backend


def add_intake_cli(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--workspace", required=True, type=Path)
    commands = parser.add_subparsers(dest="intake_command", required=True)
    commands.add_parser("start").add_argument("--intent", required=True, type=Path)
    conventions = commands.add_parser("conventions")
    conventions.add_argument("--project-id", required=True)
    conventions.add_argument("--metadata", type=Path)
    approve = commands.add_parser("approve")
    approve.add_argument("--package", type=Path, required=True)
    approve.add_argument("--actor", required=True)
    approve.add_argument("--rationale", required=True)
    approve.add_argument("--pilot", action="store_true")
    approve.add_argument("--workflow-review-digest", help="Reviewed digest from candidate-workflow-review.json")
    matrix = commands.add_parser("experiment", help="Run repeated episode and strategy comparisons in development replay")
    matrix.add_argument("session_id")
    matrix.add_argument("--spec", type=Path, required=True)
    matrix.add_argument("--project-name", required=True)
    matrix.add_argument("--output", type=Path, required=True)
    matrix.add_argument("--development-suite", type=Path, required=True)
    matrix.add_argument("--development-replay", type=Path, required=True)
    matrix.add_argument("--authorize-external-transfer", action="store_true")
    matrix.add_argument("--acknowledge-pilot-assumptions", action="store_true")
    matrix.add_argument("--training-annotations", type=Path)
    matrix.add_argument("--training-annotations-root", type=Path)
    matrix.add_argument("--authority", type=Path, help="Independent scientific authority for a fresh intake in each arm.")
    matrix.add_argument("--model", help="Select the Codex model for the research matrix.")
    for name in ("show", "history", "recover", "advance", "feasibility", "respond", "attach", "classify", "revise", "brief", "build",
                 "adopt-conventions", "explore"):
        command = commands.add_parser(name)
        command.add_argument("session_id")
        if name in {"advance", "feasibility", "build"}:
            command.add_argument("--authorize-external-transfer", action="store_true")
        if name in {"brief", "build"}:
            command.add_argument("--acknowledge-pilot-assumptions", action="store_true")
        if name in {"respond", "attach", "classify", "revise"}:
            command.add_argument("--metadata", required=True, type=Path)
        if name == "attach":
            command.add_argument("--file", required=True, type=Path)
        if name == "classify":
            command.add_argument("--resource-id", required=True)
        if name == "build":
            command.add_argument("--project-name", required=True)
            command.add_argument("--output", required=True, type=Path)
            command.add_argument("--max-design-revisions", type=int, choices=range(MAX_DESIGN_REVISIONS + 1),
                                 default=MAX_DESIGN_REVISIONS)
            methods = command.add_mutually_exclusive_group()
            methods.add_argument("--methods-replay", type=Path)
            methods.add_argument("--authorize-methods-web", action="store_true")
            methods.add_argument("--single-pass", action="store_true", help="Reproduce the legacy induction treatment.")
            command.add_argument("--design-case", type=Path, help="Optional bounded, development-only replay task.")
            command.add_argument("--design-corpus", type=Path, help="Replay corpus authorized for this design rehearsal.")
            command.add_argument("--development-suite", type=Path, help="Local labeled development cases for scoring drafts.")
            command.add_argument("--development-replay", type=Path, help="Authorized evidence corpus for the development suite.")
            command.add_argument("--candidate-population", type=int, choices=(2, 3),
                                 help="Compete reviewed candidates on the same authorized development replay.")
            command.add_argument("--hypothesis-strategy", choices=HYPOTHESIS_STRATEGIES, default="predefined",
                                 help="Choose how reviewed candidate directions are proposed.")
            command.add_argument("--episode-supervision", choices=("objective", "products", "grounded"),
                                 help="Choose historical evidence exposure for a controlled build.")
            command.add_argument("--supervision-representation", choices=tuple(SupervisionRepresentation),
                                 default=SupervisionRepresentation.EXCERPT)
            command.add_argument("--supervision-total-characters", type=int)
            command.add_argument("--supervision-artifact-characters", type=int)
            command.add_argument("--additional-supervision", action="append", choices=tuple(SupervisionKind), default=[])
            command.add_argument("--training-annotations", type=Path, help="Episode declarations bound to approved pair hashes.")
            command.add_argument("--training-annotations-root", type=Path, help="Local directory of declared episode sidecars.")
            command.add_argument("--max-training-episodes", type=int)
            command.add_argument("--episode-seed", type=int, default=0)
            command.add_argument("--research-scope", type=Path, help="Public topic, requested fields, domains and optional locales.")
            command.add_argument("--refresh-research-from", type=Path, metavar="APPROVED_BUILD_DIRECTORY",
                                 help="Version regional research from an approved workflow without rebuilding its methodology.")
        if name == "explore":
            command.add_argument("--query", required=True)
            source = command.add_mutually_exclusive_group(required=True)
            source.add_argument("--replay-corpus", type=Path)
            source.add_argument("--codex-web", action="store_true")
            command.add_argument("--authorize-external-transfer", action="store_true")
            command.add_argument("--allowed-domain", action="append", default=[])


def session_view(engine: Elicitation, session: IntakeSession) -> dict[str, Any]:
    feasibility = engine.current_feasibility(session)
    return {
        **session.model_dump(mode="json"), "readiness": session.readiness,
        "pending_resource_ids": session.pending_resource_ids,
        "newly_attached_resource_ids": engine.newly_attached_resource_ids(session),
        "planned_evidence_route": session.planned_evidence_route,
        "needs_evidence_route": session.needs_evidence_route,
        "needs_output_design": session.needs_output_design,
        "previous_feasibility": session.feasibility.model_dump(mode="json") if session.feasibility and not feasibility else None,
        "feasibility": feasibility.model_dump(mode="json") if feasibility else None,
        "feasibility_stale": session.feasibility is not None and feasibility is None,
        "questions": [item.model_dump(mode="json") for item in session.questions],
        "response_questions": engine.response_questions(session),
        "next_resource_requests": [item.model_dump(mode="json") for item in engine.resource_requests(session)],
        "history": engine.history(session.session_id),
    }


def _episode_annotations(args: argparse.Namespace) -> EpisodeAnnotations | None:
    if bool(args.training_annotations) != bool(args.training_annotations_root):
        raise ValueError("Supply both --training-annotations and --training-annotations-root.")
    return EpisodeAnnotations.model_validate_json(
        args.training_annotations.read_text(encoding="utf-8-sig"),
    ) if args.training_annotations else None


def run_intake_cli(args: argparse.Namespace, backend: ReasoningBackend | None) -> Any:
    command = args.intake_command
    if command == "approve":
        package = load_project_package(args.package)
        if not package.extensions.get("scientific_intent"):
            raise ValueError("Supply a candidate produced from a guided task brief.")
        require_current_intake_for_approval(Elicitation(args.workspace), package)
        registry = PackageLifecycleRegistry(Database(args.workspace.resolve() / "lifecycle.sqlite3"))
        return {"package_digest": approve_workflow_candidate(
            registry, package, actor=args.actor, rationale=args.rationale, pilot=args.pilot,
            workflow_review_digest=args.workflow_review_digest,
        )}
    if command in {"advance", "feasibility", "build", "experiment"} and args.authorize_external_transfer and backend is None:
        backend = codex_backend(args.workspace, authorized=True, model=getattr(args, "model", None))
    engine = Elicitation(args.workspace, backend)
    if command == "start":
        session = engine.start(IntakeInput.model_validate_json(args.intent.read_text(encoding="utf-8-sig")))
    elif command == "conventions":
        if args.metadata:
            proposed = ProjectConventions.model_validate_json(args.metadata.read_text(encoding="utf-8-sig"))
            return engine.confirm_conventions(args.project_id, proposed).model_dump(mode="json")
        return engine.conventions(args.project_id).model_dump(mode="json")
    elif command == "adopt-conventions":
        session = engine.adopt_conventions(args.session_id)
    elif command == "explore":
        session = engine.load(args.session_id)
        cache = args.workspace / "exploration" / session.session_id / str(session.revision)
        budget = AcquisitionBudget(max_requests=3, max_results=3, max_bytes=1_048_576)
        if args.codex_web:
            if not (args.authorize_external_transfer and session.intent.allow_live_evidence and args.allowed_domain):
                raise ValueError("Authorize live exploration in the workflow and choose approved domains.")
            provider = CodexWebSearchProvider(
                CodexWebConfig(external_transfer_authorized=True, allowed_domains=tuple(args.allowed_domain),
                               timeout_seconds=45),
                cache_root=cache, budget=budget,
            )
        else:
            provider = ReplayAcquisitionProvider(args.replay_corpus, cache_root=cache, budget=budget)
        return explore_intake(
            engine, session.session_id, query=args.query, provider=provider, authorized=args.authorize_external_transfer,
        )
    elif command == "advance":
        session = engine.advance(args.session_id, authorized=args.authorize_external_transfer)
    elif command == "feasibility":
        session = engine.assess_feasibility(args.session_id, authorized=args.authorize_external_transfer)
    elif command == "recover":
        session = engine.recover(args.session_id)
    elif command == "respond":
        session = engine.respond(
            args.session_id, ScientistResponse.model_validate_json(args.metadata.read_text(encoding="utf-8-sig")),
        )
    elif command == "attach":
        metadata = IntakeResource.model_validate_json(args.metadata.read_text(encoding="utf-8-sig"))
        with args.file.open("rb") as stream:
            session = engine.attach(args.session_id, metadata, stream.read(MAX_ARTIFACT_BYTES + 1))
    elif command == "classify":
        metadata = IntakeResource.model_validate_json(args.metadata.read_text(encoding="utf-8-sig"))
        session = engine.classify(args.session_id, args.resource_id, metadata.roles, transfer_allowed=metadata.transfer_allowed)
    elif command == "revise":
        metadata = IntakeInput.model_validate_json(args.metadata.read_text(encoding="utf-8-sig"))
        session = engine.revise(args.session_id, objective=metadata.objective,
                                downstream_use=metadata.downstream_use, context=metadata.context,
                                allow_live_evidence=metadata.allow_live_evidence,
                                require_complete_rows=metadata.require_complete_rows,
                                desired_deliverables=metadata.desired_deliverables)
    elif command == "brief":
        return engine.brief(
            args.session_id, acknowledge_pilot_assumptions=args.acknowledge_pilot_assumptions,
        ).model_dump(mode="json")
    elif command == "experiment":
        from hikari.application.experiment_matrix import (
            ExperimentMatrixSpec,
            run_experiment_matrix,
        )
        from hikari.application.isolated_intake import ExperimentAuthority

        if backend is None or not args.authorize_external_transfer:
            raise ValueError("Explicitly authorize the reasoning provider before running a matrix.")
        report = run_experiment_matrix(
            ExperimentMatrixSpec.model_validate_json(args.spec.read_text(encoding="utf-8-sig")),
            engine=engine, session_id=args.session_id, project_name=args.project_name, authorized=True,
            acknowledge_pilot_assumptions=args.acknowledge_pilot_assumptions, output=args.output, backend=backend,
            development_suite=(load_development_suite(args.development_suite), args.development_replay),
            training_annotations=_episode_annotations(args), training_annotations_root=args.training_annotations_root,
            authority=ExperimentAuthority.model_validate_json(args.authority.read_bytes()) if args.authority else None,
        )
        return report.model_dump(mode="json")
    elif command == "build":
        if backend is None or not args.authorize_external_transfer:
            raise ValueError("Explicitly authorize the reasoning provider before building.")
        if bool(args.design_case) != bool(args.design_corpus) or (args.single_pass and args.design_case):
            raise ValueError("Design rehearsal requires both --design-case and --design-corpus and the reviewed induction path.")
        if bool(args.development_suite) != bool(args.development_replay) or (args.development_suite and (
                args.single_pass or args.design_case or args.refresh_research_from)):
            raise ValueError("Use --development-suite and --development-replay together on a new reviewed build.")
        development = (load_development_suite(args.development_suite), args.development_replay) if args.development_suite else None
        replay = (DesignReplayCase.model_validate_json(args.design_case.read_text(encoding="utf-8-sig")), args.design_corpus
                  ) if args.design_case else None
        cache = args.output.parent / (args.output.name + "-methods-cache")
        scope = PublicResearchScope.model_validate_json(args.research_scope.read_text(encoding="utf-8-sig")) if args.research_scope else None
        if scope is not None and not (args.authorize_methods_web or args.methods_replay):
            raise ValueError("Supply a frozen methods replay or explicitly authorize public web research for this scope.")
        refresh = None
        if args.refresh_research_from:
            if scope is None or replay is not None or args.single_pass:
                raise ValueError("A research refresh needs a public scope and a research provider.")
            source_directory = args.refresh_research_from
            prior = load_project_package(source_directory / "project-package.json")
            registry = PackageLifecycleRegistry(Database(args.workspace.resolve() / "lifecycle.sqlite3"))
            digest = package_digest(prior)
            try:
                descriptor = registry.describe(digest)
            except KeyError as exc:
                raise ValueError("Approve the source workflow in this workspace before refreshing its research.") from exc
            if descriptor.state not in {PackageState.APPROVED_SUPERVISED, PackageState.APPROVED_PILOT}:
                raise ValueError("Approve the source workflow in this workspace before refreshing its research.")
            refresh = InitializationOutcome(mode=engine.load(args.session_id).intent.mode, package=registry.load(digest),
                ledger=KnowledgeLedger.model_validate_json((source_directory / "knowledge-ledger.json").read_text(encoding="utf-8-sig")))
        provider = None
        if args.authorize_methods_web:
            provider = methods_web_provider(cache, scope)
        elif args.methods_replay is not None:
            provider = ReplayAcquisitionProvider(args.methods_replay, cache_root=cache,
                budget=methods_research_budget(scope))
        annotations = _episode_annotations(args)
        limits = {
            field: value for field, value in (
                ("supervision_total_characters", args.supervision_total_characters),
                ("supervision_artifact_characters", args.supervision_artifact_characters),
            ) if value is not None
        }
        selection = TrainingSelection(
            supervision=args.episode_supervision or "grounded",
            max_episodes=args.max_training_episodes, seed=args.episode_seed,
            additional_supervision=tuple(args.additional_supervision),
            supervision_representation=args.supervision_representation, **limits,
        ) if (args.episode_supervision or args.max_training_episodes is not None or args.episode_seed
              or args.additional_supervision or annotations is not None or limits
              or args.supervision_representation != SupervisionRepresentation.EXCERPT) else None
        outcome, _ = build_guided_workflow(
            engine, args.session_id, project_name=args.project_name, authorized=args.authorize_external_transfer,
            acknowledge_pilot_assumptions=args.acknowledge_pilot_assumptions, output=args.output, backend=backend,
            design_review_options=None if args.single_pass else DesignReviewOptions(max_revisions=args.max_design_revisions),
            research_provider=provider, design_replay=replay, development_suite=development, research_scope=scope, refresh_parent=refresh,
            candidate_population=args.candidate_population, hypothesis_strategy=args.hypothesis_strategy, training_selection=selection,
            training_annotations=annotations, training_annotations_root=args.training_annotations_root,
        )
        if refresh is not None:
            registry.register(outcome.package, parent_digest=outcome.parent_package_digest)
        return {
            "package": str(args.output / "project-package.json"), "version": outcome.package.package_version,
            "workflow_review": str(args.output / "candidate-workflow-review.json"),
            **({"candidate_archive": str(args.output / "candidate-archive.json")} if args.candidate_population else {}),
            **({"training_episodes": str(args.output / "training-episodes.json")} if (args.output / "training-episodes.json").is_file() else {}),
            **({"training_exposure": str(args.output / "training-exposure.json")} if selection is not None else {}),
            **({"induction_review": str(args.output / "induction-review.json")} if not args.single_pass else {}),
        }
    elif command == "history":
        return engine.history(args.session_id)
    else:
        session = engine.load(args.session_id)
    return session_view(engine, session)

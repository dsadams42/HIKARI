"""Form a candidate package from the latest scientist-reviewed intake revision."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hikari.adaptation.induced_rules import InductionSources
from hikari.adaptation.single_pass import SinglePassAdapter, _context
from hikari.backends.base import ReasoningBackend
from hikari.core.capabilities import IMPLEMENTED_CAPABILITIES
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ReasoningRequest, ReasoningResult
from hikari.demonstrations.episode_selection import (
    PreparedLearningView,
    TrainingCorpusChangedError,
    TrainingSelection,
    select_training_episodes,
    write_episode_receipts,
)
from hikari.demonstrations.episodes import EpisodeAnnotations, prepare_episodes
from hikari.demonstrations.ingestion import ingest_collection
from hikari.demonstrations.models import DemonstrationCollection
from hikari.demonstrations.preparation_report import write_preparation_report
from hikari.evidence.store import ArtifactStore
from hikari.initialization.brief import validate_task_brief
from hikari.initialization.design_review import (
    REVIEW_KEY,
    DesignReviewOptions,
    run_design_review,
)
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import (
    Dimension,
    Interpretation,
    ScientificIssue,
    ScientificTaskBrief,
)
from hikari.initialization.formulation import ProjectFormulationService
from hikari.initialization.historical_sources import (
    historical_evidence_changed,
    materialize_historical_pairs,
    reviewed_historical_corpus,
)
from hikari.initialization.hypothesis_generation import HypothesisStrategy
from hikari.initialization.material_review import (
    HistoricalPair,
    example_coverage,
    validated_historical_pairs,
)
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest
from hikari.initialization.service import (
    InitializationOutcome,
    ProjectInitializationService,
)
from hikari.initialization.workflow_feasibility import (
    reconcile_unplanned_calculations,
    require_candidate_workflow_review,
    review_candidate_workflow,
)
from hikari.initialization.workflow_plan_models import WorkflowFeasibilityReport
from hikari.projects.lifecycle import PackageLifecycleRegistry, PackageState
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage

if TYPE_CHECKING:
    from hikari.acquisition.base import AcquisitionProvider
    from hikari.initialization.counterexamples import DevelopmentSuite
    from hikari.initialization.design_replay import DesignReplayCase
    from hikari.initialization.domain_research import PublicResearchScope
    from hikari.initialization.elicitation_models import IntakeSession


_DEFAULT_DESIGN_REVIEW_OPTIONS = DesignReviewOptions()


class _ReviewedScopeBackend(ReasoningBackend):
    def __init__(
        self, engine: Elicitation, session: IntakeSession, backend: ReasoningBackend, *,
        training: DemonstrationCollection | None = None,
    ) -> None:
        self._engine = engine
        self._session = session
        self._backend = backend
        self._design_examples = _context(training, session.intent.output_design) if training is not None else None

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        self._engine.assert_current_transfer_scope(self._session)
        if self._design_examples is not None and request.request_id.startswith(("methods-", "formulation-", "critique-")):
            request = request.model_copy(update={
                "context": {**request.context, "controlled_historical_examples": self._design_examples},
            })
        result = self._backend.reason(request)
        self._engine.assert_current_transfer_scope(self._session)
        return result


def _demonstrations(
    engine: Elicitation, session: IntakeSession, root: Path, pairs: tuple[HistoricalPair, ...],
    reviewed_corpus: Path | None,
) -> DemonstrationCollection | None:
    if not pairs:
        return None
    source = reviewed_corpus
    if source is None:
        source = root / "demonstrations"
        materialize_historical_pairs(engine, pairs, source)
    return ingest_collection(source, root / "ingestion", project_id=session.intent.project_id)


def build_guided_workflow(
    engine: Elicitation,
    session_id: str,
    *,
    project_name: str,
    authorized: bool,
    acknowledge_pilot_assumptions: bool,
    output: Path,
    backend: ReasoningBackend,
    expected_revision: int | None = None,
    rebuild_of: ProjectPackage | None = None,
    design_review_options: DesignReviewOptions | dict[str, Any] | None = _DEFAULT_DESIGN_REVIEW_OPTIONS,
    research_provider: AcquisitionProvider | None = None,
    research_scope: PublicResearchScope | None = None,
    refresh_parent: InitializationOutcome | None = None,
    design_replay: tuple[DesignReplayCase, Path] | None = None,
    development_suite: tuple[DevelopmentSuite, Path | bytes] | None = None,
    progress: Callable[[str], None] = lambda _: None,
    candidate_population: int | None = None,
    hypothesis_strategy: HypothesisStrategy = "predefined",
    training_selection: TrainingSelection | None = None,
    training_annotations: EpisodeAnnotations | None = None,
    training_annotations_root: Path | None = None,
    expected_training_dataset_sha256: str | None = None,
    record_candidate_issues: bool = True,
    learning_view: PreparedLearningView | None = None,
) -> tuple[InitializationOutcome, ScientificTaskBrief]:
    if not authorized:
        raise ValueError("Explicitly authorize transferring the selected intake material before building a workflow.")
    session = engine.load(session_id)
    if expected_revision is not None and session.revision != expected_revision:
        raise ValueError("The approved intake revision changed. Review its files before building a workflow.")
    pairs = validated_historical_pairs(engine, session)
    if learning_view is not None and (
        pairs or any(option is not None for option in (
            rebuild_of, training_selection, training_annotations, training_annotations_root,
            expected_training_dataset_sha256, refresh_parent, research_provider, research_scope,
        ))
    ):
        raise ValueError("An isolated learning view cannot be combined with inherited training or research.")
    brief = engine.brief(session_id, acknowledge_pilot_assumptions=acknowledge_pilot_assumptions)
    if brief.revision != session.revision:
        raise ValueError("The approved intake revision changed. Review its files before building a workflow.")
    validate_task_brief(brief, brief.intent.project_id)
    if brief.intent.require_complete_rows and design_review_options is None:
        raise ValueError("The scientist requires complete-row discovery. Use a reviewed workflow build.")
    if development_suite is not None and (design_review_options is None or refresh_parent is not None):
        raise ValueError("A development suite requires a new reviewed induction build.")
    if (development_suite is not None and brief.feasibility is not None
            and brief.feasibility.proposal.evidence_mode == "live"
            and any(item.requires_bounded_pilot for item in brief.unresolved)):
        raise ValueError("Choose the replay evidence route to fit a workflow with provisional pilot assumptions.")
    if session.project_conventions != engine.conventions(session.intent.project_id):
        raise ValueError("Adopt the latest shared project conventions and reassess before building.")
    if refresh_parent is not None:
        prior = refresh_parent.package
        intent = prior.extensions.get("scientific_intent", {})
        if not (research_scope and research_scope.localities and research_provider and design_review_options is not None
                and prior.regional_discovery_policy is not None
                and prior.project_id == brief.intent.project_id
                and intent.get("brief_sha256") == hashlib.sha256(brief.model_dump_json().encode()).hexdigest()):
            raise ValueError("Refresh research from the same reviewed scientific brief, an existing regional policy, and a new public research scope.")
    if candidate_population is None and hypothesis_strategy != "predefined":
        raise ValueError("Choose a hypothesis strategy only for candidate competition.")
    if candidate_population is not None and (
        candidate_population not in {2, 3} or design_review_options is None or development_suite is None
        or any(value is not None for value in (research_provider, research_scope, design_replay, refresh_parent))
    ):
        raise ValueError("Candidate competition needs two or three families, a frozen development suite and a reviewed build.")
    if training_selection is not None and (
        (not pairs and training_selection.supervision != "objective") or refresh_parent is not None
    ):
        raise ValueError("Choosing training supervision requires historical pairs and a new build.")
    if (training_annotations is None) != (training_annotations_root is None) or (
        training_annotations is not None and (training_selection is None or not pairs)
    ):
        raise ValueError("Separate episode annotations require a directory, approved historical pairs and a training selection.")
    if training_selection is not None and training_selection.additional_supervision and training_annotations is None:
        raise ValueError("Choose declared supervision with an episode annotations file and directory.")
    supporting = engine.supporting_materials(session, include_historical=False)
    output.mkdir(parents=True, exist_ok=False)
    # Record the exact reviewed brief even if preparation or reasoning subsequently fails.
    (output / "scientific-task-brief.json").write_text(brief.model_dump_json(), encoding="utf-8")
    fields = example_coverage(session, pairs)["scope_fields"]
    if learning_view is None:
        reviewed_corpus, evidence_digest = reviewed_historical_corpus(engine, session, pairs)
        collection = _demonstrations(engine, session, output, pairs, reviewed_corpus)
    else:
        collection, evidence_digest = learning_view.collection, None
        fields = session.intent.example_scope_fields or ()
    if collection is not None and fields:
        collection = collection.model_copy(update={
            "metadata": {**collection.metadata, "example_scope_fields": fields},
        })
    exposure = learning_view.exposure if learning_view is not None else None
    training_store = ArtifactStore(output / "ingestion" / "artifacts") if pairs and collection is not None else None
    manifest = prepare_episodes(
        collection, annotations=training_annotations, artifact_store=training_store,
        annotations_root=training_annotations_root,
    ) if pairs and collection is not None else None
    if manifest is not None and collection is not None:
        write_preparation_report(collection, manifest, output)
    if expected_training_dataset_sha256 is not None and (
        manifest is None or manifest.digest != expected_training_dataset_sha256
    ):
        raise TrainingCorpusChangedError("The historical training dataset changed during the experiment matrix.")
    if training_selection is not None and collection is not None and manifest is not None:
        assert training_store is not None
        collection, exposure = select_training_episodes(
            collection, manifest, training_selection, training_store,
        )
    if manifest is not None:
        write_episode_receipts(manifest, output, exposure)
    elif learning_view is not None:
        (output / "training-exposure.json").write_text(learning_view.exposure.model_dump_json(indent=2) + "\n", encoding="utf-8")
    # Both upload halves identify the pair only after preflight and successful ingestion.
    examples = collection.demonstrations if collection is not None else ()
    demonstrations = {
        (item.task_input.content_hash, item.task_output.content_hash): item.demonstration_id
        for item in examples if item.task_output is not None
    }
    historical_uploads = {}
    for pair in pairs:
        canonical = demonstrations.get((pair.task_input.sha256, pair.task_output.sha256))
        if canonical is not None:
            historical_uploads[pair.task_input.resource_id] = canonical
            historical_uploads[pair.task_output.resource_id] = canonical
    induction_sources = InductionSources(
        demonstration_ids=frozenset(item.demonstration_id for item in examples), historical_uploads=historical_uploads,
        context_artifact_ids=frozenset(item["artifact_id"] for item in supporting),
    )
    if collection is not None:
        mode = OnboardingMode.HYBRID if session.intent.objective else OnboardingMode.DEMONSTRATION_DRIVEN
    elif session.intent.mode is OnboardingMode.HYBRID and (supporting or session.intent.context):
        mode = OnboardingMode.HYBRID
    else:
        mode = OnboardingMode.OBJECTIVE_DRIVEN
    request = ProjectInitializationRequest(
        project_id=session.intent.project_id, project_name=project_name, mode=mode,
        objective=session.intent.objective or None, intended_downstream_use=session.intent.downstream_use or None,
        supplementary_context=session.intent.context or None,
        supporting_artifact_ids=tuple(item["artifact_id"] for item in supporting),
        demonstration_collection_id=collection.collection_id if collection else None,
    )
    capabilities = default_capability_registry()
    reviewed_backend = _ReviewedScopeBackend(engine, session, backend, training=collection if learning_view else None)
    lineage = hashlib.sha256(brief.intent.workflow_id.encode()).hexdigest()[:12]
    version = (f"{rebuild_of.package_version}-retry" if rebuild_of is not None
               else f"0.1.{brief.revision}-workflow-{lineage}")
    if learning_view is not None:
        version += "-study-" + hashlib.sha256(session.session_id.encode()).hexdigest()[:10]
    elif exposure is not None:
        version += "-exposure-" + hashlib.sha256(
            exposure.model_dump_json(exclude={"visible_episode_ids"}).encode(),
        ).hexdigest()[:10]
    if candidate_population is not None:
        run_id = hashlib.sha256(str(output.resolve()).encode()).hexdigest()[:12]
        version += f"-competition-{candidate_population}-{run_id}"
    if refresh_parent is not None:
        refresh_id = hashlib.sha256(str(output.resolve()).encode()).hexdigest()[:12]
        version = f"{refresh_parent.package.package_version}-research-{refresh_id}"

    def build(designer: ReasoningBackend, revision: int) -> InitializationOutcome:
        if refresh_parent is not None:
            prior = refresh_parent.package
            outcome = refresh_parent.model_copy(update={
                "parent_package_digest": package_digest(prior),
                "package": prior.model_copy(update={"extensions": {
                    key: value for key, value in prior.extensions.items() if key != REVIEW_KEY
                }}),
            })
        else:
            outcome = ProjectInitializationService(
                formulation_service=ProjectFormulationService(designer, capabilities),
                demonstration_adapter=SinglePassAdapter(designer, capabilities),
            ).initialize(
                request, collection=collection, supporting_materials=supporting, scientific_task_brief=brief,
                induction_sources=induction_sources,
            )
        if evidence_digest is not None and refresh_parent is None:
            package = outcome.package
            intent = package.extensions.get("scientific_intent", {})
            outcome = outcome.model_copy(update={"package": package.model_copy(update={"extensions": {
                **package.extensions, "scientific_intent": {**intent, "historical_evidence_sha256": evidence_digest},
            }})})
        if exposure is not None and learning_view is None:
            package = outcome.package
            intent = package.extensions.get("scientific_intent", {})
            outcome = outcome.model_copy(update={"package": package.model_copy(update={"extensions": {
                **package.extensions, "scientific_intent": {
                    **intent, "training_exposure": exposure.model_dump(mode="json", exclude={"visible_episode_ids"}),
                },
            }})})
        candidate_version = f"{version}-review-{revision}" if revision else version
        return outcome.model_copy(update={
            "package": outcome.package.model_copy(update={"package_version": candidate_version}),
            "ledger": outcome.ledger.model_copy(update={
                "assertions": tuple(item.model_copy(update={"project_package_versions": (
                    (*item.project_package_versions, candidate_version) if refresh_parent else (candidate_version,)
                )})
                                    for item in outcome.ledger.assertions),
            }),
        })

    if candidate_population is not None:
        from hikari.initialization.candidate_search import run_candidate_search

        assert development_suite is not None
        outcome = run_candidate_search(
            brief=brief, backend=reviewed_backend, output=output, options=DesignReviewOptions.model_validate(design_review_options),
            build=build, progress=progress, current_scope=lambda: engine.assert_current_transfer_scope(session),
            development_suite=development_suite, policy_owner="adaptation" if collection is not None else "formulation",
            population_size=candidate_population, hypothesis_strategy=hypothesis_strategy, training_view=collection,
        )
    elif design_review_options is not None:
        outcome = run_design_review(
            brief=brief, backend=reviewed_backend, options=(DesignReviewOptions(max_revisions=0) if refresh_parent
                                                          else DesignReviewOptions.model_validate(design_review_options)),
            output=output, build=build, progress=progress, research_provider=research_provider,
            current_scope=lambda: engine.assert_current_transfer_scope(session),
            design_replay=design_replay, development_suite=development_suite, research_scope=research_scope,
            research_refresh_of=package_digest(refresh_parent.package) if refresh_parent else None,
            policy_owner="adaptation" if collection is not None else "formulation",
        )
    else:
        if research_provider is not None or design_replay is not None or research_scope is not None:
            raise ValueError("Methods search and design rehearsal require reviewed induction.")
        outcome = build(reviewed_backend, 0)
    if outcome.formulation_report and record_candidate_issues:
        blockers = set(outcome.package.extensions.get("blocking_unresolved_issue_ids", ()))
        issues = tuple(
            ScientificIssue(
                issue_id=f"candidate-{hashlib.sha256(question.question_id.encode()).hexdigest()[:16]}",
                dimension=Dimension.METHOD, knowledge_type="methodological",
                requirement=question.unresolved_requirement, question=question.question, why=question.why_it_matters,
                severity="blocking", impact=question.priority,
                alternatives=tuple(Interpretation(interpretation=option, consequence=consequence)
                    for option, consequence in zip(
                        question.candidate_interpretations, question.downstream_consequences, strict=True,
                    )),
                resolution_mechanisms=("ask", "scientist_review"),
            )
            for question in outcome.formulation_report.clarification_questions
            if question.question_id in blockers
        )
        if issues:
            engine.add_candidate_issues(session_id, issues, expected_revision=brief.revision)
    engine.assert_current_transfer_scope(session)
    (output / "project-package.json").write_text(outcome.package.model_dump_json(indent=2), encoding="utf-8")
    (output / "knowledge-ledger.json").write_text(outcome.ledger.model_dump_json(indent=2), encoding="utf-8")
    review = review_candidate_workflow(outcome.package)
    if review is not None:
        (output / "candidate-workflow-review.json").write_text(
            json.dumps(review, indent=2, ensure_ascii=False), encoding="utf-8",
        )
        if review["blockers"]:
            outcome = outcome.model_copy(update={
                "formulation_report": outcome.formulation_report.model_copy(update={
                    "executable_with_current_capabilities": False, "safe_for_supervised_pilot": False,
                }) if outcome.formulation_report else None,
                "adaptation_report": outcome.adaptation_report.model_copy(update={
                    "executable_with_current_capabilities": False,
                }) if outcome.adaptation_report else None,
            })
    return outcome, brief


def repair_unplanned_calculation(
    outcome: InitializationOutcome, report: WorkflowFeasibilityReport,
) -> InitializationOutcome:
    """Version the local correction against the same verified scientific brief."""
    original = outcome.package
    if REVIEW_KEY in original.extensions:
        return outcome
    intent = original.extensions.get("scientific_intent", {})
    if (intent.get("feasibility_basis_sha256") != report.basis_sha256
            or intent.get("pre_induction_proposal") != report.proposal.model_dump(mode="json")):
        return outcome
    package = reconcile_unplanned_calculations(original, report.proposal)
    if package is original:
        return outcome
    version = f"{original.package_version}-repair"
    package = package.model_copy(update={"package_version": version})
    review = review_candidate_workflow(package)
    executable = review is not None and review["status"] == "ready_for_review"
    discarded = set(original.required_capabilities) - set(package.required_capabilities)
    reports = {}
    for name in ("formulation_report", "adaptation_report"):
        previous = getattr(outcome, name)
        if previous is not None:
            updates = {
                "required_capabilities": tuple(item for item in previous.required_capabilities if item not in discarded),
                "executable_with_current_capabilities": executable,
            }
            if name == "formulation_report":
                updates["safe_for_supervised_pilot"] = (
                    executable and not package.extensions.get("blocking_unresolved_issue_ids")
                    and not intent.get("blocking_before_pilot")
                )
            reports[name] = previous.model_copy(update=updates)
    return outcome.model_copy(update={
        "package": package, "parent_package_digest": package_digest(original), **reports,
        "ledger": outcome.ledger.model_copy(update={
            "assertions": tuple(item.model_copy(update={
                "project_package_versions": (*item.project_package_versions, version),
            }) for item in outcome.ledger.assertions),
        }),
    })


def approve_workflow_candidate(
    registry: PackageLifecycleRegistry, package: ProjectPackage, *, actor: str, rationale: str, pilot: bool = False,
    workflow_review_digest: str | None = None,
) -> str:
    if not actor.strip() or not rationale.strip():
        raise ValueError("Approval requires your reviewer name and rationale.")
    require_candidate_workflow_review(package, workflow_review_digest)
    intent = package.extensions.get("scientific_intent", {})
    if intent.get("intake_capability_gaps"):
        raise ValueError("Resolve the workflow capability gaps before approving execution.")
    if intent.get("blocking_before_pilot") or package.extensions.get("blocking_unresolved_issue_ids"):
        raise ValueError("Resolve the scientific questions marked as blocking before execution.")
    if intent.get("pilot_only") and not pilot:
        raise ValueError("This provisional methodology requires explicit supervised pilot approval.")
    digest = package_digest(package)
    try:
        state = registry.describe(digest)
    except KeyError:
        state = registry.register(package)
    if state.state is PackageState.CANDIDATE:
        state = registry.validate(digest, actor=actor, rationale=rationale)
    if state.state is PackageState.VALIDATED:
        available = set(IMPLEMENTED_CAPABILITIES)
        if package.location_resolution_policy is not None:
            available.add("geocoding")
        state = registry.mark_executable(digest, available_capabilities=available, actor=actor, rationale=rationale)
    if pilot:
        if state.state is PackageState.EXECUTABLE:
            registry.approve_pilot(digest, actor=actor, rationale=rationale, workflow_review_digest=workflow_review_digest)
        elif state.state is not PackageState.APPROVED_PILOT:
            raise ValueError("This version already has a different approval state. Review or revise it before choosing a pilot.")
    elif state.state in {PackageState.EXECUTABLE, PackageState.APPROVED_PILOT}:
        registry.approve(digest, actor=actor, rationale=rationale, workflow_review_digest=workflow_review_digest)
    registry.select_for_execution(digest, actor=actor, rationale=rationale)
    return digest


def require_current_intake_for_approval(engine: Elicitation, package: ProjectPackage) -> None:
    intent = package.extensions.get("scientific_intent", {})
    if intent.get("pre_induction_proposal") is None:
        return
    session = engine.load(intent["session_id"])
    feasibility = engine.current_feasibility(session)
    if feasibility is None or feasibility.basis_sha256 != intent["feasibility_basis_sha256"]:
        raise ValueError("Scientific intake changed after the preliminary feasibility check. Reassess and build a new draft.")
    if historical_evidence_changed(engine, session, intent.get("historical_evidence_sha256")):
        raise ValueError("Historical source evidence changed after drafting. Prepare a new draft before approval.")

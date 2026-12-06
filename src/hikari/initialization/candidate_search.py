"""Bounded competition among guided, independently scored workflow designs."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import ReasoningRequest, ReasoningResult
from hikari.initialization.active_elicitation import derive_active_elicitation
from hikari.initialization.candidate_comparison import (
    EvaluatedConfiguration,
    compare_configurations,
    configuration_components,
    configuration_digests,
    consequential_question_ids,
    unclassified_scientific_differences,
)
from hikari.initialization.candidate_evaluation import pareto_dominates
from hikari.initialization.counterexamples import (
    DevelopmentSuite,
    development_allows_review,
    record_development_inputs,
)
from hikari.initialization.design_replay import (
    snapshot_replay,
    validate_fixed_inputs,
    validate_replay_route,
)
from hikari.initialization.design_review import (
    REVIEW_KEY,
    DesignReviewOptions,
    review_binding,
    run_design_review,
)
from hikari.initialization.elicitation_models import ScientificTaskBrief
from hikari.initialization.hypothesis_generation import (
    PREDEFINED_HYPOTHESES,
    HypothesisStrategy,
    characterize_task,
    conditioned_hypotheses,
)
from hikari.initialization.workflow_feasibility import review_candidate_workflow
from hikari.projects.loader import (
    package_content_digest,
    package_digest,
    package_document,
)
from hikari.projects.models import ProjectPackage
from hikari.projects.output_design import OUTPUT_DESIGN_KEY

if TYPE_CHECKING:
    from hikari.demonstrations.models import DemonstrationCollection
    from hikari.initialization.service import InitializationOutcome


_MAX_FAMILY_REVISIONS = 1


class _CompetitionBackend(ReasoningBackend):
    def __init__(self, backend: ReasoningBackend) -> None:
        self.backend = backend
        self.hypothesis: dict[str, Any] = {}
        self.methods_request: ReasoningRequest | None = None
        self.methods_result: ReasoningResult | None = None
        self.learning_calls = 0
        self.execution_calls = 0

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        if request.request_id.startswith("methods-"):
            if self.methods_result is None:
                self.methods_request = request
                self.methods_result = self.backend.reason(request)
            elif request != self.methods_request:
                raise RuntimeError("Candidate families must share the exact methods request.")
            return self.methods_result
        if "reviewed_induction" in request.context:
            induction = {**request.context["reviewed_induction"], "candidate_hypothesis": self.hypothesis}
            request = request.model_copy(update={
                "context": {**request.context, "reviewed_induction": induction},
                "task_instructions": request.task_instructions + (
                    " Test the advisory candidate hypothesis where the approved workflow space supports it. "
                    "Prioritize approved requirements and the shared methods checks. Where this direction is "
                    "unsupported or conflicts with those requirements, preserve the requirements."
                ),
            })
            self.learning_calls += 1
        elif request.request_id.startswith("critique-"):
            self.learning_calls += 1
        else:
            self.execution_calls += 1
        return self.backend.reason(request)


def _write_json(path: Path, document: dict[str, Any]) -> None:
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(path)


def _behavior_digest(package: ProjectPackage) -> str:
    """Keep text seen by runtime reasoning, apart from nominal package identity."""
    payload = package_document(package)
    del payload["package_version"], payload["name"]
    payload["extensions"].pop(REVIEW_KEY, None)
    return package_content_digest(payload)


def _cost(entry: dict[str, Any]) -> tuple[int, int, int, int]:
    score = entry["development"]
    return (sum(case["provider_requests"] for case in score["cases"]),
            sum(case["reasoning_calls"] for case in score["cases"]),
            entry["configuration_size"]["operations"], entry["configuration_size"]["rules"])


def _performance(entry: dict[str, Any]) -> tuple[float | None, ...]:
    score = entry["development"]["scientific_evaluation"]
    return (
        score["correct_coverage"], score["appropriate_abstention"], score["completion_rate"],
        -score["technical_failure_rate"], -len(score["unstable_cases"]),
        -score["incorrect_abstention"] if score["incorrect_abstention"] is not None else None,
    )


def _dominates(left: dict[str, Any], right: dict[str, Any], *, graded: bool) -> bool:
    left_scores: tuple[float | int | None, ...] = _cost(left)
    right_scores: tuple[float | int | None, ...] = _cost(right)
    if graded:
        left_scores += tuple(-value if value is not None else None for value in _performance(left))
        right_scores += tuple(-value if value is not None else None for value in _performance(right))
    return pareto_dominates(left_scores, right_scores)


def _scored_verdict(score: dict[str, Any], *, graded: bool) -> dict[str, Any]:
    if not graded:
        return {"cases": [(case["passed"], case["failures"]) for case in score["cases"]]}
    return {"cases": [
        sorted(
            package_content_digest({key: repeat[key] for key in (
                "status", "correct_coverage", "appropriate_abstention", "incorrect_abstention", "integrity_failures",
            )})
            for repeat in case["replicates"]
        )
        for case in score["scientific_evaluation"]["cases"]
    ]}


def _unstable_behaviors(seen: dict[str, list[dict[str, Any]]], *, graded: bool) -> list[str]:
    unstable = []
    for digest, entries in seen.items():
        verdicts = {
            package_content_digest(_scored_verdict(score, graded=graded))
            for entry in entries if (score := entry["development"]) is not None
        }
        if len(verdicts) > 1:
            unstable.append(digest)
            for entry in entries:
                entry["decision"] = "unstable"
                entry["decision_reason"] = "identical_behavior_produced_inconsistent_development_verdicts"
    return unstable


def _admissible(package: ProjectPackage, brief: ScientificTaskBrief, brief_digest: str) -> bool:
    intent = package.extensions.get("scientific_intent", {})
    design = brief.intent.output_design
    requirements_preserved = True
    if design is not None:
        fields = {field.name: field.data_type for field in design.fields}
        actual_fields = {name: properties.get("type") for name, properties in package.output_schema["properties"].items()}
        required = set(package.coverage_objective.required_attributes
                       if package.coverage_objective else package.output_schema.get("required", ()))
        requirements_preserved = (
            package.extensions.get(OUTPUT_DESIGN_KEY) == design.model_dump(mode="json")
            and fields == actual_fields
            and all((field.name in required) == field.required for field in design.fields if field.required is not None)
        )
    review = review_candidate_workflow(package)
    return bool(
        review and not review["blockers"]
        and brief.feasibility and intent.get("pre_induction_proposal") == brief.feasibility.proposal.model_dump(mode="json")
        and intent.get("brief_sha256") == brief_digest
        and package.project_id == brief.intent.project_id
        and (not brief.intent.objective or package.objective == brief.intent.objective)
        and requirements_preserved
        and (not brief.intent.require_complete_rows or package.collection_policy is not None)
    )


def _archive_attempts(
    *, output: Path, directory: Path, family: dict[str, Any], trace: dict[str, Any],
    outcome: InitializationOutcome | None, seen: dict[str, list[dict[str, Any]]],
    evaluated: dict[str, EvaluatedConfiguration],
) -> dict[str, Any] | None:
    bound_attempt = None
    parent = None
    for attempt in trace["attempts"]:
        number = attempt["number"]
        candidate_id = f"{family['id']}-attempt-{number}"
        entry = {
            "candidate_id": candidate_id, "parent_id": parent, "decision": "design_failed",
            "decision_reason": "candidate_build_failed", "diagnostic": attempt.get("design_error"),
            "adaptation_cost": {
                "designer_reasoning_calls": len(attempt["designer_calls"]),
                "critique_reasoning_calls": int("review_call" in attempt),
            },
        }
        path = directory / f"candidate-attempt-{number}.json"
        if path.is_file():
            package = ProjectPackage.model_validate(json.loads(path.read_text(encoding="utf-8"))["candidate"])
            digest = package_digest(package)
            behavior = _behavior_digest(package)
            previous = seen.setdefault(behavior, [])
            compiled = attempt.get("compiled") or {}
            components = configuration_components(package, compiled)
            configuration_digest, component_digests = configuration_digests(components)
            development = attempt.get("development_evaluation")
            intent = package.extensions.get("scientific_intent", {})
            entry.update(
                package_artifact=str(path.relative_to(output)), package_digest=digest, package_version=package.package_version,
                configuration_digest=configuration_digest, component_digests=component_digests,
                ledger_artifact=str((directory / f"candidate-ledger-{number}.json").relative_to(output)),
                behavior_digest=behavior, duplicate_of=previous[0]["candidate_id"] if previous else None,
                supporting_demonstrations=package.demonstration_ids,
                supporting_supervision={key: intent[key] for key in (
                    "brief_sha256", "historical_evidence_sha256", "training_exposure",
                ) if key in intent},
                unresolved=[issue.model_dump(mode="json") for issue in package.unresolved],
                provisional_rule_ids=[rule.rule_id for rule in package.induced_scientific_rules if rule.confirmed_by is None],
                compilation_status=compiled.get("status"), compiler_blockers=compiled.get("blockers", []),
                development=development,
                configuration_size={"operations": len(compiled.get("operations", [])),
                                    "rules": len(package.declarative_rules) + (
                                        len(package.validation_policy.constraints) if package.validation_policy else 0)},
                decision="ineligible" if compiled.get("blockers") else "revised",
                decision_reason="compilation_blocked" if compiled.get("blockers") else "not_final_family_attempt",
            )
            if development is not None:
                requests, reasoning_calls, _, _ = _cost(entry)
                entry["execution_cost"] = {"provider_requests": requests, "reasoning_calls": reasoning_calls}
                evaluated[candidate_id] = (entry, package, components)
            if outcome is not None and digest == review_binding(outcome.package):
                bound_attempt = entry
                entry["reviewed_package_digest"] = package_digest(outcome.package)
            previous.append(entry)
            parent = candidate_id
        family["attempts"].append(entry)
    return bound_attempt


def run_candidate_search(
    *,
    brief: ScientificTaskBrief,
    backend: ReasoningBackend,
    output: Path,
    options: DesignReviewOptions,
    build: Callable[[ReasoningBackend, int], InitializationOutcome],
    progress: Callable[[str], None],
    current_scope: Callable[[], None],
    development_suite: tuple[DevelopmentSuite, Path | bytes],
    policy_owner: Literal["formulation", "adaptation"],
    population_size: int,
    hypothesis_strategy: HypothesisStrategy = "predefined",
    training_view: DemonstrationCollection | None = None,
) -> InitializationOutcome:
    """Compare up to three reflective families under the same frozen development supervision."""
    if type(population_size) is not int or not 2 <= population_size <= len(PREDEFINED_HYPOTHESES):
        raise ValueError("Candidate competition requires two or three design families.")
    if development_suite is None or brief.feasibility is None:
        raise ValueError("Candidate competition requires a frozen development suite and reviewed evidence route.")
    current_scope()
    suite = DevelopmentSuite.model_validate_json(development_suite[0].model_dump_json())
    route = brief.feasibility.proposal.evidence_mode
    validate_replay_route(route, (case.task for case in suite.cases))
    task = None
    if hypothesis_strategy == "task_conditioned":
        task = characterize_task(brief, training_view)
        hypotheses = [item.model_dump(mode="json") for item in conditioned_hypotheses(task)]
    elif hypothesis_strategy == "predefined":
        hypotheses = [{"id": identifier, "direction": direction} for identifier, direction in PREDEFINED_HYPOTHESES]
    else:
        raise ValueError("Unknown candidate hypothesis strategy.")
    root = output / "candidate-search"
    root.mkdir(parents=True, exist_ok=False)
    corpus = snapshot_replay(development_suite[1], root, strict_shape=True)
    frozen_replay = corpus.read_bytes()
    validate_fixed_inputs((case.task for case in suite.cases), frozen_replay)
    record_development_inputs(suite, corpus, output)
    inputs = json.loads((output / "development-inputs.json").read_text(encoding="utf-8"))
    brief_digest = hashlib.sha256(brief.model_dump_json().encode("utf-8")).hexdigest()
    revisions = min(options.max_revisions, _MAX_FAMILY_REVISIONS)
    archive = {
        "archive_version": "1.0.0", "strategy": "bounded_candidate_competition",
        "brief_sha256": brief_digest, "development_inputs": inputs,
        "environment": ("frozen_fixed_input_development_replay" if route == "local"
                        else "frozen_query_keyed_development_replay"), "population_size": population_size,
        "requested_revisions_per_family": options.max_revisions, "revisions_per_family": revisions,
        "status": "in_progress", "selection_criteria": [
            "normal guided scientific admissibility", "all frozen scientific development checks pass",
            "unresolved scientific disagreements across admissible candidates require scientist adjudication",
            "Pareto comparison of actual acquisition requests, reasoning calls, compiled operations and rule count",
        ],
        "selected_package_digest": None, "families": [],
    }
    graded = suite.evaluation is not None
    if suite.evaluation is not None:
        archive["evaluation_contract"] = suite.evaluation.model_dump(mode="json")
        archive["selection_criteria"][1] = "scientific integrity and frozen execution reliability floor"
        archive["selection_criteria"].append(
            "Pareto comparison of correct coverage, abstention, completion, technical failures and repeat instability"
        )
    if task is not None:
        archive["hypothesis_strategy"] = hypothesis_strategy
        archive["task_characterization"] = task.model_dump(mode="json")
    archive_path = output / "candidate-archive.json"
    _write_json(archive_path, archive)
    runner = _CompetitionBackend(backend)
    seen: dict[str, list[dict[str, Any]]] = {}
    evaluated: dict[str, EvaluatedConfiguration] = {}
    admissible: dict[str, tuple[InitializationOutcome, dict[str, Any], Path]] = {}
    blocked: list[tuple[InitializationOutcome, dict[str, Any], Path]] = []
    for index, hypothesis in enumerate(hypotheses[:population_size]):
        current_scope()
        family_id = f"family-{index + 1}"
        directory = root / family_id
        directory.mkdir()
        receipt = directory / "induction-review.json"
        runner.hypothesis = hypothesis
        runner.learning_calls = runner.execution_calls = 0
        family = {"id": family_id, "hypothesis": runner.hypothesis, "attempts": [],
                  "trace_artifact": str(receipt.relative_to(output))}
        archive["families"].append(family)
        offset = index * (revisions + 1)

        def build_draft(
            designer: ReasoningBackend, revision: int, start: int = offset, artifact_dir: Path = directory,
        ) -> InitializationOutcome:
            draft = build(designer, start + revision)
            draft = draft.model_copy(update={"package": draft.package.model_copy(update={
                "extensions": {**draft.package.extensions, "candidate_development_inputs": inputs},
            })})
            _write_json(artifact_dir / f"candidate-ledger-{revision + 1}.json", draft.ledger.model_dump(mode="json"))
            return draft

        started = time.monotonic()
        outcome = None
        try:
            outcome = run_design_review(
                brief=brief, backend=runner, output=directory, options=DesignReviewOptions(max_revisions=revisions),
                build=build_draft,
                progress=lambda message, family_number=index + 1: progress(f"Candidate family {family_number} of {population_size} · {message}"),
                research_provider=None, current_scope=current_scope, development_suite=(suite, frozen_replay),
                policy_owner=policy_owner,
            )
        except ValueError:
            current_scope()
            if not receipt.is_file() or json.loads(receipt.read_text(encoding="utf-8"))["status"] != "blocked":
                raise
        trace = json.loads(receipt.read_text(encoding="utf-8"))
        family.update(status=trace["status"], stop_reason=trace.get("stop_reason"),
                      learning_reasoning_calls=runner.learning_calls, replay_reasoning_calls=runner.execution_calls,
                      elapsed_seconds=round(time.monotonic() - started, 6))
        entry = _archive_attempts(output=output, directory=directory, family=family, trace=trace,
                                  outcome=outcome, seen=seen, evaluated=evaluated)
        if outcome is not None and entry is not None:
            development = entry["development"]
            if (trace["status"] == "ready_for_scientist" and development_allows_review(development, suite)
                    and _admissible(outcome.package, brief, brief_digest)):
                digest = entry["behavior_digest"]
                if digest in admissible:
                    entry["decision"] = "duplicate"
                    entry["decision_reason"] = "equivalent_admissible_behavior_already_retained"
                else:
                    entry["decision"] = "retained"
                    entry["decision_reason"] = "passed_development_and_admissibility"
                    admissible[digest] = (outcome, entry, receipt)
            else:
                entry["decision"] = "ineligible"
                entry["decision_reason"] = (
                    "compilation_blocked" if entry["compiler_blockers"] else
                    "development_not_evaluated" if development is None else
                    "development_checks_failed" if not development_allows_review(development, suite) else
                    "design_review_blocked" if trace["status"] != "ready_for_scientist" else
                    "scientific_admissibility_failed"
                )
                if trace["status"] == "blocked":
                    blocked.append((outcome, entry, receipt))
        _write_json(archive_path, archive)

    current_scope()
    unstable = _unstable_behaviors(seen, graded=graded)
    viable = [item for digest, item in admissible.items() if digest not in unstable]
    frontier = [item for item in viable if not any(_dominates(other[1], item[1], graded=graded) for other in viable)]
    representatives: dict[str, EvaluatedConfiguration] = {}
    for evaluated_entry, package, components in evaluated.values():
        representatives.setdefault(evaluated_entry["behavior_digest"], (evaluated_entry, package, components))
    for _, entry, _ in viable:
        representatives[entry["behavior_digest"]] = evaluated[entry["candidate_id"]]
    comparison = compare_configurations(list(representatives.values()))
    archive["configuration_comparison"] = comparison
    unclassified = unclassified_scientific_differences(comparison, {entry["candidate_id"] for _, entry, _ in viable})
    if graded or task is not None:
        archive["unclassified_scientific_differences"] = unclassified
    requires_classification = bool(unclassified) and (graded or task is not None)
    archive["methods_reasoning_calls"] = int(runner.methods_result is not None)
    archive["frontier"] = [item[1]["candidate_id"] for item in frontier]
    archive["earlier_attempts_for_review"] = [
        entry["candidate_id"]
        for family in archive["families"] for entry in family["attempts"][:-1]
        if entry["decision"] == "revised" and development_allows_review(entry.get("development"), suite)
    ]
    elicitation = derive_active_elicitation([(entry["candidate_id"], outcome.package) for outcome, entry, _ in viable])
    unresolved = consequential_question_ids(elicitation)
    archive["unresolved_scientific_question_ids"] = unresolved
    if not (unresolved or requires_classification) and len(frontier) != len(viable):
        elicitation = derive_active_elicitation([
            (entry["candidate_id"], outcome.package) for outcome, entry, _ in frontier
        ])
    archive["active_elicitation"] = elicitation.model_dump(mode="json", exclude_none=True)
    archive["unstable_behaviors"] = unstable
    disputed = any(entry["stop_reason"] == "scientist_decision" for entry in archive["families"])
    for _, entry, _ in viable:
        if disputed or unresolved or requires_classification:
            entry["decision_reason"] = "scientist_adjudication_required"
        elif entry["candidate_id"] not in archive["frontier"]:
            entry["decision_reason"] = "quality_cost_dominated" if graded else "resource_cost_dominated"
        elif len(frontier) > 1:
            entry["decision_reason"] = "no_unique_quality_cost_frontier" if graded else "no_unique_resource_frontier"
    if len(frontier) == 1 and not (disputed or unresolved or requires_classification):
        outcome, entry, receipt = frontier[0]
        entry["decision"] = "selected"
        entry["decision_reason"] = "unique_admissible_frontier"
        archive.update(status="selected", stop_reason="unique_admissible_frontier",
                       selected_package_digest=package_digest(outcome.package))
    else:
        if disputed:
            ambiguity = "expert_adjudication_required"
        elif unresolved:
            ambiguity = "unresolved_scientific_assumptions"
        elif requires_classification:
            ambiguity = "unclassified_scientific_difference"
        elif len(frontier) > 1:
            tradeoffs = {(_cost(entry), _performance(entry) if graded else ()) for _, entry, _ in frontier}
            ambiguity = ("indistinguishable_on_development" if len(tradeoffs) == 1
                         else "quality_cost_tradeoff" if graded else "resource_tradeoff")
        else:
            ambiguity = None
        if ambiguity:
            archive.update(status="scientific_ambiguity", ambiguity_kind=ambiguity,
                           stop_reason="scientist_decision" if disputed or unresolved or requires_classification else "unresolved_frontier")
        else:
            reason = "inconsistent_duplicate_evaluation" if unstable else "no_candidate_passed_admissibility"
            archive.update(status="no_admissible_candidate", stop_reason=reason)
        if unresolved or requires_classification or not blocked:
            _write_json(archive_path, archive)
            message = "Scientific ambiguity remains" if ambiguity else "No admissible candidate was produced"
            raise ValueError(f"{message}. See {archive_path}.")
        outcome, entry, receipt = max(blocked, key=lambda item: (
            item[0].package.extensions[REVIEW_KEY]["stop_reason"] == "scientist_decision",
            (item[1]["development"] or {}).get("passed_cases", 0),
        ))
        archive["displayed_blocked_candidate_id"] = entry["candidate_id"]
    (output / "induction-review.json").write_bytes(receipt.read_bytes())
    _write_json(archive_path, archive)
    return outcome

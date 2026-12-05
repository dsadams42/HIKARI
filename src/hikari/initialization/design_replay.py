"""Run an explicitly supplied development replay case against a draft workflow."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from hikari.acquisition.base import AcquisitionError
from hikari.acquisition.models import AcquisitionBudget, SearchCandidate, SearchTerminologySuggestion
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import ResearchApplication
from hikari.backends.base import ReasoningBackend
from hikari.collection.models import CollectionBudget, ReviewedPilotPlan
from hikari.collection.service import CollectionCoordinator
from hikari.compiler.compiler import PRE_WORKFLOW_CAPABILITY_ORDER, ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ExecutionBudget
from hikari.coverage.pilot import PilotCountingUnit
from hikari.discovery.service import DiscoveryObjective
from hikari.projects.models import ProjectPackage
from hikari.workflow.models import WorkflowState

ReplayStopReason = Literal["row_quota_reached", "pilot_target_reached", "row_quota_search_exhausted",
                           "maximum_rounds_reached", "execution_budget_exhausted",
                           "acquisition_budget_exhausted", "single_pass"]
MAX_DESIGN_REPLAY_BYTES = 1_048_576
MAX_DESIGN_REPLAY_REASONING_CALLS = 6


class DesignReplayCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    parameters: dict[str, JsonValue] = Field(default_factory=dict, max_length=24)
    terminology: tuple[str, ...] = Field(min_length=1, max_length=12)
    row_target: int = Field(default=1, ge=1, le=20, strict=True)
    expected_stop_reason: ReplayStopReason | None = None


def replay_clears(state: str, stop: str, accepted_stops: tuple[ReplayStopReason, ...]) -> bool:
    completed = state in {"completed", "requires_human_input", "no_new_information"}
    budget_stop = state == "budget_exhausted" and stop in {
        "execution_budget_exhausted", "maximum_rounds_reached", "acquisition_budget_exhausted",
    }
    return (not accepted_stops or stop in accepted_stops) and (completed or (budget_stop and stop in accepted_stops))


def validate_replay(content: bytes, *, strict_shape: bool = False) -> None:
    if len(content) > MAX_DESIGN_REPLAY_BYTES or not isinstance(payload := json.loads(content), dict):
        raise ValueError("A design replay requires a development corpus with a JSON object under 1 MiB.")
    if payload.get("partition", "development") != "development":
        raise ValueError("A design replay requires a development corpus.")
    tables = ("searches", "documents", "errors", "terminology_suggestions")
    if strict_shape and (not {"searches", "documents"} <= payload.keys()
                         or payload.keys() - {"partition", *tables}):
        raise ValueError("A frozen development replay needs recognized search and document tables.")
    for table in tables:
        if not isinstance(payload.get(table, {}), dict):
            raise ValueError(f"The replay {table} table must be a JSON object.")
    if any(not isinstance(row, dict) for row in payload.get("documents", {}).values()):
        raise ValueError("Replay documents must be JSON objects.")
    for table, model in (("searches", SearchCandidate), ("terminology_suggestions", SearchTerminologySuggestion)):
        for rows in payload.get(table, {}).values():
            if not isinstance(rows, list):
                raise ValueError(f"Each replay {table} entry must be a JSON array.")
            for row in rows:
                model.model_validate(row)


def snapshot_replay(source: Path | bytes, output: Path, *, strict_shape: bool = False) -> Path:
    if isinstance(source, Path):
        with source.open("rb") as stream:
            content = stream.read(MAX_DESIGN_REPLAY_BYTES + 1)
    else:
        content = source
    validate_replay(content, strict_shape=strict_shape)
    target = output / "design-replay-corpus.json"
    target.write_bytes(content.removeprefix(b"\xef\xbb\xbf"))
    return target


def rehearse_design(
    package: ProjectPackage, case: DesignReplayCase, corpus: Path, *, output: Path, backend: ReasoningBackend,
) -> dict[str, Any]:
    report, _ = execute_design_replay(package, case, corpus, output=output, backend=backend)
    return report


def execute_design_replay(
    package: ProjectPackage, case: DesignReplayCase, corpus: Path, *, output: Path, backend: ReasoningBackend,
) -> tuple[dict[str, Any], ResearchApplication]:
    """Use isolated replay, persistence and real handlers without accepting any result."""
    policy = package.collection_policy
    max_requests = policy.max_requests if policy else 8
    provider = ReplayAcquisitionProvider(corpus, cache_root=output / "acquisition", budget=AcquisitionBudget(
        max_requests=max_requests, max_results=20, max_bytes=1_048_576,
    ))
    app = ResearchApplication(output / "execution", extraction_backend=backend, allow_unregistered_experimental=True)
    task = ScientificTask(task_id="design-rehearsal", objective=package.objective, parameters=case.parameters)
    objective = DiscoveryObjective(scientific_need=task.objective, terminology=case.terminology,
        required_attributes=package.coverage_objective.required_attributes if package.coverage_objective else (),
    )
    report: dict[str, Any] = {"corpus_sha256": hashlib.sha256(corpus.read_bytes()).hexdigest(), "target": case.row_target}
    try:
        compiled = ProjectExecutionCompiler(default_capability_registry()).compile(package, task, approval=ExecutionApproval.EXPERIMENTAL,
            externally_satisfied_capabilities=PRE_WORKFLOW_CAPABILITY_ORDER)
        if not compiled.report.executable:
            details = (*compiled.report.errors, *(item.reason for item in compiled.report.capability_gaps))
            raise ValueError("The development task does not compile. " + " ".join(details))
        if policy is not None:
            pilot = None
            if package.extensions.get("scientific_intent", {}).get("pilot_only"):
                from hikari.initialization.workflow_feasibility import review_candidate_workflow

                review = review_candidate_workflow(package)
                assert review is not None
                pilot = ReviewedPilotPlan(workflow_review_digest=review["digest"], evidence_route="replay",
                                          counting_unit=PilotCountingUnit.ENTITY, target=case.row_target)
            run = CollectionCoordinator(app).start(package, task, provider=provider, objective=objective,
                collection_id="design-rehearsal", approval=ExecutionApproval.EXPERIMENTAL, row_quota=case.row_target,
                reviewed_pilot=pilot,
                budget=CollectionBudget(max_rounds=policy.max_rounds, max_follow_up_objectives=3,
                    max_reasoning_calls=MAX_DESIGN_REPLAY_REASONING_CALLS, max_tool_calls=0, max_acquisition_requests=max_requests,
                    max_acquisition_results=20, max_acquisition_bytes=1_048_576))
            quota = run.row_quota_progress
            report.update(state=run.state.value, stop_reason=run.stop_reason, complete_rows=quota.complete_rows if quota else 0,
                          reasoning_calls=run.reasoning_calls,
                          rounds=[{
                              "queries": item.queries,
                              "sources": item.acquired_source_uris,
                              "complete_rows": item.search_table.complete_rows if item.search_table else 0,
                              **({
                                  "target_entity": item.objective.entity_target.label,
                                  "targeted_fields": list(item.objective.required_attributes),
                              } if item.objective.entity_target else {}),
                          } for item in run.rounds])
        else:
            run = app.execute_discovery(package, task, provider=provider, objective=objective, run_id="design-rehearsal",
                approval=ExecutionApproval.EXPERIMENTAL, budget=ExecutionBudget(max_reasoning_calls=MAX_DESIGN_REPLAY_REASONING_CALLS))
            state = run.execution.workflow.state
            stop = ("single_pass" if state in {WorkflowState.COMPLETED, WorkflowState.REQUIRES_HUMAN_INPUT}
                    else "execution_budget_exhausted" if state is WorkflowState.BUDGET_EXHAUSTED else state.value)
            report.update(state=state.value, stop_reason=stop, complete_rows=None,
                          reasoning_calls=run.execution.workflow.reasoning_calls,
                          rounds=[{"queries": run.discovery.queries, "sources": [item.uri for item in run.discovery.selected]}])
    except (AcquisitionError, ValueError) as exc:
        report.update(state="blocked", stop_reason="replay_unavailable", diagnostic=str(exc)[:500])
    observations = app.observations()
    stops = (case.expected_stop_reason,) if case.expected_stop_reason else ()
    matches = not stops or report["stop_reason"] in stops
    return {**report, "provider_requests": provider.budget.requests, "expected_stop_reason": case.expected_stop_reason,
            "matches_expectation": matches, "supports_clearance": replay_clears(report["state"], report["stop_reason"], stops),
            "draft_observations": [{"attribute": item.attribute_id, "entity": item.entity_id,
                                    "evidence_fragments": item.evidence_fragment_ids} for item in observations[:30]]}, app

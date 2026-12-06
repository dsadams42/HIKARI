"""Run study treatments without receiving evaluator reference outputs."""

from __future__ import annotations

import argparse
import os
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.protocols import Validator
from pydantic import BaseModel

from hikari.application.services import EvidenceInput, FrozenEvidenceCorpus, ResearchApplication
from hikari.backends.base import ReasoningBackend
from hikari.compiler.models import ExecutionApproval
from hikari.core.contracts import ReasoningRequest, ReasoningResult
from hikari.evidence.models import Observation
from hikari.evaluation.corpus_search import collect_study_evidence
from hikari.evaluation.reasoning import ReasoningTreatmentExecutor
from hikari.evaluation.study import (
    StudyCapture,
    StudyIsolation,
    StudyRecords,
    StudyReviewCapture,
    StudyReviewPlan,
    StudyRunSpec,
    canonical_digest,
    write_study_artifact,
)
from hikari.initialization.guided import approve_workflow_candidate
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.workflow.models import WorkflowState


class _CallTrace(BaseModel):
    request: ReasoningRequest
    result: ReasoningResult | None = None
    elapsed_seconds: float | None = None


class _RecordedBackend(ReasoningBackend):
    def __init__(self, backend: ReasoningBackend, directory: Path, spec: StudyRunSpec) -> None:
        self.backend = backend
        self.directory = directory
        self.spec = spec
        self.attempted_calls = 0
        self.versions: set[str] = set()
        self.models: set[str] = set()
        directory.mkdir()

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        if self.attempted_calls >= self.spec.budget.max_reasoning_calls:
            raise RuntimeError("Study reasoning-call budget exhausted")
        if request.available_tools:
            raise RuntimeError("The study worker received an undeclared tool")
        self.attempted_calls += 1
        if self.spec.route == "compiled" and self.spec.demonstrations and request.request_id.startswith("extract-"):
            request = request.model_copy(update={
                "context": {**request.context, "historical_demonstrations": self.spec.demonstrations},
            })
        started = time.monotonic()
        prefix = self.directory / f"{self.attempted_calls:03}"
        write_study_artifact(prefix.with_suffix(".request.json"), request)
        result = self.backend.reason(request)
        # Results and operational event types are exposed in the study artifact.
        # Provider-specific event bodies are unnecessary for scoring.
        safe_result = result.model_copy(update={
            "trace": tuple(event.model_copy(update={"payload": {}}) for event in result.trace),
        })
        write_study_artifact(
            prefix.with_suffix(".result.json"),
            _CallTrace(request=request, result=safe_result, elapsed_seconds=time.monotonic() - started),
        )
        actual_version = result.backend_version
        actual_model = result.backend_configuration.get("model")
        if actual_version:
            self.versions.add(actual_version)
        if isinstance(actual_model, str):
            self.models.add(actual_model)
        expected = self.spec.model_configuration
        if expected is not None:
            if result.backend_name != expected.backend:
                raise RuntimeError("Recorded reasoning backend differs from the study configuration")
            if expected.version is not None and expected.version != actual_version:
                raise RuntimeError("Recorded CLI version differs from the study configuration")
            if expected.model is not None and expected.model != actual_model:
                raise RuntimeError("Recorded model differs from the study configuration")
        return result


def _isolation_probe(canary: Path | None) -> StudyIsolation:
    principal = str(os.geteuid()) if hasattr(os, "geteuid") else "unavailable"
    if canary is None:
        return StudyIsolation(probe="unverified", process_principal=principal)
    if not canary.is_absolute():
        raise ValueError("Use an absolute evaluator canary path shared by the launcher and evaluator")
    path_digest = canonical_digest(str(canary))
    try:
        # Attempt only to open the synthetic canary, with no read of its contents.
        with canary.open("rb"):
            raise PermissionError("The runtime can open the evaluator isolation canary")
    except FileNotFoundError:
        return StudyIsolation(
            probe="absent_in_runtime", canary_path_digest=path_digest, process_principal=principal,
        )
    except PermissionError as exc:
        if exc.errno is None:
            raise
        return StudyIsolation(
            probe="permission_denied", canary_path_digest=path_digest, process_principal=principal,
        )


def _source_inputs(spec: StudyRunSpec) -> tuple[EvidenceInput, ...]:
    return tuple(
        EvidenceInput(
            source_uri=source.uri,
            media_type="text/plain",
            content=source.text.encode("utf-8"),
            fragment_id_overrides={
                i: fragment["fragment_id"] for i, fragment in enumerate(source.fragments())
            },
        )
        for source in spec.corpus.sources
    )


def _scientific_row_schema_valid(validator: Validator, record: dict[str, Any]) -> bool:
    schema = validator.schema
    fields = schema.get("properties", {}) if isinstance(schema, dict) else {}
    scientific = {key: value for key, value in record.items() if key != "evidence_fragment_ids" or key in fields}
    return validator.is_valid(scientific)


def _annotate_schema(
    records: tuple[dict[str, Any], ...], schema: dict[str, Any],
    *, abstentions: tuple[tuple[Any, ...], ...] = (), diagnostics: tuple[str, ...] = (),
    unprojected_observation_count: int = 0,
) -> StudyRecords:
    validator = Draft202012Validator(schema)
    return StudyRecords(
        records=records, abstention_keys=abstentions, diagnostics=diagnostics,
        schema_valid=sum(_scientific_row_schema_valid(validator, item) for item in records),
        unprojected_observation_count=unprojected_observation_count,
    )


def _direct(
    spec: StudyRunSpec, backend: ReasoningBackend, evidence: tuple[dict[str, str], ...] | None = None,
) -> tuple[StudyRecords, str, tuple[str, ...]]:
    properties = {
        **spec.output_schema.get("properties", {}),
        "evidence_fragment_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
    }
    schema = {
        **spec.output_schema,
        "properties": properties,
        "required": list(dict.fromkeys([*spec.output_schema.get("required", ()), "evidence_fragment_ids"])),
    }
    context: dict[str, object] = {
        "task": {
            **spec.task.model_dump(mode="json"),
            "abstention_key_fields": list(spec.abstention_key_fields),
        },
        "evidence": spec.corpus.fragments() if evidence is None else evidence,
        "output_schema": schema,
        "budget": spec.budget.model_dump(mode="json") if evidence is None else {
            "max_reasoning_calls": 1, "max_tool_calls": 0, "timeout_seconds": spec.budget.timeout_seconds,
        },
    }
    if spec.demonstrations:
        context["demonstrations"] = spec.demonstrations
    if spec.package is not None:
        package = spec.package.model_dump(mode="json")
        intent = package["extensions"].get("scientific_intent")
        if isinstance(intent, dict):
            intent.pop("training_exposure", None)
        context["project_package"] = package
    result = ReasoningTreatmentExecutor(backend)(context)
    return (
        _annotate_schema(result.records, spec.output_schema, abstentions=result.abstention_keys),
        "failed" if result.failures else "completed",
        result.failures,
    )


class _ReviewBackend(ReasoningBackend):
    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        raise RuntimeError("The isolated review capture cannot start model reasoning")


def _application(directory: Path, backend: ReasoningBackend) -> ResearchApplication:
    workspace = directory / "workspace"
    workspace.mkdir(exist_ok=True)
    registry = PackageLifecycleRegistry(Database(workspace / "hikari.sqlite3"))
    return ResearchApplication(workspace, extraction_backend=backend, lifecycle_registry=registry)


def _run_snapshot(
    app: ResearchApplication, spec: StudyRunSpec, directory: Path, *, accepted_only: bool = False,
) -> StudyRecords:
    from hikari.review.models import ReviewStatus

    run_id = spec.identity.run_id
    observations = app.repository.list_observations(workflow_run_id=run_id)
    status_name = "reviewed" if accepted_only else "draft"
    observations_by_entity: dict[str, list[Observation]] = defaultdict(list)
    saved_observations: list[dict[str, Any]] = []
    for item in observations:
        status = app.review.status(item.observation_id)
        superseded = app.repository.entity_normalization_output_id(item.observation_id) is not None
        saved_observations.append({
            "observation": item.model_dump(mode="json"),
            "review_status": status.value,
            "validation": [
                entry.model_dump(mode="json") for entry in app.repository.validations_for(item.observation_id)
            ],
            "lineage": {
                key: list(values) for key, values in vars(app.repository.reconstruct_lineage(item.observation_id)).items()
            },
        })
        if not superseded and (not accepted_only or status is ReviewStatus.ACCEPTED):
            observations_by_entity[item.entity_id].append(item)

    class ObservationTrace(BaseModel):
        observations: list[dict[str, Any]]

    write_study_artifact(directory / f"{status_name}-observations.json", ObservationTrace(observations=saved_observations))
    fields = spec.output_schema.get("properties", {})
    records: list[dict[str, Any]] = []
    abstentions: list[tuple[Any, ...]] = []
    diagnostics: list[str] = []
    unprojected = 0
    for entity_id, items in sorted(observations_by_entity.items()):
        repeated = sorted(
            attribute for attribute, count in Counter(item.attribute_id for item in items).items()
            if count > 1
        )
        # Publication dates describe the evidence source. The observation snapshot above retains them.
        observation_periods = (
            {key: value for key, value in item.temporal_context.items() if key != "publication_date"}
            for item in items
        )
        periods = {canonical_digest(period) for period in observation_periods if period}
        problems = []
        if repeated:
            problems.append("repeated fields: " + ", ".join(repeated))
        if len(periods) > 1:
            problems.append("different observation periods")
        if "entity_id" in fields and any(
            item.attribute_id == "entity_id" and item.value != entity_id for item in items
        ):
            problems.append("entity ID differs from the record key")
        if problems:
            unprojected += len(items)
            diagnostics.append(
                f"{entity_id}: {', '.join(problems)}. "
                f"Preserved all {len(items)} observations without combining them into a record."
            )
            continue
        row: dict[str, Any] = {"entity_id": entity_id} if "entity_id" in fields else {}
        citations: set[str] = set()
        for item in items:
            row[item.attribute_id] = item.value
            citations.update(item.evidence_fragment_ids)
        key_fields = spec.abstention_key_fields
        if key_fields and any(item.missing_reason for item in items):
            matches = tuple(row.get(field) for field in key_fields)
            if all(isinstance(value, (str, int, float, bool)) for value in matches):
                abstentions.append(matches)
        row["evidence_fragment_ids"] = sorted(citations)
        records.append(row)
    return _annotate_schema(
        tuple(records), spec.output_schema, abstentions=tuple(abstentions), diagnostics=tuple(diagnostics),
        unprojected_observation_count=unprojected,
    )


def _compiled(
    spec: StudyRunSpec, backend: ReasoningBackend, directory: Path,
) -> tuple[StudyRecords, str, tuple[str, ...], int]:
    package = spec.package
    approval = spec.approval
    if package is None or approval is None:
        raise ValueError("A compiled treatment requires an approved project package")
    app = _application(directory, backend)
    registry = app.lifecycle_registry
    assert registry is not None
    digest = approve_workflow_candidate(
        registry, package, actor=approval.actor, rationale=approval.rationale, pilot=approval.pilot_only,
        workflow_review_digest=approval.workflow_review_digest,
    )
    if spec.partition == "holdout":
        registry.freeze_for_evaluation(digest, actor=approval.actor, rationale=approval.rationale)
    evidence = _source_inputs(spec)
    corpus = FrozenEvidenceCorpus.prepare(
        evidence, preparer=spec.corpus.preparer, scope=spec.corpus.scope, declaration=spec.corpus.declaration,
    )
    execution = app.execute_fixed_evidence(
        package, spec.task, evidence, corpus=corpus, run_id=spec.identity.run_id,
        approval=ExecutionApproval.EXPERIMENTAL if approval.pilot_only else ExecutionApproval.APPROVED,
        budget=spec.budget,
    )
    write_study_artifact(directory / "workflow.json", execution)
    workflow = execution.workflow
    failures = tuple(
        f"{operation.operation_id}: {operation.error}"
        for operation in workflow.operations.values() if operation.error
    )
    return _run_snapshot(app, spec, directory), workflow.state.value, failures, workflow.tool_calls


def capture_study_run(
    spec: StudyRunSpec,
    destination: Path,
    *,
    backend: ReasoningBackend | None = None,
    evaluator_canary: Path | None = None,
) -> Path:
    """Write an immutable capture. No evaluator answers enter this process."""
    # Revalidate to reject nested input mutations and unvalidated model copies.
    spec = StudyRunSpec.model_validate_json(spec.model_dump_json())
    identity = spec.identity
    isolation = _isolation_probe(evaluator_canary)
    if spec.partition == "holdout" and isolation.probe == "unverified":
        raise ValueError("Holdout capture requires an OS-level isolation canary check")
    if spec.route != "captured_external" and backend is None:
        raise ValueError("An execution treatment requires a reasoning backend")
    directory = destination / identity.run_id
    directory.mkdir(parents=True, exist_ok=False)
    write_study_artifact(directory / "request.json", spec)
    path = directory / "capture.json"
    if spec.route == "captured_external":
        source = spec.external_capture
        assert source is not None
        draft = _annotate_schema(
            source.draft.records, spec.output_schema,
            abstentions=source.draft.abstention_keys, diagnostics=source.draft.diagnostics,
            unprojected_observation_count=source.draft.unprojected_observation_count,
        )
        if source.reviewed is not None:
            reviewed = _annotate_schema(
                source.reviewed.records, spec.output_schema,
                abstentions=source.reviewed.abstention_keys, diagnostics=source.reviewed.diagnostics,
                unprojected_observation_count=source.reviewed.unprojected_observation_count,
            )
            write_study_artifact(directory / "reviewed.json", StudyReviewCapture(
                identity=identity, reviewed=reviewed, review_seconds=source.review_seconds,
            ))
        write_study_artifact(path, StudyCapture(
            identity=identity, partition=spec.partition, isolation=isolation,
            evidence_fragments=tuple(fragment["fragment_id"] for fragment in spec.corpus.fragments()),
            draft=draft, state=source.state, reasoning_calls=source.reasoning_calls,
            tool_calls=source.tool_calls, runtime_seconds=source.runtime_seconds,
            acquisition_cost=spec.preparations.acquisition_cost,
            acquisition_cost_currency=spec.preparations.acquisition_cost_currency,
            recorded_run_id=source.original_run_id,
        ))
        return path

    assert backend is not None
    recorder = _RecordedBackend(backend, directory / "reasoning", spec)
    started = time.monotonic()
    tool_calls: int | None = None
    collected: dict[str, dict[str, str]] = {}
    try:
        if spec.route == "compiled":
            draft, state, failures, tool_calls = _compiled(spec, recorder, directory)
        elif spec.route == "search_corpus":
            collect_study_evidence(spec, recorder, directory, collected)
            draft, state, failures = _direct(spec, recorder, evidence=tuple(collected.values()))
        else:
            draft, state, failures = _direct(spec, recorder)
            tool_calls = 0
    except Exception as exc:
        draft = StudyRecords()
        state = "failed"
        failures = (f"{type(exc).__name__}: {exc}",)
    if spec.route == "search_corpus":
        tool_calls = len(list(directory.glob("corpus-search-*.json")))
        evidence_fragments = tuple(collected)
    else:
        evidence_fragments = tuple(fragment["fragment_id"] for fragment in spec.corpus.fragments())
    write_study_artifact(path, StudyCapture(
        identity=identity, partition=spec.partition, isolation=isolation,
        evidence_fragments=evidence_fragments,
        draft=draft, state=state, reasoning_calls=recorder.attempted_calls,
        tool_calls=tool_calls, runtime_seconds=time.monotonic() - started, failures=failures,
        provenance_path="draft-observations.json" if (directory / "draft-observations.json").exists() else None,
        actual_backend_versions=tuple(sorted(recorder.versions)), actual_models=tuple(sorted(recorder.models)),
        acquisition_cost=spec.preparations.acquisition_cost,
        acquisition_cost_currency=spec.preparations.acquisition_cost_currency,
    ))
    return path


def capture_study_review(directory: Path, review: StudyReviewPlan) -> Path:
    """Apply recorded scientific decisions without regenerating the draft."""
    path = directory / "reviewed.json"
    if path.exists():
        raise FileExistsError(path)
    capture = StudyCapture.model_validate_json((directory / "capture.json").read_bytes())
    spec = StudyRunSpec.model_validate_json((directory / "request.json").read_bytes())
    if spec.identity != capture.identity or spec.route != "compiled" or capture.state == "failed":
        raise ValueError("A review requires a preserved compiled workflow and matching capture")
    app = _application(directory, _ReviewBackend())
    run_id = spec.identity.run_id
    observations = {item.observation_id for item in app.repository.list_observations(workflow_run_id=run_id)}
    if any(item.observation_id not in observations for item in review.decisions):
        raise ValueError("Every review decision must target an observation in this run")
    plan_path = directory / "review-plan.json"
    try:
        write_study_artifact(plan_path, review)
    except FileExistsError:
        if StudyReviewPlan.model_validate_json(plan_path.read_bytes()) != review:
            raise ValueError("The run already has a different review plan") from None
    started = time.monotonic()
    for item in review.decisions:
        history = app.review.history(item.observation_id)
        if any(
            entry.action.value == item.action and entry.reviewer_id == review.reviewer_id and entry.rationale == item.rationale
            for entry in history
        ):
            continue
        action = {"accept": app.review.accept, "reject": app.review.reject, "defer": app.review.defer}[item.action]
        action(item.observation_id, reviewer_id=review.reviewer_id, rationale=item.rationale)
    workflow = app.workflow_store.get_run(run_id)
    remaining = app.review.unreviewed_observation_ids(run_id)
    gate = workflow.operations.get("human-review")
    if gate is not None and gate.state is WorkflowState.REQUIRES_HUMAN_INPUT and not remaining:
        workflow = app.resume(run_id, human_input={"human-review": {
            "approved_for_review": True,
            "actor": review.reviewer_id,
            "rationale": "The study review recorded decisions for all active observations.",
        }})
        result_path = directory / "reviewed-workflow.json"
        if not result_path.exists():
            write_study_artifact(result_path, workflow)
    records = _run_snapshot(app, spec, directory, accepted_only=True)
    write_study_artifact(path, StudyReviewCapture(
        identity=capture.identity, reviewed=records, review_seconds=review.scientist_review_seconds,
        apply_seconds=time.monotonic() - started,
        provenance_path="reviewed-observations.json",
        workflow_state=workflow.state.value,
        remaining_review_observation_ids=remaining,
    ))
    return path


def main() -> int:
    from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture_command = commands.add_parser("capture")
    capture_command.add_argument("--spec", type=Path, required=True)
    capture_command.add_argument("--output", type=Path, required=True)
    capture_command.add_argument("--authorize-codex", action="store_true")
    capture_command.add_argument("--codex-bin", default="codex")
    capture_command.add_argument("--evaluator-canary", type=Path)
    review_command = commands.add_parser("review")
    review_command.add_argument("--run-dir", type=Path, required=True)
    review_command.add_argument("--plan", type=Path, required=True)
    options = parser.parse_args()
    if options.command == "review":
        review = StudyReviewPlan.model_validate_json(options.plan.read_bytes())
        print(capture_study_review(options.run_dir, review))
        return 0
    spec = StudyRunSpec.model_validate_json(options.spec.read_bytes())
    backend = None
    if spec.route != "captured_external":
        configuration = spec.model_configuration
        assert configuration is not None
        if configuration.backend != "codex-cli":
            parser.error("Use the configured codex-cli backend for the command-line worker")
        if not options.authorize_codex:
            parser.error("Explicitly authorize transfer of the declared public or approved study inputs")
        backend = CodexCliBackend(CodexCliConfig(
            executable=options.codex_bin,
            scratch_root=options.output / ".codex-scratch",
            external_transfer_authorized=True,
            model=configuration.model,
            timeout_seconds=spec.budget.timeout_seconds,
        ))
    print(capture_study_run(spec, options.output, backend=backend, evaluator_canary=options.evaluator_canary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Build scoped artifact datasets from observations in the current scientific run."""

from __future__ import annotations

import json
from collections import Counter
from functools import cache
from typing import TYPE_CHECKING, Any

from hikari.collection.models import FINALIZABLE_COLLECTION_STATES, CollectionRun, CollectionRunState
from hikari.collection.store import CollectionStore
from hikari.collection.working_state import WorkingObservationSet
from hikari.compiler.artifact_composition import (
    MATERIALIZATION_CAPABILITY,
    MATERIALIZED_COLUMNS,
    ObservationHandoff,
)
from hikari.compiler.models import WorkflowDefinition
from hikari.evidence.models import Observation
from hikari.persistence.models import RecordOrigin
from hikari.projects.models import ProjectPackage
from hikari.review.models import ReviewStatus
from hikari.validation.models import ValidationDisposition
from hikari.workflow.models import OperationContext, OperationResult
from hikari.workflow.scientific_artifacts import ArtifactScope, ScientificArtifactStore

if TYPE_CHECKING:
    from hikari.application.services import ResearchApplication


_MAX_OBSERVATIONS = 2000


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True)


def _empty_dataset(names: tuple[str, ...]) -> bytes:
    import pyarrow as pa
    from pyarrow import parquet

    types = {name: pa.string() for name in MATERIALIZED_COLUMNS if name != "value"}
    table = pa.table({name: pa.array([], type=types.get(name, pa.null())) for name in names})
    sink = pa.BufferOutputStream()
    parquet.write_table(table, sink)
    return sink.getvalue().to_pybytes()


def _project_context(observation: Observation, path: str) -> Any:
    key, *parts = path.split(".")
    value = getattr(observation, key)
    for part in parts:
        value = value.get(part) if isinstance(value, dict) else None
    return value


def _row(
    app: ResearchApplication, observation: Observation, status: str, fields: dict[str, str],
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    identifier = observation.observation_id
    evidence = []
    for fragment_id in observation.evidence_fragment_ids:
        fragment = app.repository.get_fragment(fragment_id)
        source = app.repository.get_artifact(fragment.artifact_id)
        evidence.append({
            "fragment_id": fragment_id, "artifact_id": source.artifact_id, "source_uri": source.source_uri,
            "source_sha256": source.content_hash, "locator": fragment.location.model_dump(mode="json", exclude_none=True),
            **({"publisher": source.publisher} if source.publisher else {}),
            **{key: value for key in ("source_locator", "evidence_fidelity")
               if isinstance(value := source.metadata.get(key), str) and value},
        })
    entity = app.repository.get_entity(observation.entity_id)
    derivation = app.repository.derivation_for_output(identifier)
    reference_date = observation.temporal_context.get("reference_date") or observation.temporal_context.get("date")
    projected, issues = {}, []
    for name, path in fields.items():
        value = _project_context(observation, path)
        if value is not None and type(value) not in {str, int, float, bool}:
            issues.append({"observation_id": identifier, "field": name, "path": path, "reason": "non_scalar_context"})
            value = None
        projected[name] = value
    return {
        "observation_id": identifier, "entity_id": observation.entity_id,
        "entity_label": entity.labels[0] if entity.labels else None, "attribute_id": observation.attribute_id,
        "value": observation.value if type(observation.value) in {int, float, str, bool} else None,
        "value_json": _json(observation.value), "unit": observation.unit,
        "reference_date": reference_date if isinstance(reference_date, str) else None,
        "evidence_json": _json(evidence), "review_status": app.review.status(identifier).value,
        "validation_status": status, "derivation_json": _json(derivation.model_dump(mode="json")) if derivation else None,
        "geographic_context_json": _json(observation.geographic_context),
        "temporal_context_json": _json(observation.temporal_context),
        "scientific_context_json": _json(observation.scientific_context),
        "metadata_json": _json({"uncertainty": observation.uncertainty, "extensions": observation.extensions}),
        "conflict_group": observation.conflict_group, "missing_reason": observation.missing_reason,
        **projected,
    }, issues


def _collection_working_set(
    app: ResearchApplication, scope: ArtifactScope, workflow: WorkflowDefinition, collection_id: str,
) -> tuple[CollectionRun, dict[str, str], WorkingObservationSet, set[str]]:
    run = CollectionStore(app.database).get(collection_id)
    if (scope.run_id != f"{collection_id}-artifacts" or workflow.task != run.task
            or (scope.project_id, scope.package_digest) != (run.project_id, run.package_digest)
            or run.state not in FINALIZABLE_COLLECTION_STATES or not run.rounds):
        raise ValueError("The artifact handoff does not match a stopped collection in this scope.")
    last_round = run.rounds[-1]
    recorded = last_round.working_state
    if recorded is None:
        raise ValueError("The collection has no recorded scientific working state.")
    round_tasks = {item.workflow_run_id: item.task_id for item in run.rounds if item.workflow_run_id is not None}
    for round_run_id, task_id in round_tasks.items():
        round_workflow = app.workflow_store.get_run(round_run_id).workflow
        if ((round_workflow.project_id, round_workflow.package_digest) != (scope.project_id, scope.package_digest)
                or round_workflow.task != run.task.model_copy(update={"task_id": task_id})):
            raise ValueError("A recorded collection round is outside the current workflow scope.")
    working = WorkingObservationSet(
        app.repository, app.review, prior_run_ids=tuple(round_tasks), package_digest=scope.package_digest,
    )
    eligible_ids = set(recorded.eligible_observation_ids) & working.eligible.keys()
    for identifier in eligible_ids:
        record = app.repository.get_observation_context(identifier)
        if (record.collection_id != collection_id or record.project_id != scope.project_id
                or round_tasks.get(record.workflow_run_id) != record.task_id):
            raise ValueError("A collection observation is outside the artifact handoff scope.")
    return run, round_tasks, working, eligible_ids


def _collection_state(
    app: ResearchApplication, scope: ArtifactScope, context: OperationContext, collection_id: str,
) -> tuple[dict[str, Any], dict[str, str], dict[str, Any]]:
    run, round_tasks, _, retained_ids = _collection_working_set(app, scope, context.workflow, collection_id)
    last_round = run.rounds[-1]
    recorded = last_round.working_state
    assert recorded is not None
    dispositions = dict.fromkeys(recorded.observation_ids, "ineligible_collection_observation")
    dispositions.update(dict.fromkeys(recorded.revalidation_required_ids, "collection_revalidation_required"))
    dispositions.update(dict.fromkeys(retained_ids, ValidationDisposition.SUPPORTED_DRAFT.value))
    state = {"observation_ids": recorded.observation_ids, "validation_dispositions": dispositions}
    receipt = {
        "collection_id": collection_id, "state": run.state.value, "stop_reason": run.stop_reason,
        "collection_review_digest": run.collection_review_digest,
        "complete": (run.state is CollectionRunState.COMPLETED and last_round.coverage_report.satisfied
                     and len(retained_ids) == len(recorded.eligible_observation_ids)),
        "round_workflow_run_ids": list(round_tasks),
        "coverage_gaps": [gap.model_dump(mode="json") for gap in last_round.coverage_report.gaps],
        "row_quota_progress": progress.model_dump(mode="json") if (progress := run.row_quota_progress) else None,
    }
    return state, round_tasks, receipt


def current_collection_coverage(
    app: ResearchApplication, scope: ArtifactScope, workflow: WorkflowDefinition, collection_id: str,
    *, authorize: bool = False,
) -> dict[str, Any]:
    from hikari.collection.service import CollectionCoordinator

    run, round_tasks, working, eligible_ids = _collection_working_set(app, scope, workflow, collection_id)
    package = ProjectPackage.model_validate(run.package_content)
    if authorize:
        app.authorize_saved_collection(package, run)
    coverage, quota = CollectionCoordinator(app).coverage_for_release(run, package, tuple(round_tasks), working, eligible_ids)
    return {"complete": coverage.satisfied and (quota is None or quota.shortfall == 0),
            "coverage_gaps": [gap.model_dump(mode="json") for gap in coverage.gaps],
            "row_quota_progress": quota.model_dump(mode="json") if quota is not None else None}


def materialize(
    app: ResearchApplication, store: ScientificArtifactStore, scope: ArtifactScope,
    context: OperationContext, inputs: dict[str, object],
) -> OperationResult:
    config = context.operation.configuration
    collection_id = config.get("collection_id")
    receipt = None
    handoff = ObservationHandoff.model_validate(config.get("handoff", config))
    if collection_id is None:
        state = app._input_state(inputs)
        scoped_tasks = {scope.run_id: scope.task_id}
    else:
        state, scoped_tasks, receipt = _collection_state(app, scope, context, collection_id)
    identifiers = tuple(dict.fromkeys(state["observation_ids"]))
    if len(identifiers) > _MAX_OBSERVATIONS:
        raise ValueError("The observation handoff exceeds its bounded row allowance.")
    all_attributes = {attribute for view in handoff.datasets.values() for attribute in view.attributes}
    admitted = []
    omissions: Counter[str] = Counter()
    excluded = []

    @cache
    def scoped_observation(identifier: str) -> tuple[Observation, RecordOrigin]:
        record = app.repository.get_observation_context(identifier)
        if ((record.project_id, record.package_digest) != (scope.project_id, scope.package_digest)
                or scoped_tasks.get(record.workflow_run_id) != record.task_id
                or collection_id is not None and record.collection_id != collection_id):
            raise ValueError("An observation is outside the current materialization scope.")
        return app.repository.get_observation(identifier), record.origin

    def dependency_review(identifier: str) -> tuple[set[str], set[str], bool]:
        required = {identifier}
        superseded: set[str] = set()
        visited: set[tuple[str, bool]] = set()
        pending = [(identifier, True)]
        while pending:
            current, review_required = pending.pop()
            if (current, review_required) in visited:
                continue
            visited.add((current, review_required))
            if len(visited) > _MAX_OBSERVATIONS:
                raise ValueError("Observation derivation exceeds the materialization limit.")
            observation, origin = scoped_observation(current)
            status = app.review.status(current)
            if (observation.value is None or status in {ReviewStatus.REJECTED, ReviewStatus.CORRECTED}
                    or (review_required and state["validation_dispositions"].get(current) !=
                        ValidationDisposition.SUPPORTED_DRAFT.value)):
                return required, superseded, False
            (required if review_required else superseded).add(current)
            derivation = app.repository.derivation_for_output(current)
            if derivation is not None:
                # Entity normalization replaces its source assertion in the normal review set.
                # Retain its raw precursor as lineage without requiring a duplicate acceptance.
                for dependency in derivation.input_observation_ids:
                    replacement = origin is RecordOrigin.NORMALIZED and (
                        observation.extensions.get("original_observation_id") == dependency
                    )
                    pending.append((dependency, not replacement))
        return required, superseded, True

    review_dependencies: set[str] = set()
    superseded_dependencies: set[str] = set()
    for identifier in sorted(identifiers):
        observation, _ = scoped_observation(identifier)
        if observation.attribute_id not in all_attributes:
            continue
        status = state["validation_dispositions"].get(identifier, "unvalidated")
        reason = None
        if observation.value is None:
            reason = "abstention"
        elif app.review.status(identifier) in {ReviewStatus.REJECTED, ReviewStatus.CORRECTED}:
            reason = "rejected_or_superseded"
        elif status != ValidationDisposition.SUPPORTED_DRAFT.value:
            reason = status
        else:
            required, superseded, admissible = dependency_review(identifier)
            if admissible:
                review_dependencies.update(required)
                superseded_dependencies.update(superseded)
            else:
                reason = "unsupported_derivation_input"
        if reason is None:
            admitted.append((observation, status))
        else:
            omissions[reason] += 1
            excluded.append({
                "observation_id": identifier, "attribute_id": observation.attribute_id, "disposition": reason,
            })
    artifacts, counts, projection_issues = {}, {}, []
    retained: set[str] = set()
    if receipt is not None and (not admitted or omissions.get("unsupported_derivation_input")):
        receipt["complete"] = False
    for name, view in handoff.datasets.items():
        rows = []
        for observation, status in admitted:
            if observation.attribute_id in view.attributes:
                row, issues = _row(app, observation, status, view.fields)
                rows.append(row)
                projection_issues.extend({"dataset": name, **issue} for issue in issues)
        retained.update(row["observation_id"] for row in rows)
        content = _json(rows).encode() if rows else _empty_dataset((*MATERIALIZED_COLUMNS, *view.fields))
        media_type = "application/json" if rows else "application/vnd.apache.parquet"
        ref = store.put(
            content, artifact_type="scientific_dataset", media_type=media_type, capability_id=MATERIALIZATION_CAPABILITY,
            capability_version="1.0.0", producing_operation=context.operation.operation_id,
            configuration={"dataset": name, **view.model_dump(mode="json"),
                           **({"collection": receipt} if receipt is not None else {})}, **scope.model_dump(),
        )
        artifacts[name] = ref.artifact_id
        counts[name] = len(rows)
    collection_output = {} if receipt is None else {
        "collection": receipt,
        "source_observation_run_ids": {
            identifier: app.repository.get_observation_context(identifier).workflow_run_id
            for identifier in sorted(review_dependencies)
        },
    }
    return OperationResult.completed({
        "artifacts": artifacts, "observation_ids": sorted(retained), "row_counts": counts,
        "required_review_observation_ids": sorted(review_dependencies),
        "superseded_lineage_observation_ids": sorted(superseded_dependencies - review_dependencies),
        "omitted_by_disposition": dict(omissions), "excluded_observations": excluded,
        **({"context_projection_issues": projection_issues} if projection_issues else {}),
        **collection_output,
    })

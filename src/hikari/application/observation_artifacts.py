"""Build scoped artifact datasets from observations in the current scientific run."""

from __future__ import annotations

import json
from collections import Counter
from functools import cache
from typing import TYPE_CHECKING, Any

from hikari.compiler.artifact_composition import (
    MATERIALIZATION_CAPABILITY,
    MATERIALIZED_COLUMNS,
    ObservationHandoff,
)
from hikari.evidence.models import Observation
from hikari.persistence.models import RecordOrigin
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
    if value is not None and type(value) not in {str, int, float, bool}:
        raise ValueError("An observation context projection must resolve to a scalar or null.")
    return value


def _row(app: ResearchApplication, observation: Observation, status: str, fields: dict[str, str]) -> dict[str, Any]:
    identifier = observation.observation_id
    evidence = []
    for fragment_id in observation.evidence_fragment_ids:
        fragment = app.repository.get_fragment(fragment_id)
        source = app.repository.get_artifact(fragment.artifact_id)
        evidence.append({
            "fragment_id": fragment_id, "artifact_id": source.artifact_id, "source_uri": source.source_uri,
            "source_sha256": source.content_hash, "locator": fragment.location.model_dump(mode="json", exclude_none=True),
        })
    entity = app.repository.get_entity(observation.entity_id)
    derivation = app.repository.derivation_for_output(identifier)
    reference_date = observation.temporal_context.get("reference_date") or observation.temporal_context.get("date")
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
        **{name: _project_context(observation, path) for name, path in fields.items()},
    }


def materialize(
    app: ResearchApplication, store: ScientificArtifactStore, scope: ArtifactScope,
    context: OperationContext, inputs: dict[str, object],
) -> OperationResult:
    handoff = ObservationHandoff.model_validate(context.operation.configuration)
    state = app._input_state(inputs)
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
        if (record.workflow_run_id, record.project_id, record.task_id, record.package_digest) != (
            scope.run_id, scope.project_id, scope.task_id, scope.package_digest,
        ):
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
    artifacts, counts = {}, {}
    retained: set[str] = set()
    for name, view in handoff.datasets.items():
        rows = [_row(app, observation, status, view.fields) for observation, status in admitted
                if observation.attribute_id in view.attributes]
        retained.update(row["observation_id"] for row in rows)
        content = _json(rows).encode() if rows else _empty_dataset((*MATERIALIZED_COLUMNS, *view.fields))
        media_type = "application/json" if rows else "application/vnd.apache.parquet"
        ref = store.put(
            content, artifact_type="scientific_dataset", media_type=media_type, capability_id=MATERIALIZATION_CAPABILITY,
            capability_version="1.0.0", producing_operation=context.operation.operation_id,
            configuration={"dataset": name, **view.model_dump(mode="json")}, **scope.model_dump(),
        )
        artifacts[name] = ref.artifact_id
        counts[name] = len(rows)
    return OperationResult.completed({
        "artifacts": artifacts, "observation_ids": sorted(retained), "row_counts": counts,
        "required_review_observation_ids": sorted(review_dependencies),
        "superseded_lineage_observation_ids": sorted(superseded_dependencies - review_dependencies),
        "omitted_by_disposition": dict(omissions), "excluded_observations": excluded,
    })

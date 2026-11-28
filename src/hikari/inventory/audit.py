"""Compare a named inventory snapshot with reviewed, source-backed observations."""

from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, ConfigDict, Field, model_validator
from referencing import Registry
from referencing.exceptions import Unresolvable

from hikari.evidence.models import EvidenceLocation, Observation
from hikari.inventory.tables import read_table
from hikari.persistence.database import Database
from hikari.persistence.repository import ScientificRepository
from hikari.review.models import ReviewStatus
from hikari.review.service import ReviewService
from hikari.workflow.store import WorkflowStore


class AuditModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AuditField(AuditModel):
    field: str = Field(min_length=1)
    observation_attribute: str | None = Field(default=None, min_length=1)
    comparison: Literal["exact", "normalized_text", "numeric"] = "exact"
    tolerance: Decimal = Field(default=Decimal(0), ge=0)
    unit: str | None = None

    @model_validator(mode="after")
    def validate_comparison(self) -> AuditField:
        if self.comparison != "numeric" and self.tolerance:
            raise ValueError("Only numeric comparisons accept a tolerance.")
        return self


class AuditPolicy(AuditModel):
    record_id_field: str = Field(min_length=1)
    fields: tuple[AuditField, ...] = Field(min_length=1, max_length=16)
    entity_to_record: dict[str, str] = Field(default_factory=dict, max_length=10_000)
    row_schema: dict[str, Any] | None = None

    @model_validator(mode="after")
    def unique_fields(self) -> AuditPolicy:
        names = {item.field for item in self.fields}
        if len(names) != len(self.fields) or self.record_id_field in names:
            raise ValueError("Audit fields must be distinct and separate from the record identifier.")
        return self


class AuditCitation(AuditModel):
    fragment_id: str
    artifact_id: str
    artifact_sha256: str
    source_uri: str
    location: EvidenceLocation


class AuditReference(AuditModel):
    observation_id: str
    status: ReviewStatus
    value: Any
    unit: str | None
    eligible: bool
    reason: str | None = None
    evidence: tuple[AuditCitation, ...] = ()


class AuditFinding(AuditModel):
    record_id: str
    field: str
    original_value: Any = None
    verdict: Literal["confirmed", "contradicted", "insufficient_evidence", "not_checked"]
    reason: str
    suggested_value: Any = None
    references: tuple[AuditReference, ...] = ()


class SchemaIssue(AuditModel):
    record_id: str
    path: tuple[str | int, ...]
    constraint: str


class AuditReport(AuditModel):
    input_sha256: str
    reference_run_id: str
    reference_package_digest: str
    record_count: int
    unmatched_reference_count: int
    verdict_counts: dict[str, int]
    schema_checks_applied: bool
    schema_issues: tuple[SchemaIssue, ...]
    findings: tuple[AuditFinding, ...]


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def _compare(value: Any, reference: Any, policy: AuditField) -> bool | None:
    if value is None or value == "":
        return None
    if policy.comparison == "numeric":
        left, right = _number(value), _number(reference)
        if left is None or right is None:
            return None
        try:
            return abs(left - right) <= policy.tolerance
        except ArithmeticError:
            return None
    if policy.comparison == "normalized_text":
        if not isinstance(value, str) or not isinstance(reference, str):
            return None
        return " ".join(value.casefold().split()) == " ".join(reference.casefold().split())
    if type(value) is not type(reference):
        return None
    return value == reference


def _reference(
    item: Observation, policy: AuditField, repository: ScientificRepository, review: ReviewService,
    baseline_hash: str,
) -> AuditReference:
    status = review.status(item.observation_id)
    lineage = repository.reconstruct_lineage(item.observation_id)
    artifacts = {key: repository.get_artifact(key) for key in lineage.artifact_ids}
    citations = tuple(
        AuditCitation(
            fragment_id=fragment.fragment_id, artifact_id=fragment.artifact_id,
            artifact_sha256=artifacts[fragment.artifact_id].content_hash,
            source_uri=artifacts[fragment.artifact_id].source_uri, location=fragment.location,
        )
        for key in lineage.evidence_fragment_ids
        for fragment in (repository.get_fragment(key),)
    )
    reason = None
    if status is not ReviewStatus.ACCEPTED:
        reason = "The reference observation has not been accepted."
    elif item.value is None or item.conflict_group or not citations:
        reason = "The accepted observation lacks a resolved value or source citation."
    elif any(source.artifact_sha256 == baseline_hash for source in citations):
        reason = "The reference cites the baseline inventory itself."
    elif (policy.unit is not None or policy.comparison == "numeric") and item.unit != policy.unit:
        reason = "The reference unit differs from the audit field unit."
    return AuditReference(
        observation_id=item.observation_id, status=status, value=item.value, unit=item.unit,
        eligible=reason is None, reason=reason, evidence=citations,
    )


def _finding(
    record_id: str, value: Any, policy: AuditField, references: tuple[AuditReference, ...],
) -> AuditFinding:
    accepted = tuple(item for item in references if item.eligible)
    verdict: Literal["confirmed", "contradicted", "insufficient_evidence", "not_checked"]
    suggestion = None
    if not references:
        verdict, reason = "not_checked", "The selected run has no linked observation for this field."
    elif not accepted:
        verdict, reason = "insufficient_evidence", "No linked observation passed the reference eligibility checks."
    elif any(_compare(item.value, accepted[0].value, policy) is not True for item in accepted[1:]):
        verdict, reason = "insufficient_evidence", "Eligible references disagree; resolve the conflict before suggesting a correction."
    else:
        comparisons = tuple(_compare(value, item.value, policy) for item in accepted)
        if all(item is True for item in comparisons):
            verdict, reason = "confirmed", "The inventory value agrees with eligible reviewed evidence."
        elif all(item is False for item in comparisons):
            verdict, reason = "contradicted", "The inventory value differs from eligible reviewed evidence."
            suggestion = accepted[0].value
        else:
            verdict, reason = "insufficient_evidence", "The inventory value is missing, incomparable, or falls on an ambiguous tolerance boundary."
    return AuditFinding(
        record_id=record_id, field=policy.field, original_value=value, verdict=verdict,
        reason=reason, suggested_value=suggestion, references=references,
    )


def audit_inventory(path: Path, policy: AuditPolicy, *, workspace: Path, run_id: str) -> AuditReport:
    rows, digest = read_table(path)
    record_by_id: dict[str, dict[str, Any]] = {}
    for index, row in enumerate(rows, start=1):
        key = row.get(policy.record_id_field)
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"Record {index} requires a nonempty string identifier.")
        if key in record_by_id:
            raise ValueError(f"Duplicate inventory record ID: {key}")
        record_by_id[key] = row
    if set(policy.entity_to_record.values()) - record_by_id.keys():
        raise ValueError("An entity mapping refers to a record outside the supplied inventory sample.")

    issues = []
    if policy.row_schema is not None:
        try:
            Draft202012Validator.check_schema(policy.row_schema)
            validator = Draft202012Validator(policy.row_schema, registry=Registry())
            for key, row in record_by_id.items():
                issues.extend(
                    SchemaIssue(record_id=key, path=tuple(error.absolute_path), constraint=str(error.validator))
                    for error in validator.iter_errors(row)
                )
        except SchemaError as exc:
            raise ValueError(f"Invalid inventory row schema: {exc.message}") from exc
        except Unresolvable as exc:
            raise ValueError("Inventory row schemas must use local references.") from exc

    db_file = workspace / "hikari.sqlite3"
    if not db_file.is_file():
        raise ValueError("Supply the workspace of an existing HIKARI reference run.")
    database = Database(db_file)
    store = WorkflowStore(database)
    run = store.get_run(run_id)
    repository = ScientificRepository(database)
    review = ReviewService(repository, workflow_store=store)
    linked: dict[tuple[str, str], list[Observation]] = defaultdict(list)
    unmatched = 0
    for observation in repository.list_observations(workflow_run_id=run_id):
        record_id = (
            policy.entity_to_record.get(observation.entity_id)
            if policy.entity_to_record else observation.entity_id
        )
        if record_id is None or record_id not in record_by_id:
            unmatched += 1
        else:
            linked[(record_id, observation.attribute_id)].append(observation)
    findings = tuple(
        _finding(key, row.get(field.field), field, tuple(
            _reference(item, field, repository, review, digest)
            for item in linked[(key, field.observation_attribute or field.field)]
        ))
        for key, row in record_by_id.items() for field in policy.fields
    )
    return AuditReport(
        input_sha256=digest, reference_run_id=run_id,
        reference_package_digest=run.workflow.package_digest,
        record_count=len(rows), unmatched_reference_count=unmatched,
        verdict_counts=dict(Counter(item.verdict for item in findings)),
        schema_checks_applied=policy.row_schema is not None,
        schema_issues=tuple(issues), findings=findings,
    )

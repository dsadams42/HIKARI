"""Assess bounded documentary claims from operator-supplied citations and scope."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from pydantic import Field

from hikari.acquisition.base import AcquisitionProvider
from hikari.inventory.feasibility import (
    Digest,
    FeasibilityBundle,
    FeasibilityClaim,
    Identifier,
    _claim_links,
)
from hikari.inventory.tables import _reject_constant, _unique_object, read_document
from hikari.inventory.workflow_adapters import OperatorConfig, OperatorDefinition


RelationshipKind = Literal[
    "declared_revision", "declared_repeat", "same_documented_estimate", "shared_source", "independence_unestablished",
]
_RELATIONSHIP_ORDER: tuple[RelationshipKind, ...] = (
    "declared_revision", "declared_repeat", "same_documented_estimate", "shared_source", "independence_unestablished",
)


class ClaimReconciliationConfig(OperatorConfig):
    as_of: date | None = None


class SourceRelationshipConfig(ClaimReconciliationConfig):
    max_relationships: int = Field(default=100, strict=True, ge=1, le=500)


class ClaimScope(OperatorConfig):
    quantity: str
    unit: str
    area_ids: tuple[str, ...]
    observation_window: tuple[date, date] | None
    qualifiers_sha256: Digest


class CitationReference(OperatorConfig):
    artifact_id: Identifier
    artifact_sha256: Digest
    fragment_id: Identifier


class ClaimReference(OperatorConfig):
    claim_id: Identifier
    value: Decimal
    scope: ClaimScope
    published_on: date
    origin_id: Identifier
    review_status: Literal["reviewed", "unreviewed", "rejected"]
    revises_claim_id: Identifier | None
    reports_claim_id: Identifier | None
    citation: CitationReference


class SourceRelationship(OperatorConfig):
    claim_id: Identifier
    related_claim_id: Identifier
    kind: RelationshipKind
    basis: tuple[str, ...]
    exact_declared_scope_match: bool


class _AssessmentReport(OperatorConfig):
    schema_version: Literal["1.0.0"] = "1.0.0"
    evidence_sha256: Digest
    as_of: date | None
    citation_verification: Literal["operator_supplied"] = "operator_supplied"
    scientific_approval_required: Literal[True] = True
    independence_verified: Literal[False] = False
    excluded_after_cutoff_claim_ids: tuple[Identifier, ...]
    excluded_rejected_claim_ids: tuple[Identifier, ...]


class SourceRelationshipReport(_AssessmentReport):
    assessed_claim_ids: tuple[Identifier, ...]
    relationships: tuple[SourceRelationship, ...]
    relationship_counts: dict[RelationshipKind, int]
    omitted_relationship_count: int = Field(ge=0)
    limitations: tuple[str, ...] = (
        "The supplied metadata describes citation identity, shared provenance, and declared reporting links.",
        "Source independence requires independent evidence and separate review.",
    )


class ClaimedValue(OperatorConfig):
    value: Decimal
    claim_ids: tuple[Identifier, ...]


class ClaimFinding(OperatorConfig):
    scope: ClaimScope
    finding: Literal["scope_incomplete", "documentary_conflict", "same_stated_value", "single_claim"]
    values: tuple[ClaimedValue, ...]


class ClaimReconciliationReport(_AssessmentReport):
    claims: tuple[ClaimReference, ...]
    findings: tuple[ClaimFinding, ...]
    limitations: tuple[str, ...] = (
        "Claims are compared by exact declared quantity, unit, areas, observation dates and qualifiers.",
        "The report retains divergent values and revision links for review. Scientific interpretation and selection require a reviewer.",
    )


def _load_evidence(path: Path) -> tuple[tuple[FeasibilityClaim, ...], str]:
    content, digest = read_document(path)
    try:
        payload = json.loads(
            content, parse_float=Decimal, parse_constant=_reject_constant, object_pairs_hook=_unique_object,
        )
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise ValueError("Expected a valid documentary evidence bundle.") from exc
    claims = FeasibilityBundle.model_validate(payload).claims
    _claim_links(claims)
    return tuple(sorted(claims, key=lambda claim: claim.claim_id)), digest


def _partition_claims(
    claims: tuple[FeasibilityClaim, ...], as_of: date | None,
) -> tuple[tuple[FeasibilityClaim, ...], tuple[str, ...], tuple[str, ...]]:
    considered = tuple(claim for claim in claims if as_of is None or claim.published_on <= as_of)
    current = tuple(claim for claim in considered if claim.review_status != "rejected")
    return (
        current,
        tuple(claim.claim_id for claim in claims if as_of is not None and claim.published_on > as_of),
        tuple(claim.claim_id for claim in considered if claim.review_status == "rejected"),
    )


def _scope(claim: FeasibilityClaim) -> ClaimScope:
    canonical_qualifiers = json.dumps(sorted(set(claim.qualifiers)), ensure_ascii=False, separators=(",", ":"))
    return ClaimScope(
        quantity=claim.quantity, unit=claim.unit, area_ids=tuple(sorted(claim.area_ids)),
        observation_window=claim.window, qualifiers_sha256=hashlib.sha256(canonical_qualifiers.encode()).hexdigest(),
    )


def _relationship(
    first: FeasibilityClaim, second: FeasibilityClaim, scopes: Mapping[str, ClaimScope],
) -> tuple[FeasibilityClaim, FeasibilityClaim, RelationshipKind, tuple[str, ...], bool] | None:
    matches_scope = first.window is not None and scopes[first.claim_id] == scopes[second.claim_id]
    same_artifact = first.citation.artifact_sha256 == second.citation.artifact_sha256
    same_fragment = same_artifact and first.citation.fragment_id == second.citation.fragment_id
    shared = tuple(indicator for indicator, matches in (
        ("shared_artifact_sha256", same_artifact), ("shared_fragment_id", same_fragment),
        ("shared_origin_id", first.origin_id == second.origin_id),
    ) if matches)
    for claim, related in ((first, second), (second, first)):
        if claim.revises_claim_id == related.claim_id:
            return claim, related, "declared_revision", ("operator_declared_link", *shared), matches_scope
        if claim.reports_claim_id == related.claim_id:
            return claim, related, "declared_repeat", ("operator_declared_link", *shared), matches_scope
    if same_fragment and matches_scope and first.value == second.value:
        return first, second, "same_documented_estimate", (*shared, "same_declared_scope_and_value"), matches_scope
    if shared:
        return first, second, "shared_source", shared, matches_scope
    if matches_scope:
        return first, second, "independence_unestablished", ("same_declared_scope",), matches_scope
    return None


def assess_source_relationships(path: Path, config: SourceRelationshipConfig) -> SourceRelationshipReport:
    claims, digest = _load_evidence(path)
    active, future, rejected = _partition_claims(claims, config.as_of)
    scopes = {claim.claim_id: _scope(claim) for claim in active}
    counts = Counter(dict.fromkeys(_RELATIONSHIP_ORDER, 0))
    retained: dict[RelationshipKind, list[SourceRelationship]] = defaultdict(list)
    for first, second in combinations(active, 2):
        if (result := _relationship(first, second, scopes)) is None:
            continue
        claim, related, kind, basis, scope_match = result
        counts[kind] += 1
        if len(retained[kind]) < config.max_relationships:
            retained[kind].append(SourceRelationship(
                claim_id=claim.claim_id, related_claim_id=related.claim_id, kind=kind,
                basis=basis, exact_declared_scope_match=scope_match,
            ))
    relationships = tuple(
        relationship for kind in _RELATIONSHIP_ORDER for relationship in retained[kind]
    )[:config.max_relationships]
    return SourceRelationshipReport(
        evidence_sha256=digest, as_of=config.as_of,
        excluded_after_cutoff_claim_ids=future, excluded_rejected_claim_ids=rejected,
        assessed_claim_ids=tuple(scopes), relationships=relationships, relationship_counts=dict(counts),
        omitted_relationship_count=sum(counts.values()) - len(relationships),
    )


def _claim_reference(claim: FeasibilityClaim, scope: ClaimScope) -> ClaimReference:
    return ClaimReference(
        claim_id=claim.claim_id, value=claim.value, scope=scope, published_on=claim.published_on,
        origin_id=claim.origin_id, review_status=claim.review_status,
        revises_claim_id=claim.revises_claim_id, reports_claim_id=claim.reports_claim_id,
        citation=CitationReference(
            artifact_id=claim.citation.artifact_id, artifact_sha256=claim.citation.artifact_sha256,
            fragment_id=claim.citation.fragment_id,
        ),
    )


def _finding(scope: ClaimScope, claims: list[FeasibilityClaim]) -> ClaimFinding:
    grouped: dict[Decimal, list[str]] = defaultdict(list)
    for claim in claims:
        grouped[claim.value].append(claim.claim_id)
    if scope.observation_window is None:
        finding = "scope_incomplete"
    elif len(grouped) > 1:
        finding = "documentary_conflict"
    elif len(claims) > 1:
        finding = "same_stated_value"
    else:
        finding = "single_claim"
    return ClaimFinding(
        scope=scope, finding=finding,
        values=tuple(ClaimedValue(value=value, claim_ids=tuple(grouped[value])) for value in sorted(grouped)),
    )


def reconcile_documentary_claims(path: Path, config: ClaimReconciliationConfig) -> ClaimReconciliationReport:
    claims, digest = _load_evidence(path)
    active, future, rejected = _partition_claims(claims, config.as_of)
    scopes = {claim.claim_id: _scope(claim) for claim in claims}
    by_scope: dict[ClaimScope, list[FeasibilityClaim]] = defaultdict(list)
    for claim in active:
        by_scope[scopes[claim.claim_id]].append(claim)
    return ClaimReconciliationReport(
        evidence_sha256=digest, as_of=config.as_of,
        excluded_after_cutoff_claim_ids=future, excluded_rejected_claim_ids=rejected,
        claims=tuple(_claim_reference(claim, scopes[claim.claim_id]) for claim in claims),
        findings=tuple(_finding(scope, group) for scope, group in by_scope.items()),
    )


def _source_relationship_operator(
    config: SourceRelationshipConfig, inputs: Mapping[str, Path], *, workspace: Path,
    provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    return {"report": assess_source_relationships(inputs["evidence"], config).model_dump_json().encode("utf-8")}


def _claim_reconciliation_operator(
    config: ClaimReconciliationConfig, inputs: Mapping[str, Path], *, workspace: Path,
    provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    return {"report": reconcile_documentary_claims(inputs["evidence"], config).model_dump_json().encode("utf-8")}


SCIENTIFIC_ASSESSMENT_OPERATORS = MappingProxyType({
    "source_relationship_assessment": OperatorDefinition(
        "source_relationship_assessment", "1.0.0", SourceRelationshipConfig,
        {"evidence": ("feasibility_evidence",)}, {"report": "source_relationship_report"}, _source_relationship_operator,
    ),
    "claim_reconciliation": OperatorDefinition(
        "claim_reconciliation", "1.0.0", ClaimReconciliationConfig,
        {"evidence": ("feasibility_evidence",)}, {"report": "claim_reconciliation_report"}, _claim_reconciliation_operator,
    ),
})

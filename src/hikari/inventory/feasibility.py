"""Screen local, citation-backed evidence against explicit feasibility prerequisites.

The assessment compares reviewed evidence within declared quantity, unit, time,
and area scopes. It returns a draft feasibility finding and an evidence trail.
Source review, grouping by upstream origin, and methodology selection are
operator inputs. This operation performs no source retrieval or estimation.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from itertools import chain
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from hikari.evidence.models import EvidenceLocation
from hikari.inventory.catalog import public_uri_key
from hikari.inventory.tables import read_json
from hikari.persistence.repository import ScientificRepository


Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
ObservationWindow = tuple[date, date]


class FeasibilityModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class FeasibilityCitation(FeasibilityModel):
    artifact_id: Identifier
    artifact_sha256: Digest
    fragment_id: Identifier
    source_uri: str | None = None
    location: EvidenceLocation = Field(default_factory=EvidenceLocation)
    excerpt: Description | None = None

    @field_validator("source_uri")
    @classmethod
    def source_address_is_public(cls, value: str | None) -> str | None:
        if value is not None and public_uri_key(value) is None:
            raise ValueError("Source address must be a safe public HTTP URL. For local artifacts, omit it.")
        return value


class FeasibilityClaim(FeasibilityModel):
    claim_id: Identifier
    area_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=50)
    quantity: Label
    unit: Label
    value: Decimal = Field(allow_inf_nan=False, max_digits=32, decimal_places=12)
    observed_from: date | None = None
    observed_through: date | None = None
    published_on: date
    origin_id: Identifier
    review_status: Literal["reviewed", "unreviewed", "rejected"] = "unreviewed"
    revises_claim_id: Identifier | None = None
    reports_claim_id: Identifier | None = None
    qualifiers: tuple[Description, ...] = Field(default=(), max_length=10)
    citation: FeasibilityCitation

    @model_validator(mode="after")
    def validate_claim(self) -> FeasibilityClaim:
        if len(set(self.area_ids)) != len(self.area_ids):
            raise ValueError("Claim area IDs must be distinct.")
        if (self.observed_from is None) != (self.observed_through is None):
            raise ValueError("Supply both observation dates or leave both unknown.")
        if self.window is not None and not self.window[0] <= self.window[1] <= self.published_on:
            raise ValueError("Observation dates must be ordered and end by publication.")
        if self.revises_claim_id is not None and self.reports_claim_id is not None:
            raise ValueError("A claim cannot both revise and repeat another claim.")
        return self

    @property
    def window(self) -> ObservationWindow | None:
        if self.observed_from is None or self.observed_through is None:
            return None
        return self.observed_from, self.observed_through


class FeasibilityDataset(FeasibilityModel):
    dataset_id: Identifier
    title: Label
    publisher: Label | None = None
    coverage: Description | None = None
    temporal_coverage: Description | None = None
    methodology: Description | None = None
    license: Label | None = None
    access_conditions: Description | None = None
    access_status: Literal["unknown", "documented", "metadata_probe", "sample_inspected"] = "unknown"
    documented_on: date | None = None
    access_checked_on: date | None = None
    documentation_citation: FeasibilityCitation
    access_citation: FeasibilityCitation | None = None

    @model_validator(mode="after")
    def validate_access_claim(self) -> FeasibilityDataset:
        if self.access_status in {"metadata_probe", "sample_inspected"} and (
            self.access_checked_on is None or self.access_citation is None
        ):
            raise ValueError("Access or sample checks require a dated access citation.")
        return self


class FeasibilityBundle(FeasibilityModel):
    claims: tuple[FeasibilityClaim, ...] = Field(default=(), max_length=500)
    datasets: tuple[FeasibilityDataset, ...] = Field(default=(), max_length=100)


class FeasibilityRequirement(FeasibilityModel):
    requirement_id: Identifier
    quantity: Label
    unit: Label
    min_independent_sources: int = Field(default=1, ge=1, le=10)
    temporal_match: Literal["exact_window", "contained_window"] = "exact_window"
    required_for_overall_assessment: bool = True


class CandidateMethodology(FeasibilityModel):
    method_id: Identifier
    description: Description
    required_requirements: tuple[Identifier, ...] = Field(min_length=1, max_length=50)
    required_sampled_datasets: tuple[Identifier, ...] = Field(default=(), max_length=50)
    assumptions: tuple[Description, ...] = Field(default=(), max_length=50)
    unresolved_requirements: tuple[Description, ...] = Field(default=(), max_length=50)


class FeasibilityPolicy(FeasibilityModel):
    objective: Description
    as_of: date
    window_start: date
    window_end: date
    area_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=50)
    requirements: tuple[FeasibilityRequirement, ...] = Field(min_length=1, max_length=50)
    methodologies: tuple[CandidateMethodology, ...] = Field(default=(), max_length=20)

    @model_validator(mode="after")
    def validate_scope(self) -> FeasibilityPolicy:
        if not self.window_start <= self.window_end <= self.as_of:
            raise ValueError("The assessment window must be ordered and end by the publication cutoff.")
        requirement_ids = {item.requirement_id for item in self.requirements}
        if len(requirement_ids) != len(self.requirements) or len(set(self.area_ids)) != len(self.area_ids):
            raise ValueError("Policy requirement and area IDs must be distinct.")
        if len({item.method_id for item in self.methodologies}) != len(self.methodologies):
            raise ValueError("Methodology IDs must be distinct.")
        for item in self.methodologies:
            if set(item.required_requirements) - requirement_ids:
                raise ValueError("Methodologies must reference defined evidence requirements.")
        if not self.methodologies and not any(item.required_for_overall_assessment for item in self.requirements):
            raise ValueError("Assessment requires a methodology or at least one mandatory evidence requirement.")
        return self


class ClaimAssessment(FeasibilityModel):
    claim: FeasibilityClaim
    limitations: tuple[str, ...]


class RequirementAssessment(FeasibilityModel):
    area_id: Identifier
    requirement: FeasibilityRequirement
    finding: Literal["satisfied", "conflicting_evidence", "insufficient_evidence"]
    evidence_claim_ids: tuple[Identifier, ...]
    conflicting_claim_ids: tuple[Identifier, ...]
    independent_source_count: int


class MethodologyAssessment(FeasibilityModel):
    methodology: CandidateMethodology
    finding: Literal["candidate_for_review", "prerequisites_unmet"]
    gaps: tuple[Description, ...]


class FeasibilityReport(FeasibilityModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    policy_sha256: Digest
    evidence_sha256: Digest
    objective: Description
    as_of: date
    window_start: date
    window_end: date
    finding: Literal["evidence_ready_for_review", "insufficient_evidence"]
    citation_verification: Literal["operator_supplied", "repository_links_checked"]
    scientific_approval_required: Literal[True] = True
    requirements: tuple[RequirementAssessment, ...]
    evidence_table: tuple[ClaimAssessment, ...]
    dataset_inventory: tuple[FeasibilityDataset, ...]
    methodologies: tuple[MethodologyAssessment, ...]
    limitations: tuple[str, ...] = (
        "Source citations, review states and upstream origin identifiers are supplied by the operator.",
        "This report screens evidence coverage and consistency against the supplied policy.",
        "A separate scientific review must establish fitness for use, including access and methodology.",
    )


def _claim_links(claims: tuple[FeasibilityClaim, ...]) -> dict[str, FeasibilityClaim]:
    index = {claim.claim_id: claim for claim in claims}
    if len(index) != len(claims):
        raise ValueError("Evidence claim IDs must be distinct.")
    parents = {}
    for claim in claims:
        target_id = claim.revises_claim_id or claim.reports_claim_id
        if target_id is None:
            continue
        if target_id not in index:
            raise ValueError("A revision or repeated report references an unknown claim ID.")
        target = index[target_id]
        if (
            (target.quantity, target.unit, target.window, target.origin_id) !=
            (claim.quantity, claim.unit, claim.window, claim.origin_id)
            or set(target.area_ids) != set(claim.area_ids)
        ):
            raise ValueError("Revision or repeated report must refer to the same quantity, unit, geography, observation dates and upstream origin.")
        if claim.published_on < target.published_on:
            raise ValueError("A revision or repeated report cannot predate its source.")
        if claim.revises_claim_id and target.reports_claim_id:
            raise ValueError("A revision must reference the underlying claim rather than a repeat report.")
        if claim.reports_claim_id and claim.value != target.value:
            raise ValueError("A repeated report must preserve the value of its source.")
        parents[claim.claim_id] = target_id
    for child in parents:
        seen = {child}
        while child in parents:
            child = parents[child]
            if child in seen:
                raise ValueError("Revision and repeated-report relationships must be acyclic.")
            seen.add(child)
    return index


def _superseded(claims: tuple[FeasibilityClaim, ...], as_of: date) -> set[str]:
    index = _claim_links(claims)
    superseded: set[str] = set()
    for claim in claims:
        if claim.review_status != "reviewed" or claim.published_on > as_of:
            continue
        target = claim.revises_claim_id
        while target is not None and target not in superseded:
            superseded.add(target)
            target = index[target].revises_claim_id
    return superseded


def _overlaps(claims: tuple[FeasibilityClaim, ...]) -> tuple[set[str], set[str]]:
    geographic: set[str] = set()
    temporal: set[str] = set()
    for index, first in enumerate(claims):
        if first.window is None:
            continue
        for second in claims[index + 1:]:
            if second.window is None or (first.quantity, first.unit) != (second.quantity, second.unit):
                continue
            if max(first.window[0], second.window[0]) > min(first.window[1], second.window[1]):
                continue
            first_areas, second_areas = set(first.area_ids), set(second.area_ids)
            if first_areas.isdisjoint(second_areas):
                continue
            identifiers = (first.claim_id, second.claim_id)
            if first_areas != second_areas:
                geographic.update(identifiers)
            if first.window != second.window:
                temporal.update(identifiers)
    return geographic, temporal


def _independent_count(claims: list[FeasibilityClaim]) -> int:
    groups: list[tuple[set[str], set[str]]] = []
    for claim in claims:
        origins, digests = {claim.origin_id}, {claim.citation.artifact_sha256}
        existing = []
        for origin_group, digest_group in groups:
            if claim.origin_id in origin_group or claim.citation.artifact_sha256 in digest_group:
                origins |= origin_group
                digests |= digest_group
            else:
                existing.append((origin_group, digest_group))
        groups = [*existing, (origins, digests)]
    return len(groups)


def _eligible(
    requirement: FeasibilityRequirement,
    area_id: str,
    policy: FeasibilityPolicy,
    active_claims: tuple[FeasibilityClaim, ...],
) -> RequirementAssessment:
    by_window: dict[ObservationWindow, list[FeasibilityClaim]] = defaultdict(list)
    for claim in active_claims:
        window = claim.window
        if (
            window is None or claim.area_ids != (area_id,)
            or (claim.quantity, claim.unit) != (requirement.quantity, requirement.unit)
        ):
            continue
        if requirement.temporal_match == "exact_window" and window != (policy.window_start, policy.window_end):
            continue
        if not policy.window_start <= window[0] <= window[1] <= policy.window_end:
            continue
        by_window[window].append(claim)
    conflicts = tuple(sorted(
        claim.claim_id for group in by_window.values() if len({item.value for item in group}) > 1
        for claim in group
    ))
    independent = max((_independent_count(group) for group in by_window.values()), default=0)
    return RequirementAssessment(
        area_id=area_id, requirement=requirement,
        finding=(
            "conflicting_evidence" if conflicts else "satisfied"
            if independent >= requirement.min_independent_sources else "insufficient_evidence"
        ),
        evidence_claim_ids=tuple(sorted(claim.claim_id for group in by_window.values() for claim in group)),
        conflicting_claim_ids=conflicts, independent_source_count=independent,
    )


def _assess_methods(
    policy: FeasibilityPolicy,
    assessments: tuple[RequirementAssessment, ...],
    datasets: tuple[FeasibilityDataset, ...],
) -> tuple[MethodologyAssessment, ...]:
    eligible_samples = {
        item.dataset_id for item in datasets
        if item.access_status == "sample_inspected" and item.access_checked_on is not None
        and item.access_checked_on <= policy.as_of
        and (item.documented_on is None or item.documented_on <= policy.as_of)
    }
    outputs = []
    for method in policy.methodologies:
        gaps = [*method.unresolved_requirements]
        for item in assessments:
            if item.finding != "satisfied" and item.requirement.requirement_id in method.required_requirements:
                gaps.append(f"{item.area_id}/{item.requirement.requirement_id}: {item.finding}.")
        for dataset_id in method.required_sampled_datasets:
            if dataset_id not in eligible_samples:
                gaps.append(f"{dataset_id}: a dated and cited sample inspection is needed.")
        outputs.append(MethodologyAssessment(
            methodology=method, finding="prerequisites_unmet" if gaps else "candidate_for_review",
            gaps=tuple(dict.fromkeys(gaps)),
        ))
    return tuple(outputs)


def _verify_citations(bundle: FeasibilityBundle, repository: ScientificRepository) -> None:
    for citation in chain(
        (item.citation for item in bundle.claims),
        (item.documentation_citation for item in bundle.datasets),
        (item.access_citation for item in bundle.datasets if item.access_citation is not None),
    ):
        try:
            artifact = repository.get_artifact(citation.artifact_id)
            fragment = repository.get_fragment(citation.fragment_id)
        except KeyError:
            raise ValueError("An assessment citation does not resolve in the supplied repository.") from None
        location = fragment.location.model_dump()
        if (
            artifact.artifact_id != fragment.artifact_id
            or artifact.content_hash != citation.artifact_sha256
            or (
                citation.source_uri is not None
                and public_uri_key(citation.source_uri) != public_uri_key(artifact.source_uri)
            )
            or (citation.excerpt is not None and citation.excerpt not in fragment.content)
            or any(location[key] != value for key, value in citation.location.model_dump(exclude_none=True).items())
        ):
            raise ValueError("An assessment citation does not match the stored evidence.")


def assess_feasibility(
    policy_path: Path, evidence_path: Path, *, repository: ScientificRepository | None = None,
) -> FeasibilityReport:
    """Read bounded JSON files and optionally resolve citations against saved evidence."""
    policy_data, policy_digest = read_json(policy_path)
    evidence_data, evidence_digest = read_json(evidence_path)
    policy = FeasibilityPolicy.model_validate(policy_data)
    bundle = FeasibilityBundle.model_validate(evidence_data)
    if len({item.dataset_id for item in bundle.datasets}) != len(bundle.datasets):
        raise ValueError("Evidence dataset IDs must be distinct.")
    superseded = _superseded(bundle.claims, policy.as_of)
    if repository is not None:
        _verify_citations(bundle, repository)
    active = tuple(
        claim for claim in bundle.claims
        if claim.review_status == "reviewed" and claim.published_on <= policy.as_of
        and claim.claim_id not in superseded and not claim.reports_claim_id
    )
    geographies, periods = _overlaps(active)
    quantities = {(item.quantity, item.unit) for item in policy.requirements}
    area_ids = set(policy.area_ids)
    evidence_table = []
    for claim in bundle.claims:
        limitations = []
        if claim.claim_id in superseded:
            limitations.append("superseded")
        if claim.reports_claim_id:
            limitations.append("repeated_report")
        if claim.review_status != "reviewed":
            limitations.append(claim.review_status)
        if claim.published_on > policy.as_of:
            limitations.append("publication_after_cutoff")
        if claim.window is None:
            limitations.append("observation_dates_unknown")
        elif not policy.window_start <= claim.window[0] <= claim.window[1] <= policy.window_end:
            limitations.append("observation_window_outside_scope")
        if len(claim.area_ids) > 1:
            limitations.append("combined_geography")
        if not area_ids.intersection(claim.area_ids):
            limitations.append("geography_outside_scope")
        if (claim.quantity, claim.unit) not in quantities:
            limitations.append("quantity_or_unit_outside_scope")
        if claim.claim_id in geographies:
            limitations.append("overlapping_geography")
        if claim.claim_id in periods:
            limitations.append("overlapping_observation_windows")
        evidence_table.append(ClaimAssessment(claim=claim, limitations=tuple(limitations)))
    assessments = tuple(
        _eligible(requirement, area_id, policy, active)
        for area_id in policy.area_ids for requirement in policy.requirements
    )
    methodologies = _assess_methods(policy, assessments, bundle.datasets)
    ready = (
        all(item.finding == "satisfied" for item in assessments if item.requirement.required_for_overall_assessment)
        and (not methodologies or any(item.finding == "candidate_for_review" for item in methodologies))
    )
    return FeasibilityReport(
        policy_sha256=policy_digest, evidence_sha256=evidence_digest, objective=policy.objective,
        as_of=policy.as_of, window_start=policy.window_start, window_end=policy.window_end,
        finding="evidence_ready_for_review" if ready else "insufficient_evidence",
        citation_verification="operator_supplied" if repository is None else "repository_links_checked",
        requirements=assessments, evidence_table=tuple(evidence_table),
        dataset_inventory=bundle.datasets, methodologies=methodologies,
    )

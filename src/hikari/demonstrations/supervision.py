"""Authority and deterministic representations for declared adaptation material."""

import re
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator


class SupervisionKind(StrEnum):
    PROCEDURE = "procedure"
    TRAJECTORY = "trajectory"
    CORRECTION = "correction"
    CONTRAST = "contrast"
    CONSTRAINT = "constraint"
    BEHAVIOR = "behavior"


EvidenceOrigin = Literal["observed", "expert_supplied", "synthetic", "reconstructed"]


class SupervisionEligibility(StrEnum):
    EXPLORATORY = "exploratory"
    VERIFIED_PROPERTY = "verified_property"
    ADJUDICATED = "adjudicated"
    CONTRAST_ONLY = "contrast_only"
    EVALUATION_ONLY = "evaluation_only"


class SupervisionAuthority(StrEnum):
    HISTORICAL_DRAFT = "historical_draft"
    UNREVIEWED_OBSERVATION = "unreviewed_observation"
    EVIDENCE_LINKED_OBSERVATION = "evidence_linked_observation"
    DETERMINISTICALLY_VERIFIED = "deterministically_verified"
    SCIENTIST_ADJUDICATED = "scientist_adjudicated"
    REJECTED_OBSERVATION = "rejected_observation"
    CORRECTED_OBSERVATION = "corrected_observation"
    RECONSTRUCTED_PROCEDURE = "reconstructed_procedure"
    OBSERVED_TRAJECTORY = "observed_trajectory"
    SYNTHETIC_ADJUDICATED = "synthetic_adjudicated"
    INDEPENDENT_EVALUATION_REFERENCE = "independent_evaluation_reference"

    @property
    def eligibility(self) -> SupervisionEligibility:
        return {
            self.DETERMINISTICALLY_VERIFIED: SupervisionEligibility.VERIFIED_PROPERTY,
            self.SCIENTIST_ADJUDICATED: SupervisionEligibility.ADJUDICATED,
            self.REJECTED_OBSERVATION: SupervisionEligibility.CONTRAST_ONLY,
            self.SYNTHETIC_ADJUDICATED: SupervisionEligibility.ADJUDICATED,
            self.INDEPENDENT_EVALUATION_REFERENCE: SupervisionEligibility.EVALUATION_ONLY,
        }.get(self, SupervisionEligibility.EXPLORATORY)


def require_adaptation_authority(authority: SupervisionAuthority) -> SupervisionAuthority:
    if authority.eligibility is SupervisionEligibility.EVALUATION_ONLY:
        raise ValueError("Keep independent evaluation references outside adaptation materials.")
    return authority


class SupervisionDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: SupervisionKind
    origin: EvidenceOrigin
    authority: SupervisionAuthority | None = None

    @property
    def resolved_authority(self) -> SupervisionAuthority:
        if self.authority is not None:
            return self.authority
        if self.kind is SupervisionKind.TRAJECTORY and self.origin == "observed":
            return SupervisionAuthority.OBSERVED_TRAJECTORY
        if self.kind in {SupervisionKind.PROCEDURE, SupervisionKind.TRAJECTORY} and self.origin == "reconstructed":
            return SupervisionAuthority.RECONSTRUCTED_PROCEDURE
        return SupervisionAuthority.UNREVIEWED_OBSERVATION

    @model_validator(mode="after")
    def validate_training_authority(self) -> Self:
        authority = require_adaptation_authority(self.resolved_authority)
        if authority.eligibility is SupervisionEligibility.CONTRAST_ONLY and self.kind not in {
            SupervisionKind.CORRECTION, SupervisionKind.CONTRAST,
        }:
            raise ValueError("Rejected observations can be declared only as correction or contrast examples.")
        if authority is SupervisionAuthority.SYNTHETIC_ADJUDICATED and self.origin != "synthetic":
            raise ValueError("Synthetic adjudication requires synthetic origin.")
        if authority is SupervisionAuthority.OBSERVED_TRAJECTORY and (
            self.kind is not SupervisionKind.TRAJECTORY or self.origin != "observed"
        ):
            raise ValueError("Observed trajectories require observed trajectory material.")
        if authority is SupervisionAuthority.RECONSTRUCTED_PROCEDURE and (
            self.origin != "reconstructed" or self.kind not in {SupervisionKind.PROCEDURE, SupervisionKind.TRAJECTORY}
        ):
            raise ValueError("Reconstructed procedures require reconstructed procedure or trajectory material.")
        return self


class SupervisionRepresentation(StrEnum):
    EXCERPT = "excerpt"
    SECTION_AWARE = "section_aware"


class SupervisionExcerpt(SupervisionDescriptor):
    artifact_id: str
    sha256: str
    excerpt: str
    truncated: bool
    representation: SupervisionRepresentation = SupervisionRepresentation.EXCERPT


_HEADINGS = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+([^\r\n]+)", re.MULTILINE)
_PARAGRAPH_BREAKS = re.compile(r"\r?\n[ \t]*\r?\n")
_PRIORITY_WORDS = {
    SupervisionKind.PROCEDURE: {"method", "methods", "procedure", "procedures", "protocol", "steps", "workflow"},
    SupervisionKind.TRAJECTORY: {"actions", "events", "execution", "steps", "trace", "trajectory"},
    SupervisionKind.CORRECTION: {"amendment", "corrected", "correction", "corrections", "feedback", "rationale"},
    SupervisionKind.CONTRAST: {"comparison", "contrast", "counterexample", "negative", "rejection"},
    SupervisionKind.CONSTRAINT: {"conditions", "constraint", "constraints", "criteria", "requirements", "scope"},
    SupervisionKind.BEHAVIOR: {"behavior", "behaviour", "completion", "expectations", "metrics", "outcomes", "retries"},
}


def supervision_ranges(
    source: str, kind: SupervisionKind, representation: SupervisionRepresentation, allowance: int,
) -> tuple[tuple[int, int], ...]:
    """Return half-open character ranges into the redacted, normalized source."""
    if representation is SupervisionRepresentation.EXCERPT or len(source) <= allowance:
        return ((0, min(len(source), allowance)),)
    headings = list(_HEADINGS.finditer(source))
    if headings:
        boundaries = sorted({0, len(source), *(heading.start() for heading in headings)})
        prioritized = {
            heading.start() for heading in headings
            if set(re.findall(r"[a-z]+", heading.group(1).casefold())) & _PRIORITY_WORDS[kind]
        }
    else:
        boundaries = [0, *(match.end() for match in _PARAGRAPH_BREAKS.finditer(source)), len(source)]
        prioritized = set()
    sections = sorted(zip(boundaries, boundaries[1:]), key=lambda span: (span[0] not in prioritized, span[0]))
    priority_sections = [(start, end) for start, end in sections if start in prioritized]
    if priority_sections and all(end - start > allowance for start, end in priority_sections):
        start, _ = priority_sections[0]
        return ((start, start + allowance),)
    selected = []
    remaining = allowance
    for start, end in sections:
        if end - start > remaining:
            continue
        selected.append((start, end))
        remaining -= end - start
    if not selected:
        start, end = sections[0]
        selected.append((start, min(end, start + allowance)))
    return tuple(sorted(selected))

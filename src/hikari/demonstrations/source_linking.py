"""Backend-neutral semantic linking of historical claims to archived evidence."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import (
    IDENTIFIER_PATTERN,
    ExecutionBudget,
    ReasoningRequest,
    ReasoningStatus,
)
from hikari.core.redaction import is_sensitive_key, redact_text
from hikari.demonstrations.models import DatasetPartition
from hikari.demonstrations.source_preparation import _write_json, write_source_packet
from hikari.demonstrations.source_selection import select_representative_claims
from hikari.demonstrations.sources import (
    EvidenceRelationshipStatus,
    EvidenceVerificationStatus,
    HistoricalCandidateClaim,
    HistoricalCitationScope,
    HistoricalEvidenceLink,
    HistoricalSourcePacket,
    load_source_packet,
    source_snapshot_path,
    source_snapshot_text,
)


class SourceLinkingModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HistoricalSourceSegment(SourceLinkingModel):
    segment_id: str = Field(pattern=IDENTIFIER_PATTERN)
    source_id: str = Field(pattern=IDENTIFIER_PATTERN)
    content: str = Field(min_length=1)
    character_start: int = Field(ge=0)
    character_end: int = Field(gt=0)


class EvidenceLinkProposal(SourceLinkingModel):
    claim_id: str = Field(pattern=IDENTIFIER_PATTERN)
    source_id: str = Field(pattern=IDENTIFIER_PATTERN)
    segment_id: str = Field(pattern=IDENTIFIER_PATTERN)
    supporting_quote: str | None = Field(default=None, max_length=8000)
    relationship_status: EvidenceRelationshipStatus
    value_match: bool | None = None
    unit_match: bool | None = None


class EvidenceLinkProposalSet(SourceLinkingModel):
    links: tuple[EvidenceLinkProposal, ...] = ()


class EvidenceReadinessStatus(StrEnum):
    READY = "ready"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class HistoricalEvidenceReadiness(SourceLinkingModel):
    demonstration_id: str = Field(min_length=1)
    status: EvidenceReadinessStatus
    candidate_claim_count: int = Field(ge=0)
    selected_claim_count: int = Field(ge=0)
    verified_selected_claim_count: int = Field(ge=0)
    verified_observation_count: int = Field(ge=0)
    required_verified_claim_count: int = Field(ge=0)
    required_verified_observation_count: int = Field(ge=0)
    batch_count: int = Field(ge=0)
    completed_batch_count: int = Field(ge=0)


class CompletedSourceLinkingBatch(SourceLinkingModel):
    batch_id: str = Field(pattern=IDENTIFIER_PATTERN)
    link_ids: tuple[str, ...] = ()
    validation_errors: tuple[str, ...] = ()
    reasoning_call_count: int = Field(ge=0)


class SourceLinkingCheckpoint(SourceLinkingModel):
    schema_version: int = Field(default=1, ge=1, le=1)
    selection_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    selected_claim_ids: tuple[str, ...]
    completed_batches: tuple[CompletedSourceLinkingBatch, ...] = ()


class SourceLinkingRunReport(SourceLinkingModel):
    demonstration_count: int = Field(ge=0)
    candidate_claim_count: int = Field(ge=0)
    verified_link_count: int = Field(ge=0)
    unresolved_claim_count: int = Field(ge=0)
    rejected_proposal_count: int = Field(ge=0)
    reasoning_call_count: int = Field(ge=0)
    selected_claim_count: int = Field(ge=0)
    batch_count: int = Field(ge=0)
    completed_batch_count: int = Field(ge=0)
    skipped_batch_count: int = Field(ge=0)
    readiness: tuple[HistoricalEvidenceReadiness, ...] = ()
    result_paths: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceLinkingLimits:
    max_segment_characters: int = 2000
    segment_overlap: int = 200
    max_segments_per_source: int = 40
    max_segments_per_request: int = 20
    max_claims_per_demonstration: int = 32
    max_claims_per_request: int = 32
    max_scopes_per_request: int = 4
    max_total_context_characters: int = 30_000
    minimum_verified_claims: int = 8
    minimum_verified_observations: int = 2
    max_retries: int = 1
    timeout_seconds: float = 120.0

    def __post_init__(self) -> None:
        if self.max_segment_characters < 1:
            raise ValueError("max_segment_characters must be positive")
        if not 0 <= self.segment_overlap < self.max_segment_characters:
            raise ValueError("segment_overlap must be below max_segment_characters")
        if min(
            self.max_segments_per_source,
            self.max_segments_per_request,
            self.max_claims_per_demonstration,
            self.max_claims_per_request,
            self.max_scopes_per_request,
            self.max_total_context_characters,
            self.minimum_verified_claims,
            self.minimum_verified_observations,
        ) < 1:
            raise ValueError("source linking limits must be positive")
        if self.max_retries not in {0, 1}:
            raise ValueError("source linking permits at most one repair attempt")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")


@dataclass(frozen=True)
class _LinkingBatch:
    batch_id: str
    scope_ids: tuple[str, ...]
    claims: tuple[HistoricalCandidateClaim, ...]
    segments: tuple[HistoricalSourceSegment, ...]


def _identifier(prefix: str, material: str) -> str:
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:20]
    return f"{prefix}-{digest}"


def segment_source_text(
    source_id: str,
    text: str,
    content_hash: str,
    limits: SourceLinkingLimits = SourceLinkingLimits(),
) -> tuple[HistoricalSourceSegment, ...]:
    if not text:
        return ()
    segments: list[HistoricalSourceSegment] = []
    start = 0
    while start < len(text) and len(segments) < limits.max_segments_per_source:
        proposed_end = min(len(text), start + limits.max_segment_characters)
        end = proposed_end
        if proposed_end < len(text):
            minimum = start + max(1, limits.max_segment_characters // 2)
            boundaries = [
                text.rfind("\n\n", minimum, proposed_end),
                text.rfind("\n", minimum, proposed_end),
                text.rfind(" ", minimum, proposed_end),
            ]
            boundary = max(boundaries)
            if boundary >= minimum:
                end = boundary + 1
        content = text[start:end]
        if content:
            segments.append(
                HistoricalSourceSegment(
                    segment_id=_identifier(
                        "segment", f"{source_id}:{content_hash}:{start}:{end}"
                    ),
                    source_id=source_id,
                    content=content,
                    character_start=start,
                    character_end=end,
                )
            )
        if end >= len(text):
            break
        next_start = end - limits.segment_overlap
        start = next_start if next_start > start else end
    if segments and segments[-1].character_end < len(text):
        start = max(0, len(text) - limits.max_segment_characters)
        content = text[start:]
        final = HistoricalSourceSegment(
            segment_id=_identifier(
                "segment", f"{source_id}:{content_hash}:{start}:{len(text)}"
            ),
            source_id=source_id,
            content=content,
            character_start=start,
            character_end=len(text),
        )
        if final.segment_id != segments[-1].segment_id:
            segments[-1] = final
    return tuple(segments)


def _normalized(value: str) -> str:
    return " ".join(value.casefold().split())


def _numeric_value(value: Any) -> float | None:
    text = str(value).strip().replace(",", "")
    if not re.fullmatch(r"[-+]?\d+(?:\.\d+)?", text):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _quote_numbers(value: str) -> set[float]:
    numbers: set[float] = set()
    for raw in re.findall(r"[-+]?\d[\d,]*(?:\.\d+)?", value):
        try:
            numbers.add(float(raw.replace(",", "")))
        except ValueError:
            continue
    return numbers


def verify_link_proposals(
    packet: HistoricalSourcePacket,
    segments: tuple[HistoricalSourceSegment, ...],
    proposals: tuple[EvidenceLinkProposal, ...],
    provider: str,
) -> tuple[tuple[HistoricalEvidenceLink, ...], tuple[str, ...]]:
    claims = {item.claim_id: item for item in packet.claims}
    sources = {item.source_id: item for item in packet.sources}
    segment_by_id = {item.segment_id: item for item in segments}
    allowed_pairs = {
        (claim_id, source_id)
        for scope in packet.citation_scopes
        for claim_id in scope.claim_ids
        for source_id in scope.source_ids
    }
    links: list[HistoricalEvidenceLink] = []
    errors: list[str] = []
    for index, proposal in enumerate(proposals):
        prefix = f"proposal {index + 1}"
        claim = claims.get(proposal.claim_id)
        if claim is None:
            errors.append(f"{prefix}: unknown claim {proposal.claim_id}")
            continue
        if proposal.source_id not in sources:
            errors.append(f"{prefix}: unknown source {proposal.source_id}")
            continue
        segment = segment_by_id.get(proposal.segment_id)
        if segment is None:
            errors.append(f"{prefix}: unknown segment {proposal.segment_id}")
            continue
        if segment.source_id != proposal.source_id:
            errors.append(f"{prefix}: segment belongs to another source")
            continue
        if (proposal.claim_id, proposal.source_id) not in allowed_pairs:
            errors.append(f"{prefix}: source falls outside the claim citation scope")
            continue
        supported = proposal.relationship_status in {
            EvidenceRelationshipStatus.SUPPORTED,
            EvidenceRelationshipStatus.PARTIALLY_SUPPORTED,
        }
        local_start: int | None = None
        if supported:
            quote = proposal.supporting_quote or ""
            local_start = segment.content.find(quote)
            if not quote or local_start < 0:
                errors.append(f"{prefix}: quote is absent from the supplied segment")
                continue
            numeric = _numeric_value(claim.reported_value)
            if numeric is not None and numeric not in _quote_numbers(quote):
                errors.append(f"{prefix}: quote contradicts numeric value {claim.reported_value}")
                continue
            if proposal.value_match is False:
                errors.append(f"{prefix}: proposal marks the historical value as mismatched")
                continue
            if claim.unit and proposal.unit_match is False:
                errors.append(f"{prefix}: proposal marks the historical unit as mismatched")
                continue
        link_material = json.dumps(
            proposal.model_dump(mode="json"), sort_keys=True, ensure_ascii=False
        )
        links.append(
            HistoricalEvidenceLink(
                link_id=_identifier("link", link_material),
                claim_id=proposal.claim_id,
                source_id=proposal.source_id,
                segment_id=proposal.segment_id,
                supporting_quote=proposal.supporting_quote,
                excerpt=segment.content,
                relationship_status=proposal.relationship_status,
                verification_status=(
                    EvidenceVerificationStatus.VERIFIED
                    if supported
                    else EvidenceVerificationStatus.UNVERIFIED
                ),
                character_start=(
                    segment.character_start + local_start
                    if local_start is not None and local_start >= 0
                    else None
                ),
                character_end=(
                    segment.character_start
                    + local_start
                    + len(proposal.supporting_quote or "")
                    if local_start is not None and local_start >= 0
                    else None
                ),
                value_match=proposal.value_match,
                unit_match=proposal.unit_match,
                provider=provider,
            )
        )
    unique = {item.link_id: item for item in links}
    return tuple(unique.values()), tuple(errors)


def _rank_segments(
    claims: tuple[HistoricalCandidateClaim, ...],
    segments: tuple[HistoricalSourceSegment, ...],
    maximum: int,
) -> tuple[HistoricalSourceSegment, ...]:
    terms = [
        token
        for claim in claims
        for token in re.findall(
            r"[\w.-]+", f"{claim.field_name} {claim.reported_value}".casefold()
        )
        if len(token) > 1
    ]
    ranked = sorted(
        segments,
        key=lambda segment: (
            -sum(segment.content.casefold().count(term) for term in terms),
            segment.source_id,
            segment.character_start,
        ),
    )
    return tuple(ranked[:maximum])


def _request(
    scope_id: str,
    claims: tuple[HistoricalCandidateClaim, ...],
    segments: tuple[HistoricalSourceSegment, ...],
    limits: SourceLinkingLimits,
    errors: tuple[str, ...] = (),
) -> ReasoningRequest:
    context = {
        "claims": [item.model_dump(mode="json") for item in claims],
        "segments": [item.model_dump(mode="json") for item in segments],
    }
    return ReasoningRequest(
        request_id=_identifier("historical-link", f"{scope_id}:{len(errors)}"),
        task_instructions=(
            "Determine which supplied source passages support each historical candidate "
            "claim. Use only supplied claim, source, and segment IDs. Copy an exact quote "
            "from the segment. Abstain with ambiguous or unsupported when evidence is "
            "insufficient. Do not alter historical values."
        ),
        output_schema=EvidenceLinkProposalSet.model_json_schema(),
        context=context,
        constraints=(
            "No web search or tools are available.",
            "A matching number alone does not prove that the passage concerns the claim subject.",
            "Do not emit hidden reasoning.",
            *(("Repair these validation errors: " + "; ".join(errors),) if errors else ()),
        ),
        prior_reasoning_state={"validation_errors": list(errors)} if errors else None,
        budget=ExecutionBudget(
            max_reasoning_calls=1,
            max_tool_calls=0,
            max_retries=0,
            timeout_seconds=limits.timeout_seconds,
        ),
    )


def _source_segments(
    folder: Path,
    packet: HistoricalSourcePacket,
    limits: SourceLinkingLimits,
) -> tuple[HistoricalSourceSegment, ...]:
    segments: list[HistoricalSourceSegment] = []
    for source in packet.sources:
        if source.snapshot_path is None or source.content_hash is None:
            continue
        content = source_snapshot_path(folder, source).read_bytes()
        text = source_snapshot_text(source, content)
        if text is None:
            continue
        segments.extend(
            segment for segment in segment_source_text(source.source_id, text, source.content_hash, limits)
            if redact_text(segment.content) == segment.content
        )
    return tuple(segments)


def _selection_fingerprint(
    claims: tuple[HistoricalCandidateClaim, ...],
    scopes: tuple[HistoricalCitationScope, ...],
) -> str:
    material = {
        "claims": [item.model_dump(mode="json") for item in sorted(claims, key=lambda item: item.claim_id)],
        "scopes": [item.model_dump(mode="json") for item in sorted(scopes, key=lambda item: item.scope_id)],
    }
    return hashlib.sha256(
        json.dumps(material, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _load_checkpoint(path: Path) -> SourceLinkingCheckpoint | None:
    if not path.is_file():
        return None
    try:
        return SourceLinkingCheckpoint.model_validate_json(
            path.read_text(encoding="utf-8")
        )
    except (OSError, UnicodeError, ValueError):
        return None


def _packet_fingerprint(packet: HistoricalSourcePacket) -> str:
    sources = [(source.source_id, source.content_hash) for source in packet.sources]
    return hashlib.sha256(json.dumps([
        sources, _selection_fingerprint(packet.claims, packet.citation_scopes),
        [link.model_dump(mode="json") for link in packet.evidence_links],
    ], sort_keys=True).encode()).hexdigest()


def load_evidence_readiness(
    folder: Path, packet: HistoricalSourcePacket | None = None,
) -> HistoricalEvidenceReadiness | None:
    """Load the last operational readiness result for one demonstration."""
    path = folder / "evidence" / "source-linking.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        readiness = HistoricalEvidenceReadiness.model_validate(payload["readiness"])
        packet = packet or load_source_packet(folder)
        if packet is None or readiness.candidate_claim_count != len(packet.claims):
            return None
        fingerprint = payload.get("packet_fingerprint")
        if fingerprint is not None and fingerprint != _packet_fingerprint(packet):
            return None
        verified_claim_count = len({
            link.claim_id for link in packet.evidence_links
            if link.verification_status is EvidenceVerificationStatus.VERIFIED
        })
        return readiness if readiness.verified_selected_claim_count <= verified_claim_count else None
    except (KeyError, OSError, UnicodeError, ValueError, TypeError):
        return None


def _selected_claims(
    packet: HistoricalSourcePacket,
    segments: tuple[HistoricalSourceSegment, ...],
    checkpoint: SourceLinkingCheckpoint | None,
    limits: SourceLinkingLimits,
) -> tuple[tuple[HistoricalCandidateClaim, ...], str]:
    available_source_ids = {item.source_id for item in segments}
    eligible_claim_ids = {
        claim_id
        for scope in packet.citation_scopes
        if available_source_ids.intersection(scope.source_ids)
        for claim_id in scope.claim_ids
    }
    eligible = tuple(
        item for item in packet.claims
        if item.claim_id in eligible_claim_ids
        and not is_sensitive_key(item.field_name)
        and redact_text(str(item.reported_value)) == str(item.reported_value)
    )
    fingerprint = _selection_fingerprint(eligible, packet.citation_scopes)
    claim_by_id = {item.claim_id: item for item in eligible}
    if (
        checkpoint is not None
        and checkpoint.selection_fingerprint == fingerprint
        and all(item in claim_by_id for item in checkpoint.selected_claim_ids)
    ):
        return (
            tuple(claim_by_id[item] for item in checkpoint.selected_claim_ids),
            fingerprint,
        )
    verified_claim_ids = frozenset(
        item.claim_id
        for item in packet.evidence_links
        if item.verification_status is EvidenceVerificationStatus.VERIFIED
    )
    return (
        select_representative_claims(
            eligible,
            verified_claim_ids=verified_claim_ids,
            maximum=limits.max_claims_per_demonstration,
        ),
        fingerprint,
    )


def _batch_identifier(
    scopes: tuple[HistoricalCitationScope, ...],
    claims: tuple[HistoricalCandidateClaim, ...],
    packet: HistoricalSourcePacket,
) -> str:
    source_by_id = {item.source_id: item for item in packet.sources}
    source_ids = sorted({source_id for scope in scopes for source_id in scope.source_ids})
    material = {
        "version": 1,
        "scope_ids": [item.scope_id for item in scopes],
        "claim_ids": [item.claim_id for item in claims],
        "sources": [
            [source_id, source_by_id[source_id].content_hash]
            for source_id in source_ids
            if source_id in source_by_id
        ],
    }
    return _identifier("link-batch", json.dumps(material, sort_keys=True))


def _plan_batches(
    packet: HistoricalSourcePacket,
    selected: tuple[HistoricalCandidateClaim, ...],
    segments: tuple[HistoricalSourceSegment, ...],
    limits: SourceLinkingLimits,
) -> tuple[_LinkingBatch, ...]:
    selected_by_id = {item.claim_id: item for item in selected}
    segments_by_source: dict[str, list[HistoricalSourceSegment]] = {}
    for segment in segments:
        segments_by_source.setdefault(segment.source_id, []).append(segment)
    scope_entries: list[tuple[HistoricalCitationScope, tuple[HistoricalCandidateClaim, ...]]] = []
    assigned: set[str] = set()
    for scope in sorted(packet.citation_scopes, key=lambda item: item.scope_id):
        claims = tuple(
            selected_by_id[claim_id]
            for claim_id in scope.claim_ids
            if claim_id in selected_by_id and claim_id not in assigned
        )
        if not claims or not any(source_id in segments_by_source for source_id in scope.source_ids):
            continue
        scope_entries.append((scope, claims))
        assigned.update(item.claim_id for item in claims)

    grouped: list[list[tuple[HistoricalCitationScope, tuple[HistoricalCandidateClaim, ...]]]] = []
    current: list[tuple[HistoricalCitationScope, tuple[HistoricalCandidateClaim, ...]]] = []
    current_claim_count = 0
    for entry in scope_entries:
        claim_count = len(entry[1])
        if current and (
            len(current) >= limits.max_scopes_per_request
            or current_claim_count + claim_count > limits.max_claims_per_request
        ):
            grouped.append(current)
            current = []
            current_claim_count = 0
        current.append(entry)
        current_claim_count += claim_count
    if current:
        grouped.append(current)

    batches: list[_LinkingBatch] = []
    for group in grouped:
        scopes = tuple(item[0] for item in group)
        claims = tuple(claim for _scope, scope_claims in group for claim in scope_claims)
        available = tuple(
            segment
            for scope in scopes
            for source_id in scope.source_ids
            for segment in segments_by_source.get(source_id, ())
        )
        unique_segments = tuple({item.segment_id: item for item in available}.values())
        ranked = _rank_segments(claims, unique_segments, limits.max_segments_per_request)
        while (
            ranked
            and sum(len(item.content) for item in ranked)
            > limits.max_total_context_characters
        ):
            ranked = ranked[:-1]
        if ranked:
            batches.append(
                _LinkingBatch(
                    batch_id=_batch_identifier(scopes, claims, packet),
                    scope_ids=tuple(item.scope_id for item in scopes),
                    claims=claims,
                    segments=ranked,
                )
            )
    return tuple(batches)


def _readiness(
    demonstration_id: str,
    packet: HistoricalSourcePacket,
    selected: tuple[HistoricalCandidateClaim, ...],
    batch_count: int,
    completed_batch_count: int,
    limits: SourceLinkingLimits,
) -> HistoricalEvidenceReadiness:
    selected_ids = {item.claim_id for item in selected}
    verified_ids = {
        item.claim_id
        for item in packet.evidence_links
        if item.claim_id in selected_ids
        and item.verification_status is EvidenceVerificationStatus.VERIFIED
    }
    observation_by_claim = {item.claim_id: item.observation_id for item in selected}
    verified_observations = {observation_by_claim[item] for item in verified_ids}
    selected_observations = {item.observation_id for item in selected}
    required_claims = min(limits.minimum_verified_claims, len(selected))
    required_observations = min(
        limits.minimum_verified_observations, len(selected_observations)
    )
    if (
        batch_count == completed_batch_count
        and len(verified_ids) >= required_claims
        and len(verified_observations) >= required_observations
        and required_claims > 0
    ):
        status = EvidenceReadinessStatus.READY
    elif verified_ids:
        status = EvidenceReadinessStatus.PARTIAL
    else:
        status = EvidenceReadinessStatus.UNAVAILABLE
    return HistoricalEvidenceReadiness(
        demonstration_id=demonstration_id,
        status=status,
        candidate_claim_count=len(packet.claims),
        selected_claim_count=len(selected),
        verified_selected_claim_count=len(verified_ids),
        verified_observation_count=len(verified_observations),
        required_verified_claim_count=required_claims,
        required_verified_observation_count=required_observations,
        batch_count=batch_count,
        completed_batch_count=completed_batch_count,
    )


def _link_scope(
    packet: HistoricalSourcePacket,
    scope_id: str,
    claims: tuple[HistoricalCandidateClaim, ...],
    segments: tuple[HistoricalSourceSegment, ...],
    backend: ReasoningBackend,
    limits: SourceLinkingLimits,
) -> tuple[tuple[HistoricalEvidenceLink, ...], tuple[str, ...], int]:
    errors: tuple[str, ...] = ()
    calls = 0
    for _attempt in range(limits.max_retries + 1):
        result = backend.reason(_request(scope_id, claims, segments, limits, errors))
        calls += 1
        if result.status is not ReasoningStatus.SUCCEEDED or result.structured_output is None:
            errors = tuple(result.errors) or ("reasoning backend failed",)
            continue
        try:
            proposals = EvidenceLinkProposalSet.model_validate(
                result.structured_output
            ).links
        except ValueError as exc:
            errors = (str(exc),)
            continue
        links, validation_errors = verify_link_proposals(
            packet, segments, proposals, result.backend_name
        )
        if not validation_errors:
            return links, (), calls
        errors = validation_errors
    return (), errors, calls


def link_prepared_sources(
    root: Path,
    workspace: Path,
    backend: ReasoningBackend,
    *,
    partition: DatasetPartition = DatasetPartition.ADAPTATION,
    limits: SourceLinkingLimits = SourceLinkingLimits(),
) -> SourceLinkingRunReport:
    if partition is not DatasetPartition.ADAPTATION:
        raise ValueError("historical source linking is restricted to the adaptation partition")
    root = root.resolve(strict=True)
    result_paths: list[str] = []
    demonstration_count = 0
    candidate_count = 0
    rejected_count = 0
    reasoning_calls = 0
    selected_claim_count = 0
    batch_count = 0
    completed_batch_count = 0
    skipped_batch_count = 0
    readiness_results: list[HistoricalEvidenceReadiness] = []
    all_verified_claims: set[str] = set()
    all_claim_ids: set[str] = set()
    verified_link_count = 0
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        packet = load_source_packet(folder)
        if packet is None:
            continue
        demonstration_count += 1
        candidate_count += len(packet.claims)
        all_claim_ids.update(claim.claim_id for claim in packet.claims)
        segments = _source_segments(folder, packet, limits)
        checkpoint_path = folder / "evidence" / "source-linking-checkpoint.json"
        prior_checkpoint = _load_checkpoint(checkpoint_path)
        selected, selection_fingerprint = _selected_claims(
            packet, segments, prior_checkpoint, limits
        )
        batches = _plan_batches(packet, selected, segments, limits)
        selected_ids = tuple(item.claim_id for item in selected)
        if (
            prior_checkpoint is None
            or prior_checkpoint.selection_fingerprint != selection_fingerprint
            or prior_checkpoint.selected_claim_ids != selected_ids
        ):
            completed_by_id: dict[str, CompletedSourceLinkingBatch] = {}
        else:
            current_batch_ids = {item.batch_id for item in batches}
            completed_by_id = {
                item.batch_id: item
                for item in prior_checkpoint.completed_batches
                if item.batch_id in current_batch_ids
            }
        updated = packet
        demo_reasoning_calls = 0
        for batch in batches:
            if batch.batch_id in completed_by_id:
                skipped_batch_count += 1
                continue
            verified, errors, calls = _link_scope(
                updated,
                batch.batch_id,
                batch.claims,
                batch.segments,
                backend,
                limits,
            )
            reasoning_calls += calls
            demo_reasoning_calls += calls
            merged = {
                item.link_id: item for item in (*updated.evidence_links, *verified)
            }
            updated = updated.model_copy(
                update={"evidence_links": tuple(merged.values())}
            )
            write_source_packet(folder, updated)
            completed_by_id[batch.batch_id] = CompletedSourceLinkingBatch(
                batch_id=batch.batch_id,
                link_ids=tuple(item.link_id for item in verified),
                validation_errors=errors,
                reasoning_call_count=calls,
            )
            checkpoint = SourceLinkingCheckpoint(
                selection_fingerprint=selection_fingerprint,
                selected_claim_ids=selected_ids,
                completed_batches=tuple(
                    completed_by_id[item.batch_id]
                    for item in batches
                    if item.batch_id in completed_by_id
                ),
            )
            _write_json(checkpoint_path, checkpoint.model_dump(mode="json"))

        current_completed = tuple(
            completed_by_id[item.batch_id]
            for item in batches
            if item.batch_id in completed_by_id
        )
        rejected_count += sum(
            len(item.validation_errors) for item in current_completed
        )
        if not checkpoint_path.is_file() or not batches:
            checkpoint = SourceLinkingCheckpoint(
                selection_fingerprint=selection_fingerprint,
                selected_claim_ids=selected_ids,
                completed_batches=current_completed,
            )
            _write_json(checkpoint_path, checkpoint.model_dump(mode="json"))
        demo_readiness = _readiness(
            folder.name,
            updated,
            selected,
            len(batches),
            len(current_completed),
            limits,
        )
        readiness_results.append(demo_readiness)
        selected_claim_count += len(selected)
        batch_count += len(batches)
        completed_batch_count += len(current_completed)
        verified_link_count += sum(
            item.verification_status is EvidenceVerificationStatus.VERIFIED
            for item in updated.evidence_links
        )
        all_verified_claims.update(
            item.claim_id
            for item in updated.evidence_links
            if item.verification_status is EvidenceVerificationStatus.VERIFIED
        )
        _write_json(
            folder / "evidence" / "source-segments.json",
            {"schema_version": 1, "segments": [item.model_dump(mode="json") for item in segments]},
        )
        result_path = folder / "evidence" / "source-linking.json"
        validation_errors = {
            item.batch_id: list(item.validation_errors)
            for item in current_completed
            if item.validation_errors
        }
        _write_json(
            result_path,
            {
                "schema_version": 1,
                "packet_fingerprint": _packet_fingerprint(updated),
                "selected_claim_ids": list(selected_ids),
                "batch_ids": [item.batch_id for item in batches],
                "verified_link_ids": [
                    item.link_id
                    for item in updated.evidence_links
                    if item.verification_status is EvidenceVerificationStatus.VERIFIED
                ],
                "validation_errors": validation_errors,
                "reasoning_calls": sum(
                    item.reasoning_call_count for item in current_completed
                ),
                "run_reasoning_calls": demo_reasoning_calls,
                "readiness": demo_readiness.model_dump(mode="json"),
            },
        )
        result_paths.append(str(result_path))
        audit_path = (
            workspace.resolve()
            / "historical-source-linking"
            / folder.name
            / "result.json"
        )
        _write_json(
            audit_path,
            {
                "packet_schema_version": updated.schema_version,
                "candidate_claim_count": len(updated.claims),
                "selected_claim_count": len(selected),
                "evidence_link_count": len(updated.evidence_links),
                "batch_count": len(batches),
                "completed_batch_count": len(current_completed),
                "validation_errors": validation_errors,
                "readiness": demo_readiness.model_dump(mode="json"),
            },
        )
    return SourceLinkingRunReport(
        demonstration_count=demonstration_count,
        candidate_claim_count=candidate_count,
        verified_link_count=verified_link_count,
        unresolved_claim_count=len(all_claim_ids - all_verified_claims),
        rejected_proposal_count=rejected_count,
        reasoning_call_count=reasoning_calls,
        selected_claim_count=selected_claim_count,
        batch_count=batch_count,
        completed_batch_count=completed_batch_count,
        skipped_batch_count=skipped_batch_count,
        readiness=tuple(readiness_results),
        result_paths=tuple(result_paths),
    )


__all__ = [
    "EvidenceLinkProposal",
    "EvidenceReadinessStatus",
    "HistoricalEvidenceReadiness",
    "HistoricalSourceSegment",
    "SourceLinkingLimits",
    "SourceLinkingRunReport",
    "link_prepared_sources",
    "load_evidence_readiness",
    "segment_source_text",
    "verify_link_proposals",
]

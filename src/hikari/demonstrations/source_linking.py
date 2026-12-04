"""Backend-neutral semantic linking of historical claims to archived evidence."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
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
from hikari.demonstrations.models import DatasetPartition
from hikari.demonstrations.source_preparation import write_source_packet
from hikari.demonstrations.sources import (
    EvidenceRelationshipStatus,
    EvidenceVerificationStatus,
    HistoricalCandidateClaim,
    HistoricalEvidenceLink,
    HistoricalSourcePacket,
    load_source_packet,
    source_snapshot_path,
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


class SourceLinkingRunReport(SourceLinkingModel):
    demonstration_count: int = Field(ge=0)
    candidate_claim_count: int = Field(ge=0)
    verified_link_count: int = Field(ge=0)
    unresolved_claim_count: int = Field(ge=0)
    rejected_proposal_count: int = Field(ge=0)
    reasoning_call_count: int = Field(ge=0)
    result_paths: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceLinkingLimits:
    max_segment_characters: int = 2000
    segment_overlap: int = 200
    max_segments_per_source: int = 40
    max_segments_per_request: int = 20
    max_claims_per_request: int = 20
    max_total_context_characters: int = 30_000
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
            self.max_claims_per_request,
            self.max_total_context_characters,
        ) < 1:
            raise ValueError("source linking limits must be positive")
        if self.max_retries not in {0, 1}:
            raise ValueError("source linking permits at most one repair attempt")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")


def _identifier(prefix: str, material: str) -> str:
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:20]
    return f"{prefix}-{digest}"


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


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
        text = content.decode("utf-8", errors="replace")
        segments.extend(
            segment_source_text(source.source_id, text, source.content_hash, limits)
        )
    return tuple(segments)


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
        segments_by_source: dict[str, list[HistoricalSourceSegment]] = {}
        for segment in segments:
            segments_by_source.setdefault(segment.source_id, []).append(segment)
        claims_by_id = {claim.claim_id: claim for claim in packet.claims}
        links: list[HistoricalEvidenceLink] = []
        scope_errors: dict[str, list[str]] = {}
        for scope in packet.citation_scopes:
            claims = tuple(
                claims_by_id[claim_id]
                for claim_id in scope.claim_ids[: limits.max_claims_per_request]
            )
            available = tuple(
                segment
                for source_id in scope.source_ids
                for segment in segments_by_source.get(source_id, ())
            )
            ranked = _rank_segments(
                claims, available, limits.max_segments_per_request
            )
            while (
                ranked
                and sum(len(item.content) for item in ranked)
                > limits.max_total_context_characters
            ):
                ranked = ranked[:-1]
            if not ranked:
                continue
            verified, errors, calls = _link_scope(
                packet, scope.scope_id, claims, ranked, backend, limits
            )
            reasoning_calls += calls
            links.extend(verified)
            if errors:
                scope_errors[scope.scope_id] = list(errors)
                rejected_count += len(errors)
        merged = {item.link_id: item for item in (*packet.evidence_links, *links)}
        updated = packet.model_copy(update={"evidence_links": tuple(merged.values())})
        write_source_packet(folder, updated)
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
        _write_json(
            result_path,
            {
                "schema_version": 1,
                "verified_link_ids": [
                    item.link_id
                    for item in updated.evidence_links
                    if item.verification_status is EvidenceVerificationStatus.VERIFIED
                ],
                "validation_errors": scope_errors,
                "reasoning_calls": reasoning_calls,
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
                "evidence_link_count": len(updated.evidence_links),
                "validation_errors": scope_errors,
            },
        )
    return SourceLinkingRunReport(
        demonstration_count=demonstration_count,
        candidate_claim_count=candidate_count,
        verified_link_count=verified_link_count,
        unresolved_claim_count=len(all_claim_ids - all_verified_claims),
        rejected_proposal_count=rejected_count,
        reasoning_call_count=reasoning_calls,
        result_paths=tuple(result_paths),
    )


__all__ = [
    "EvidenceLinkProposal",
    "HistoricalSourceSegment",
    "SourceLinkingLimits",
    "SourceLinkingRunReport",
    "link_prepared_sources",
    "segment_source_text",
    "verify_link_proposals",
]

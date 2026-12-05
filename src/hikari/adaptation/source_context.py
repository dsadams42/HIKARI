"""Deterministic, bounded historical evidence context for adaptation."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from typing import Any

from hikari.core.redaction import is_sensitive_key, redact_text
from hikari.demonstrations.models import DatasetPartition, ProjectDemonstration
from hikari.demonstrations.source_linking import HistoricalEvidenceReadiness
from hikari.demonstrations.source_selection import select_representative_claims
from hikari.demonstrations.sources import (
    EvidenceRelationshipStatus,
    EvidenceVerificationStatus,
    HistoricalCandidateClaim,
    HistoricalEvidenceLink,
    HistoricalSource,
)


@dataclass(frozen=True)
class SourceContextLimits:
    max_claims: int = 16
    max_sources: int = 12
    max_excerpt_characters: int = 1200
    max_quote_characters: int = 800
    max_value_characters: int = 500
    max_total_characters: int = 20_000

    def __post_init__(self) -> None:
        if min(
            self.max_claims,
            self.max_sources,
            self.max_excerpt_characters,
            self.max_quote_characters,
            self.max_value_characters,
            self.max_total_characters,
        ) < 1:
            raise ValueError("source context limits must be positive")


def _bounded(value: Any, limit: int) -> Any:
    if value is None or isinstance(value, (int, float, bool)):
        return value
    if isinstance(value, str):
        return value[:limit]
    serialized = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return serialized[:limit]


def _select_sources(
    sources: tuple[HistoricalSource, ...],
    claims: tuple[HistoricalCandidateClaim, ...],
    maximum: int,
) -> tuple[HistoricalSource, ...]:
    del claims
    return tuple(sorted(sources, key=lambda item: item.source_id)[:maximum])


def _source_payload(source: HistoricalSource) -> dict[str, Any]:
    return {
        "source_id": source.source_id,
        "uri": source.cited_uri[:1000],
        "canonical_uri": source.canonical_uri[:1000] if source.canonical_uri else None,
        "media_type": source.media_type,
        "provider": source.provider,
        "fidelity": source.fidelity.value,
        "status": source.status.value,
        "retrieved_at": source.retrieved_at.isoformat() if source.retrieved_at else None,
        "language": source.language,
    }


def _claim_payload(
    claim: HistoricalCandidateClaim,
    links: tuple[HistoricalEvidenceLink, ...],
    sources: dict[str, HistoricalSource],
    limits: SourceContextLimits,
    field_name: str,
) -> dict[str, Any]:
    verified_evidence = []
    review_outcomes = []
    for link in sorted(links, key=lambda item: item.link_id):
        if link.verification_status is EvidenceVerificationStatus.VERIFIED:
            source = sources[link.source_id]
            verified_evidence.append(
                {
                    "link_id": link.link_id,
                    "source_id": link.source_id,
                    "source_uri": source.cited_uri[:1000],
                    "source_fidelity": source.fidelity.value,
                    "relationship_status": link.relationship_status.value,
                    "verification_status": link.verification_status.value,
                    "supporting_quote": _bounded(
                        redact_text(link.supporting_quote or ""), limits.max_quote_characters
                    ),
                    "excerpt": _bounded(
                        redact_text(link.excerpt) if link.excerpt else None, limits.max_excerpt_characters
                    ),
                    "provider": link.provider,
                }
            )
        else:
            review_outcomes.append(
                {
                    "link_id": link.link_id,
                    "source_id": link.source_id,
                    "relationship_status": link.relationship_status.value,
                    "verification_status": link.verification_status.value,
                }
            )
    return {
        "claim_id": claim.claim_id,
        "observation_id": claim.observation_id,
        "field_name": field_name,
        "reported_value": _bounded(claim.reported_value, limits.max_value_characters),
        "unit": claim.unit,
        "row_index": claim.row_index,
        "verified_evidence": verified_evidence,
        "review_outcomes": review_outcomes,
    }


def _operational_readiness(
    demonstration: ProjectDemonstration,
) -> dict[str, Any] | None:
    value = demonstration.metadata.get("historical_evidence_readiness")
    if value is None:
        return None
    try:
        return HistoricalEvidenceReadiness.model_validate(value).model_dump(mode="json")
    except ValueError:
        return None


def build_source_context(
    demonstration: ProjectDemonstration,
    *,
    limits: SourceContextLimits = SourceContextLimits(),
    field_names: dict[str, str] | None = None,
    verified_only: bool = False,
) -> dict[str, Any]:
    if demonstration.partition is not DatasetPartition.ADAPTATION:
        raise ValueError("historical source context is restricted to the adaptation partition")
    packet = demonstration.source_packet
    if packet is None:
        if verified_only:
            return {"sources": [], "claims": [], "truncated": False}
        return {
            "source_count": 0,
            "candidate_claim_count": 0,
            "evidence_link_count": 0,
            "verified_link_count": 0,
            "ambiguous_link_count": 0,
            "unsupported_link_count": 0,
            "unresolved_claim_count": 0,
            "status_counts": {},
            "fidelity_counts": {},
            "evidence_relationship_counts": {},
            "verification_status_counts": {},
            "operational_readiness": _operational_readiness(demonstration),
            "sources": [],
            "claims": [],
            "truncated": False,
        }

    verified_claim_ids = {
        item.claim_id
        for item in packet.evidence_links
        if item.verification_status is EvidenceVerificationStatus.VERIFIED
    }
    eligible_claims = tuple(
        item for item in packet.claims
        if (field_names is None or item.field_name in field_names)
        and (not verified_only or item.claim_id in verified_claim_ids)
        and not is_sensitive_key(item.field_name)
        and redact_text(str(item.reported_value)) == str(item.reported_value)
    )
    selected_claims = select_representative_claims(
        eligible_claims,
        verified_claim_ids=frozenset(verified_claim_ids),
        maximum=limits.max_claims,
    )
    claim_ids = {claim.claim_id for claim in selected_claims}
    exposed_links = tuple(link for link in packet.evidence_links if (
        not verified_only or (link.claim_id in claim_ids and link.verification_status is EvidenceVerificationStatus.VERIFIED)
    ))
    exposed_source_ids = {link.source_id for link in exposed_links}
    exposed_sources = tuple(
        source for source in packet.sources if not verified_only or source.source_id in exposed_source_ids
    )
    selected_sources = _select_sources(exposed_sources, selected_claims, limits.max_sources)
    source_by_id = {item.source_id: item for item in exposed_sources}
    links_by_claim: dict[str, list[HistoricalEvidenceLink]] = {}
    for link in exposed_links:
        links_by_claim.setdefault(link.claim_id, []).append(link)
    payload: dict[str, Any] = {
        "source_count": len(packet.sources),
        "candidate_claim_count": len(packet.claims),
        "evidence_link_count": len(packet.evidence_links),
        "verified_link_count": sum(
            item.verification_status is EvidenceVerificationStatus.VERIFIED
            for item in packet.evidence_links
        ),
        "ambiguous_link_count": sum(
            item.relationship_status is EvidenceRelationshipStatus.AMBIGUOUS
            for item in packet.evidence_links
        ),
        "unsupported_link_count": sum(
            item.relationship_status is EvidenceRelationshipStatus.UNSUPPORTED
            for item in packet.evidence_links
        ),
        "unresolved_claim_count": len(
            {item.claim_id for item in packet.claims} - verified_claim_ids
        ),
        "status_counts": dict(sorted(Counter(item.status.value for item in packet.sources).items())),
        "fidelity_counts": dict(sorted(Counter(item.fidelity.value for item in packet.sources).items())),
        "evidence_relationship_counts": dict(
            sorted(Counter(item.relationship_status.value for item in packet.evidence_links).items())
        ),
        "verification_status_counts": dict(
            sorted(Counter(item.verification_status.value for item in packet.evidence_links).items())
        ),
        "operational_readiness": _operational_readiness(demonstration),
        "sources": [_source_payload(item) for item in selected_sources],
        "claims": [
            _claim_payload(
                item,
                tuple(links_by_claim.get(item.claim_id, ())),
                source_by_id,
                limits,
                field_names[item.field_name] if field_names is not None else item.field_name,
            )
            for item in selected_claims
        ],
        "truncated": (
            len(selected_claims) < len(packet.claims)
            or len(selected_sources) < len(packet.sources)
        ),
    }
    if verified_only:
        verified_claims = []
        for claim in payload["claims"]:
            claim.pop("review_outcomes")
            # The exact linked passage carries the evidence. Surrounding context can
            # contain review text outside the declared evidence supervision.
            for evidence in claim["verified_evidence"]:
                evidence.pop("excerpt")
            verified_claims.append(claim)
        payload = {
            "sources": payload["sources"],
            "claims": verified_claims,
            "truncated": len(eligible_claims) > len(selected_claims) or len(exposed_sources) > len(selected_sources),
        }
    while len(json.dumps(payload, sort_keys=True, ensure_ascii=False)) > limits.max_total_characters:
        payload["truncated"] = True
        if payload["claims"]:
            payload["claims"].pop()
        elif payload["sources"]:
            payload["sources"].pop()
        else:
            break
    return payload


__all__ = ["SourceContextLimits", "build_source_context"]

"""Deterministic, bounded historical evidence context for adaptation."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from typing import Any

from hikari.demonstrations.models import DatasetPartition, ProjectDemonstration
from hikari.demonstrations.sources import HistoricalClaimLink, HistoricalSource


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


def _select_claims(
    claims: tuple[HistoricalClaimLink, ...], maximum: int
) -> tuple[HistoricalClaimLink, ...]:
    ordered = sorted(claims, key=lambda item: (item.field_name, item.observation_id, item.claim_id))
    selected: list[HistoricalClaimLink] = []
    selected_ids: set[str] = set()

    seen_fields: set[str] = set()
    for claim in ordered:
        if claim.field_name in seen_fields:
            continue
        selected.append(claim)
        selected_ids.add(claim.claim_id)
        seen_fields.add(claim.field_name)
        if len(selected) == maximum:
            return tuple(selected)

    seen_observations = {item.observation_id for item in selected}
    for claim in ordered:
        if claim.claim_id in selected_ids or claim.observation_id in seen_observations:
            continue
        selected.append(claim)
        selected_ids.add(claim.claim_id)
        seen_observations.add(claim.observation_id)
        if len(selected) == maximum:
            return tuple(selected)

    for claim in ordered:
        if claim.claim_id in selected_ids:
            continue
        selected.append(claim)
        if len(selected) == maximum:
            break
    return tuple(selected)


def _select_sources(
    sources: tuple[HistoricalSource, ...],
    claims: tuple[HistoricalClaimLink, ...],
    maximum: int,
) -> tuple[HistoricalSource, ...]:
    by_id = {source.source_id: source for source in sources}
    selected_ids = list(dict.fromkeys(claim.source_id for claim in claims))
    selected_ids.extend(
        source.source_id
        for source in sorted(sources, key=lambda item: item.source_id)
        if source.source_id not in selected_ids
    )
    return tuple(by_id[source_id] for source_id in selected_ids[:maximum])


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
    claim: HistoricalClaimLink, limits: SourceContextLimits
) -> dict[str, Any]:
    return {
        "claim_id": claim.claim_id,
        "observation_id": claim.observation_id,
        "field_name": claim.field_name,
        "reported_value": _bounded(claim.reported_value, limits.max_value_characters),
        "unit": claim.unit,
        "supporting_quote": _bounded(claim.supporting_quote, limits.max_quote_characters),
        "excerpt": _bounded(claim.excerpt, limits.max_excerpt_characters),
        "source_id": claim.source_id,
        "quote_located": claim.quote_located,
        "review_status": claim.review_status.value,
    }


def build_source_context(
    demonstration: ProjectDemonstration,
    *,
    limits: SourceContextLimits = SourceContextLimits(),
) -> dict[str, Any]:
    if demonstration.partition is not DatasetPartition.ADAPTATION:
        raise ValueError("historical source context is restricted to the adaptation partition")
    packet = demonstration.source_packet
    if packet is None:
        return {
            "source_count": 0,
            "claim_count": 0,
            "status_counts": {},
            "fidelity_counts": {},
            "sources": [],
            "claims": [],
            "truncated": False,
        }

    selected_claims = _select_claims(packet.claims, limits.max_claims)
    selected_sources = _select_sources(packet.sources, selected_claims, limits.max_sources)
    payload: dict[str, Any] = {
        "source_count": len(packet.sources),
        "claim_count": len(packet.claims),
        "status_counts": dict(sorted(Counter(item.status.value for item in packet.sources).items())),
        "fidelity_counts": dict(sorted(Counter(item.fidelity.value for item in packet.sources).items())),
        "sources": [_source_payload(item) for item in selected_sources],
        "claims": [_claim_payload(item, limits) for item in selected_claims],
        "truncated": (
            len(selected_claims) < len(packet.claims)
            or len(selected_sources) < len(packet.sources)
            or any(
                (item.excerpt is not None and len(item.excerpt) > limits.max_excerpt_characters)
                or (
                    item.supporting_quote is not None
                    and len(item.supporting_quote) > limits.max_quote_characters
                )
                for item in selected_claims
            )
        ),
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

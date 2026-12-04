"""Deterministic representative claim selection for linking and adaptation."""

from __future__ import annotations

from collections import Counter

from hikari.demonstrations.sources import HistoricalCandidateClaim

DEFAULT_REPRESENTATIVE_CLAIM_LIMIT = 32


def select_representative_claims(
    claims: tuple[HistoricalCandidateClaim, ...],
    *,
    verified_claim_ids: frozenset[str] = frozenset(),
    maximum: int = DEFAULT_REPRESENTATIVE_CLAIM_LIMIT,
) -> tuple[HistoricalCandidateClaim, ...]:
    """Select verified-first claims while balancing fields and observations."""
    if maximum < 1:
        raise ValueError("representative claim maximum must be positive")
    remaining = {item.claim_id: item for item in claims}
    field_counts: Counter[str] = Counter()
    observation_counts: Counter[str] = Counter()
    selected: list[HistoricalCandidateClaim] = []
    while remaining and len(selected) < maximum:
        claim = min(
            remaining.values(),
            key=lambda item: (
                item.claim_id not in verified_claim_ids,
                field_counts[item.field_name] + observation_counts[item.observation_id],
                field_counts[item.field_name],
                observation_counts[item.observation_id],
                item.row_index,
                item.field_name,
                item.claim_id,
            ),
        )
        selected.append(claim)
        field_counts[claim.field_name] += 1
        observation_counts[claim.observation_id] += 1
        del remaining[claim.claim_id]
    return tuple(selected)


__all__ = ["DEFAULT_REPRESENTATIVE_CLAIM_LIMIT", "select_representative_claims"]

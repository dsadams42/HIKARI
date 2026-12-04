from __future__ import annotations

from hikari.demonstrations.source_selection import select_representative_claims
from hikari.demonstrations.sources import HistoricalCandidateClaim


def _claim(
    claim_id: str,
    observation_id: str,
    field_name: str,
    row_index: int,
) -> HistoricalCandidateClaim:
    return HistoricalCandidateClaim(
        claim_id=claim_id,
        observation_id=observation_id,
        row_index=row_index,
        field_name=field_name,
        reported_value=claim_id,
    )


def test_representative_selection_balances_fields_and_observations() -> None:
    claims = tuple(
        _claim(
            f"claim-{row_index}-{field_index}",
            f"observation-{row_index}",
            f"field-{field_index}",
            row_index,
        )
        for row_index in range(3)
        for field_index in range(3)
    )

    selected = select_representative_claims(claims, maximum=4)

    assert len(selected) == 4
    assert len({item.observation_id for item in selected}) == 3
    assert len({item.field_name for item in selected}) == 3


def test_representative_selection_prioritizes_verified_claims() -> None:
    claims = (
        _claim("claim-a", "observation-one", "field-a", 0),
        _claim("claim-b", "observation-two", "field-b", 1),
        _claim("claim-z", "observation-three", "field-a", 2),
    )

    selected = select_representative_claims(
        claims,
        verified_claim_ids=frozenset({"claim-z"}),
        maximum=1,
    )

    assert [item.claim_id for item in selected] == ["claim-z"]


def test_representative_selection_is_deterministic_across_input_order() -> None:
    claims = (
        _claim("claim-c", "observation-two", "field-a", 1),
        _claim("claim-a", "observation-one", "field-a", 0),
        _claim("claim-b", "observation-one", "field-b", 0),
    )

    first = select_representative_claims(claims, maximum=2)
    second = select_representative_claims(tuple(reversed(claims)), maximum=2)

    assert first == second


def test_representative_selection_rejects_nonpositive_limit() -> None:
    claim = _claim("claim-a", "observation-one", "field-a", 0)

    try:
        select_representative_claims((claim,), maximum=0)
    except ValueError as exc:
        assert "positive" in str(exc)
    else:
        raise AssertionError("expected a positive-limit validation error")

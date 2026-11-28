from __future__ import annotations

import pytest

from hikari.geocoding.assessment import LocationScope, assess_location
from hikari.geocoding.models import GeocodeCandidate, GeocodeDisposition, GeocodeResponse


def _candidate(
    candidate_id: str,
    *,
    address: dict[str, str],
    place_type: str = "museum",
    importance: float = 0.5,
) -> GeocodeCandidate:
    return GeocodeCandidate(
        candidate_id=candidate_id,
        latitude=40.0,
        longitude=-75.0,
        display_name="Harbor Museum, Port Haven, US",
        place_type=place_type,
        address=address,
        importance=importance,
    )


def _response(*candidates: GeocodeCandidate) -> GeocodeResponse:
    return GeocodeResponse(
        request_id="lookup",
        provider_id="example",
        candidates=candidates,
        disposition=GeocodeDisposition.MATCHED,
        attribution="Example dataset",
        license="Example license",
        requires_human_review=False,
        provider_metadata={"source_release": "fixtures-v1"},
    )


def test_explicit_scope_support_is_reviewable_with_candidate_provenance() -> None:
    candidate = _candidate(
        "match",
        address={
            "country_code": "us",
            "city": "Haven Port",
            "postcode": "A1B-2C3",
            "museum": "Harbor Museum",
        },
    )
    scope = LocationScope(
        country_code="US",
        locality="Port Haven",
        locality_aliases=("Haven Port",),
        postal_code="a1b 2c3",
        entity_name="Harbor Museum",
        minimum_precision="entity",
    )
    result = assess_location(_response(candidate), scope)

    assert result.disposition == "supported"
    assert result.scope == scope
    assert result.requires_human_review is True
    assert result.attribution == "Example dataset"
    assert result.license == "Example license"
    assert result.provider_metadata == {"source_release": "fixtures-v1"}
    assert result.candidates[0].candidate == candidate
    assert result.candidates[0].precision == "entity"
    assert set(result.candidates[0].reasons) == {
        "country_code_match",
        "locality_match",
        "postal_code_match",
        "entity_name_match",
        "precision_sufficient",
    }
    assert "coordinates" not in result.model_dump()


@pytest.mark.parametrize(
    ("address", "reason"),
    [
        ({"country_code": "CA", "city": "Port Haven", "postcode": "00123"}, "country_code_conflict"),
        ({"country_code": "US", "city": "Haven", "postcode": "00123"}, "locality_conflict"),
        ({"country_code": "US", "city": "Port Haven", "postcode": "00124"}, "postal_code_conflict"),
        (
            {"country_code": "US", "city": "Port Haven", "postcode": "00123", "museum": "Island Museum"},
            "entity_name_conflict",
        ),
    ],
)
def test_any_explicit_scope_conflict_blocks_candidate(address: dict[str, str], reason: str) -> None:
    result = assess_location(
        _response(_candidate("conflict", address=address)),
        LocationScope(country_code="US", locality="Port Haven", postal_code="00123", entity_name="Harbor Museum"),
    )

    assert result.disposition == "out_of_scope"
    assert result.candidates[0].disposition == "out_of_scope"
    assert reason in result.candidates[0].reasons


def test_display_name_and_county_cannot_supply_missing_country_or_locality() -> None:
    candidate = _candidate("unknown", address={"country": "United States", "county": "Port Haven"})
    result = assess_location(_response(candidate), LocationScope(country_code="US", locality="Port Haven"))

    assert result.disposition == "requires_review"
    assert {"country_code_missing", "locality_missing"} <= set(result.candidates[0].reasons)


def test_locality_precision_requires_an_explicit_lower_threshold() -> None:
    candidate = _candidate("town", address={"country_code": "us", "town": "Port Haven"}, place_type="town")
    response = _response(candidate)

    default = assess_location(response, LocationScope(country_code="US", locality="Port Haven"))
    locality = assess_location(
        response, LocationScope(country_code="US", locality="Port Haven", minimum_precision="locality")
    )

    assert default.disposition == "requires_review"
    assert "precision_too_coarse" in default.candidates[0].reasons
    assert locality.disposition == "supported"


def test_unknown_result_type_does_not_imply_address_precision() -> None:
    candidate = _candidate("unknown-precision", address={"country_code": "us", "house_number": "32"}, place_type="other")
    result = assess_location(_response(candidate), LocationScope(country_code="US"))

    assert result.disposition == "requires_review"
    assert "precision_unknown" in result.candidates[0].reasons


def test_multiple_plausible_candidates_remain_ambiguous_regardless_of_rank() -> None:
    low_rank = _candidate("low", address={"country_code": "us", "city": "Port Haven"}, importance=0.1)
    high_rank = _candidate("high", address={"country_code": "us", "city": "Port Haven"}, importance=0.9)
    result = assess_location(_response(low_rank, high_rank), LocationScope(country_code="US", locality="Port Haven"))

    assert result.disposition == "ambiguous"
    assert tuple(item.candidate.candidate_id for item in result.candidates) == ("low", "high")


def test_empty_expectations_cannot_support_a_provider_match() -> None:
    candidate = _candidate("provider-ranked", address={"country_code": "us"})
    result = assess_location(_response(candidate), LocationScope())

    assert result.disposition == "requires_review"
    assert "scope_unspecified" in result.candidates[0].reasons


@pytest.mark.parametrize("status", [GeocodeDisposition.NO_MATCH, GeocodeDisposition.FAILED])
def test_response_without_candidates_retains_provider_outcome(status: GeocodeDisposition) -> None:
    response = _response().model_copy(update={"disposition": status})
    result = assess_location(response, LocationScope(country_code="US"))

    assert result.disposition.value == status.value
    assert result.candidates == ()


def test_conflicting_structured_locality_fields_require_review() -> None:
    candidate = _candidate("mixed", address={"country_code": "us", "city": "Port Haven", "town": "Island Port"})
    result = assess_location(_response(candidate), LocationScope(country_code="US", locality="Port Haven"))

    assert result.disposition == "requires_review"
    assert "locality_inconsistent" in result.candidates[0].reasons


def test_case_variant_country_fields_cannot_hide_a_conflicting_code() -> None:
    candidate = _candidate("mixed", address={"COUNTRY_CODE": "ca", "country_code": "us"})
    result = assess_location(_response(candidate), LocationScope(country_code="US"))

    assert result.disposition == "requires_review"
    assert "country_code_inconsistent" in result.candidates[0].reasons


def test_explicit_scope_can_rule_out_a_provider_reported_alternative() -> None:
    candidate = _candidate("local", address={"country_code": "us"})
    unrelated = _candidate("unrelated", address={"country_code": "ca"})
    response = _response(candidate, unrelated).model_copy(update={"disposition": GeocodeDisposition.AMBIGUOUS})
    result = assess_location(response, LocationScope(country_code="US"))

    assert result.disposition == "supported"
    assert result.provider_disposition == "ambiguous"
    assert [item.disposition for item in result.candidates] == ["supported", "out_of_scope"]

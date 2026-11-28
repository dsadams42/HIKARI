"""Assess the visible support for geocoding candidates against explicit scope."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable
from enum import Enum
from typing import Any, Literal

from pydantic import Field, field_validator

from hikari.geocoding.models import (
    GeocodeCandidate,
    GeocodeDisposition,
    GeocodeResponse,
    GeocodingModel,
)


class LocationPrecision(str, Enum):
    UNKNOWN = "unknown"
    COUNTRY = "country"
    REGION = "region"
    LOCALITY = "locality"
    POSTAL_AREA = "postal_area"
    STREET = "street"
    ADDRESS = "address"
    ENTITY = "entity"


_PRECISION_RANK = {
    LocationPrecision.COUNTRY: 1,
    LocationPrecision.REGION: 2,
    LocationPrecision.LOCALITY: 3,
    LocationPrecision.POSTAL_AREA: 3,
    LocationPrecision.STREET: 4,
    LocationPrecision.ADDRESS: 5,
    LocationPrecision.ENTITY: 6,
}
_TYPES_BY_PRECISION = {
    LocationPrecision.COUNTRY: {"country"},
    LocationPrecision.REGION: {"region", "state", "province", "county", "state_district"},
    LocationPrecision.LOCALITY: {
        "locality", "city", "town", "village", "hamlet", "municipality", "suburb", "borough", "neighbourhood",
    },
    LocationPrecision.POSTAL_AREA: {"postal_area", "postal_code", "postcode"},
    LocationPrecision.STREET: {
        "street", "road", "residential", "secondary", "primary", "tertiary", "trunk", "motorway", "unclassified",
    },
    LocationPrecision.ADDRESS: {"address", "house", "house_number", "building", "rooftop"},
    LocationPrecision.ENTITY: {
        "entity", "poi", "point_of_interest", "museum", "hospital", "university", "school", "library", "hotel",
        "restaurant", "cafe", "pharmacy", "supermarket", "station", "railway_station", "bus_station", "airport",
    },
}
_TYPE_PRECISION = {
    place_type: precision for precision, place_types in _TYPES_BY_PRECISION.items() for place_type in place_types
}
_ENTITY_ADDRESS_KEYS = {"amenity", "historic", "leisure", "office", "shop", "tourism"}
_LOCALITY_ADDRESS_KEYS = ("locality", "city", "town", "village", "hamlet")


class LocationScope(GeocodingModel):
    """Expected location attributes supplied by the caller."""

    country_code: str | None = None
    locality: str | None = None
    locality_aliases: tuple[str, ...] = ()
    postal_code: str | None = None
    entity_name: str | None = None
    minimum_precision: LocationPrecision = LocationPrecision.ADDRESS

    @field_validator("country_code")
    @classmethod
    def validate_country_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = _country_code(value)
        if not normalized:
            raise ValueError("country_code must contain two ASCII letters")
        return normalized.upper()

    @field_validator("locality", "postal_code", "entity_name")
    @classmethod
    def validate_scope_value(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not any(character.isalnum() for character in value):
            raise ValueError("location scope values must contain a letter or digit")
        return value.strip()

    @field_validator("locality_aliases")
    @classmethod
    def validate_aliases(cls, aliases: tuple[str, ...]) -> tuple[str, ...]:
        if any(not any(character.isalnum() for character in alias) for alias in aliases):
            raise ValueError("locality aliases must contain a letter or digit")
        return tuple(alias.strip() for alias in aliases)

    @field_validator("minimum_precision")
    @classmethod
    def validate_minimum_precision(cls, precision: LocationPrecision) -> LocationPrecision:
        if precision is LocationPrecision.UNKNOWN:
            raise ValueError("minimum_precision must be a known precision")
        return precision


class LocationAssessmentDisposition(str, Enum):
    SUPPORTED = "supported"
    AMBIGUOUS = "ambiguous"
    REQUIRES_REVIEW = "requires_review"
    OUT_OF_SCOPE = "out_of_scope"
    NO_MATCH = "no_match"
    FAILED = "failed"


class LocationCandidateAssessment(GeocodingModel):
    candidate: GeocodeCandidate
    disposition: Literal["supported", "requires_review", "out_of_scope"]
    precision: LocationPrecision
    reasons: tuple[str, ...]


class LocationAssessment(GeocodingModel):
    request_id: str
    provider_id: str
    provider_disposition: GeocodeDisposition
    scope: LocationScope
    disposition: LocationAssessmentDisposition
    candidates: tuple[LocationCandidateAssessment, ...]
    reasons: tuple[str, ...]
    requires_human_review: Literal[True] = True
    attribution: str
    license: str
    warnings: tuple[str, ...] = ()
    cached: bool = False
    provider_metadata: dict[str, Any] = Field(default_factory=dict)


def assess_location(response: GeocodeResponse, scope: LocationScope) -> LocationAssessment:
    """Return a review artifact while retaining the original provider candidates and order."""
    candidates = tuple(_assess_candidate(candidate, scope) for candidate in response.candidates)
    disposition, reason = _assessment_outcome(response.disposition, candidates)
    return LocationAssessment(
        request_id=response.request_id,
        provider_id=response.provider_id,
        provider_disposition=response.disposition,
        scope=scope,
        disposition=disposition,
        candidates=candidates,
        reasons=(reason,),
        attribution=response.attribution,
        license=response.license,
        warnings=response.warnings,
        cached=response.cached,
        provider_metadata=response.provider_metadata,
    )


def _assessment_outcome(
    provider_disposition: GeocodeDisposition, candidates: tuple[LocationCandidateAssessment, ...]
) -> tuple[LocationAssessmentDisposition, str]:
    disposition = LocationAssessmentDisposition
    if provider_disposition is GeocodeDisposition.FAILED:
        return disposition.FAILED, "provider_failed"
    if provider_disposition is GeocodeDisposition.NO_MATCH and not candidates:
        return disposition.NO_MATCH, "provider_returned_no_match"
    if not candidates or provider_disposition is GeocodeDisposition.NO_MATCH:
        return disposition.REQUIRES_REVIEW, "provider_result_inconsistent"
    plausible = tuple(item for item in candidates if item.disposition != "out_of_scope")
    if not plausible:
        return disposition.OUT_OF_SCOPE, "all_candidates_conflict_with_scope"
    if len(plausible) > 1 or (provider_disposition is GeocodeDisposition.AMBIGUOUS and len(candidates) == 1):
        return disposition.AMBIGUOUS, "unresolved_candidate_ambiguity"
    if plausible[0].disposition == "supported":
        return disposition.SUPPORTED, "one_candidate_has_scope_support"
    return disposition.REQUIRES_REVIEW, "candidate_support_incomplete"


def _assess_candidate(candidate: GeocodeCandidate, scope: LocationScope) -> LocationCandidateAssessment:
    address: dict[str, list[str]] = {}
    for key, value in candidate.address.items():
        address.setdefault(key.casefold(), []).append(value)
    place_type = _text(candidate.place_type)
    category = _text(candidate.category)
    precision = _TYPE_PRECISION.get(place_type, LocationPrecision.UNKNOWN)
    entity_keys = ["entity_name", "name"]
    if precision is LocationPrecision.ENTITY:
        entity_keys.append(place_type)
        if category in _ENTITY_ADDRESS_KEYS:
            entity_keys.append(category)
    comparisons = {
        "country_code": (
            {_country_code(scope.country_code)},
            _address_values(address, ("country_code", "countrycode"), _country_code),
        ),
        "locality": (
            {_text(scope.locality), *(_text(alias) for alias in scope.locality_aliases)},
            _address_values(address, _LOCALITY_ADDRESS_KEYS, _text),
        ),
        "postal_code": (
            {_postal_code(scope.postal_code)},
            _address_values(address, ("postcode", "postal_code", "postalcode"), _postal_code),
        ),
        "entity_name": (
            {_text(scope.entity_name)},
            _address_values(address, entity_keys, _text),
        ),
    }
    checks = {
        field: _compare(expected - {""}, observed)
        for field, (expected, observed) in comparisons.items()
        if expected - {""}
    }
    reasons = [f"{field}_{status}" for field, status in checks.items()]
    if not checks:
        reasons.append("scope_unspecified")

    if precision is LocationPrecision.UNKNOWN:
        precision_reason = "precision_unknown"
    elif _PRECISION_RANK[precision] < _PRECISION_RANK[scope.minimum_precision]:
        precision_reason = "precision_too_coarse"
    else:
        precision_reason = "precision_sufficient"
    reasons.append(precision_reason)

    disposition: Literal["supported", "requires_review", "out_of_scope"] = "requires_review"
    if "conflict" in checks.values():
        disposition = "out_of_scope"
    elif (
        checks
        and all(status == "match" for status in checks.values())
        and precision_reason == "precision_sufficient"
    ):
        disposition = "supported"
    return LocationCandidateAssessment(
        candidate=candidate,
        disposition=disposition,
        precision=precision,
        reasons=tuple(reasons),
    )


def _compare(expected: set[str], observed: set[str]) -> str:
    if not observed:
        return "missing"
    if observed.isdisjoint(expected):
        return "conflict"
    if observed <= expected:
        return "match"
    return "inconsistent"


def _address_values(
    address: dict[str, list[str]], keys: Iterable[str], normalize: Callable[[str | None], str]
) -> set[str]:
    return {normalize(value) for key in keys for value in address.get(key, ())} - {""}


def _text(value: str | None) -> str:
    return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())


def _country_code(value: str | None) -> str:
    value = (value or "").strip()
    return value.lower() if re.fullmatch(r"[A-Za-z]{2}", value) else ""


def _postal_code(value: str | None) -> str:
    return _text(value).replace(" ", "").replace("-", "")


__all__ = [
    "LocationAssessment",
    "LocationAssessmentDisposition",
    "LocationCandidateAssessment",
    "LocationPrecision",
    "LocationScope",
    "assess_location",
]

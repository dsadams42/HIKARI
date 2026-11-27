"""Provider-neutral, review-oriented geocoding contracts."""

from __future__ import annotations

from enum import Enum
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, model_validator


class GeocodingModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GeocodingPolicy(GeocodingModel):
    policy_id: str = Field(min_length=1)
    endpoint: str = "https://nominatim.openstreetmap.org"
    user_agent: str = "HIKARI/0.1 research contact=hikari-project@example.invalid"
    max_results: int = Field(default=5, ge=1, le=10)
    timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    minimum_interval_seconds: float = Field(default=1.0, ge=1.0)
    allow_autocomplete: bool = False
    allow_systematic_bulk: bool = False
    require_human_review: bool = True

    @model_validator(mode="after")
    def public_service_is_safe(self) -> GeocodingPolicy:
        parsed = urlparse(self.endpoint)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("geocoding endpoint must use HTTPS")
        if len(self.user_agent) < 12 or not any(
            token in self.user_agent.lower() for token in ("contact=", "mailto:", "@")
        ):
            raise ValueError("geocoding User-Agent must identify the application and contact")
        if self.allow_autocomplete or self.allow_systematic_bulk:
            raise ValueError("public Nominatim does not permit autocomplete or systematic bulk use")
        return self


class ForwardGeocodeRequest(GeocodingModel):
    request_id: str = Field(min_length=1)
    query: str = Field(min_length=2, max_length=500)
    structured_address: dict[str, str] = Field(default_factory=dict)
    country_codes: tuple[str, ...] = ()
    language: str | None = None
    limit: int = Field(default=5, ge=1, le=10)


class ReverseGeocodeRequest(GeocodingModel):
    request_id: str = Field(min_length=1)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    language: str | None = None


class GeocodeDisposition(str, Enum):
    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    NO_MATCH = "no_match"
    FAILED = "failed"


class GeocodeCandidate(GeocodingModel):
    candidate_id: str = Field(min_length=1)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    display_name: str = Field(min_length=1)
    bounding_box: tuple[float, float, float, float] | None = None
    category: str | None = None
    place_type: str | None = None
    osm_type: str | None = None
    osm_id: int | None = None
    importance: float | None = None
    address: dict[str, str] = Field(default_factory=dict)
    raw_identifiers: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def bounds_are_wgs84(self) -> GeocodeCandidate:
        if self.bounding_box is not None:
            south, north, west, east = self.bounding_box
            if not (-90 <= south <= north <= 90 and -180 <= west <= east <= 180):
                raise ValueError("candidate bounding box must be ordered WGS84 coordinates")
        return self


class GeocodeResponse(GeocodingModel):
    request_id: str
    provider_id: str
    candidates: tuple[GeocodeCandidate, ...]
    disposition: GeocodeDisposition
    cached: bool = False
    attribution: str
    license: str
    requires_human_review: bool = True
    warnings: tuple[str, ...] = ()
    provider_metadata: dict[str, Any] = Field(default_factory=dict)


__all__ = [
    "ForwardGeocodeRequest",
    "GeocodeCandidate",
    "GeocodeDisposition",
    "GeocodeResponse",
    "GeocodingPolicy",
    "ReverseGeocodeRequest",
]

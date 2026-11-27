from __future__ import annotations

from typing import Protocol

from hikari.geocoding.models import (
    ForwardGeocodeRequest,
    GeocodeResponse,
    ReverseGeocodeRequest,
)


class GeocodingProvider(Protocol):
    def forward(self, request: ForwardGeocodeRequest) -> GeocodeResponse: ...
    def reverse(self, request: ReverseGeocodeRequest) -> GeocodeResponse: ...


class GeocodingError(RuntimeError):
    pass


class GeocodingDenied(GeocodingError):
    pass


class GeocodingProviderError(GeocodingError):
    pass


__all__ = ["GeocodingDenied", "GeocodingError", "GeocodingProvider", "GeocodingProviderError"]

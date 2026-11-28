"""Compose explicitly configured providers in caller-supplied order."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from hikari.geocoding.base import GeocodingDenied, GeocodingError, GeocodingProvider, GeocodingProviderError
from hikari.geocoding.models import (
    ForwardGeocodeRequest,
    GeocodeDisposition,
    GeocodeResponse,
    GeocodingModel,
    ReverseGeocodeRequest,
)


class GeocodingProviderAttempt(GeocodingModel):
    provider_id: str
    disposition: GeocodeDisposition | Literal["denied"]
    response_provider_id: str | None = None
    attribution: str | None = None
    license: str | None = None
    provider_attempts: tuple[GeocodingProviderAttempt, ...] = ()


class FallbackGeocodingDenied(GeocodingDenied):
    def __init__(self, provider_attempts: tuple[GeocodingProviderAttempt, ...]) -> None:
        super().__init__("geocoding provider denied the request")
        self.provider_attempts = provider_attempts


class FallbackGeocodingProvider:
    """Use fallback for an empty no-match or operational failure, with review required."""

    def __init__(self, providers: Mapping[str, GeocodingProvider]) -> None:
        self._providers = tuple(providers.items())
        if not self._providers or any(not provider_id.strip() for provider_id, _ in self._providers):
            raise ValueError("fallback requires one or more named geocoding providers")

    def forward(self, request: ForwardGeocodeRequest) -> GeocodeResponse:
        return self._lookup(request)

    def reverse(self, request: ReverseGeocodeRequest) -> GeocodeResponse:
        return self._lookup(request)

    def _lookup(self, request: ForwardGeocodeRequest | ReverseGeocodeRequest) -> GeocodeResponse:
        attempts: list[GeocodingProviderAttempt] = []
        last_failure: GeocodeResponse | None = None
        response: GeocodeResponse | None = None
        for provider_id, provider in self._providers:
            try:
                response = (
                    provider.forward(request)
                    if isinstance(request, ForwardGeocodeRequest)
                    else provider.reverse(request)
                )
            except GeocodingDenied as exc:
                attempts.append(
                    GeocodingProviderAttempt(
                        provider_id=provider_id,
                        disposition="denied",
                        attribution=_provider_text(provider, "attribution"),
                        license=_provider_text(provider, "license"),
                        provider_attempts=(
                            exc.provider_attempts if isinstance(exc, FallbackGeocodingDenied) else ()
                        ),
                    )
                )
                raise FallbackGeocodingDenied(tuple(attempts)) from None
            except GeocodingProviderError:
                response = GeocodeResponse(
                    request_id=request.request_id,
                    provider_id=provider_id,
                    candidates=(),
                    disposition=GeocodeDisposition.FAILED,
                    warnings=("Geocoding provider failed before returning a response.",),
                    attribution=_provider_text(provider, "attribution") or "",
                    license=_provider_text(provider, "license") or "",
                )

            if response.request_id != request.request_id:
                raise GeocodingError("geocoding provider response has a mismatched request ID")
            attempts.append(
                GeocodingProviderAttempt(
                    provider_id=provider_id,
                    response_provider_id=response.provider_id,
                    disposition=response.disposition,
                    attribution=response.attribution,
                    license=response.license,
                    provider_attempts=(
                        tuple(
                            GeocodingProviderAttempt.model_validate(item)
                            for item in response.provider_metadata.get("provider_attempts", ())
                        )
                        if isinstance(provider, FallbackGeocodingProvider)
                        else ()
                    ),
                )
            )
            if response.candidates or response.disposition not in (
                GeocodeDisposition.NO_MATCH, GeocodeDisposition.FAILED
            ):
                return _with_attempts(response, attempts)
            if response.disposition is GeocodeDisposition.FAILED:
                last_failure = response

        assert response is not None
        # An unsuccessful lookup can only establish no match if every provider searched successfully.
        return _with_attempts(last_failure or response, attempts)


def _provider_text(provider: GeocodingProvider, name: str) -> str | None:
    value = getattr(provider, name, None)
    return value if isinstance(value, str) else None


def _with_attempts(response: GeocodeResponse, attempts: list[GeocodingProviderAttempt]) -> GeocodeResponse:
    return response.model_copy(
        update={
            "requires_human_review": True,
            "provider_metadata": {
                **response.provider_metadata,
                "provider_attempts": [item.model_dump(mode="json", exclude_none=True) for item in attempts],
            },
        }
    )


__all__ = ["FallbackGeocodingDenied", "FallbackGeocodingProvider", "GeocodingProviderAttempt"]

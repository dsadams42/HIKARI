from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from hikari.geocoding.base import GeocodingDenied, GeocodingError, GeocodingProviderError
from hikari.geocoding.fallback import FallbackGeocodingDenied, FallbackGeocodingProvider
from hikari.geocoding.models import (
    ForwardGeocodeRequest,
    GeocodeCandidate,
    GeocodeDisposition,
    GeocodeResponse,
    ReverseGeocodeRequest,
)
from hikari.geocoding.nominatim import NominatimConfig, NominatimProvider, TransportResponse


class FixtureProvider:
    def __init__(
        self,
        provider_id: str,
        disposition: GeocodeDisposition,
        *,
        candidates: tuple[GeocodeCandidate, ...] = (),
        error: Exception | None = None,
    ) -> None:
        self.provider_id = provider_id
        self.disposition = disposition
        self.candidates = candidates
        self.error = error
        self.calls: list[ForwardGeocodeRequest | ReverseGeocodeRequest] = []

    def forward(self, request: ForwardGeocodeRequest) -> GeocodeResponse:
        return self._respond(request)

    def reverse(self, request: ReverseGeocodeRequest) -> GeocodeResponse:
        return self._respond(request)

    def _respond(self, request: ForwardGeocodeRequest | ReverseGeocodeRequest) -> GeocodeResponse:
        self.calls.append(request)
        if self.error:
            raise self.error
        return GeocodeResponse(
            request_id=request.request_id,
            provider_id=self.provider_id,
            candidates=self.candidates,
            disposition=self.disposition,
            attribution=f"Attribution for {self.provider_id}",
            license=f"License for {self.provider_id}",
            provider_metadata={"source_url": f"https://{self.provider_id}.example"},
            requires_human_review=False,
        )


def _candidate(candidate_id: str, latitude: float) -> GeocodeCandidate:
    return GeocodeCandidate(
        candidate_id=candidate_id,
        latitude=latitude,
        longitude=-75.0,
        display_name=f"Example place {candidate_id}",
    )


def test_forward_tries_only_empty_or_failed_providers_in_order() -> None:
    empty = FixtureProvider("empty", GeocodeDisposition.NO_MATCH)
    error = FixtureProvider("error", GeocodeDisposition.FAILED, error=GeocodingProviderError("private diagnostic"))
    degraded = FixtureProvider("degraded", GeocodeDisposition.FAILED)
    candidates = (_candidate("a", 40.0), _candidate("b", 41.0))
    plausible = FixtureProvider("plausible", GeocodeDisposition.AMBIGUOUS, candidates=candidates)
    unused = FixtureProvider("unused", GeocodeDisposition.MATCHED, candidates=(_candidate("c", 42.0),))
    providers = {provider.provider_id: provider for provider in (empty, error, degraded, plausible, unused)}
    request = ForwardGeocodeRequest(request_id="lookup", query="Example place")

    result = FallbackGeocodingProvider(providers).forward(request)

    assert all(provider.calls == [request] for provider in (empty, error, degraded, plausible))
    assert unused.calls == []
    assert result.candidates == candidates
    assert result.requires_human_review is True
    assert result.disposition == GeocodeDisposition.AMBIGUOUS
    assert result.provider_id == "plausible"
    assert result.attribution == "Attribution for plausible"
    assert result.license == "License for plausible"
    assert result.provider_metadata["source_url"] == "https://plausible.example"
    assert [(item["provider_id"], item["disposition"]) for item in result.provider_metadata["provider_attempts"]] == [
        ("empty", "no_match"), ("error", "failed"), ("degraded", "failed"), ("plausible", "ambiguous"),
    ]
    assert result.provider_metadata["provider_attempts"][0]["attribution"] == "Attribution for empty"
    assert "private diagnostic" not in result.model_dump_json()


def test_exhausted_reverse_chain_reports_failure_if_a_provider_could_not_search() -> None:
    failed = FixtureProvider("failed", GeocodeDisposition.FAILED)
    empty = FixtureProvider("empty", GeocodeDisposition.NO_MATCH)
    request = ReverseGeocodeRequest(request_id="reverse", latitude=40.0, longitude=-75.0)

    result = FallbackGeocodingProvider({"failed": failed, "empty": empty}).reverse(request)

    assert failed.calls == empty.calls == [request]
    assert result.disposition == GeocodeDisposition.FAILED
    assert result.attribution == "Attribution for failed"
    assert [item["provider_id"] for item in result.provider_metadata["provider_attempts"]] == ["failed", "empty"]


def test_denial_stops_before_disclosing_request_to_later_provider() -> None:
    empty = FixtureProvider("empty", GeocodeDisposition.NO_MATCH)
    denied = FixtureProvider("denied", GeocodeDisposition.FAILED, error=GeocodingDenied("not authorized"))
    unused = FixtureProvider("unused", GeocodeDisposition.MATCHED)
    request = ForwardGeocodeRequest(request_id="lookup", query="Example place")

    with pytest.raises(FallbackGeocodingDenied) as exc_info:
        FallbackGeocodingProvider({"empty": empty, "denied": denied, "unused": unused}).forward(request)

    assert empty.calls == denied.calls == [request]
    assert unused.calls == []
    assert [item.provider_id for item in exc_info.value.provider_attempts] == ["empty", "denied"]
    assert exc_info.value.provider_attempts[0].attribution == "Attribution for empty"


def test_unexpected_provider_error_does_not_trigger_fallback() -> None:
    unexpected = FixtureProvider("unexpected", GeocodeDisposition.FAILED, error=ValueError("unexpected"))
    unused = FixtureProvider("unused", GeocodeDisposition.MATCHED)

    with pytest.raises(ValueError, match="unexpected"):
        FallbackGeocodingProvider({"unexpected": unexpected, "unused": unused}).forward(
            ForwardGeocodeRequest(request_id="lookup", query="Example place")
        )

    assert unused.calls == []


def test_nested_fallback_does_not_continue_with_mismatched_response_identity() -> None:
    class WrongRequestProvider(FixtureProvider):
        def forward(self, request: ForwardGeocodeRequest) -> GeocodeResponse:
            return super().forward(request).model_copy(update={"request_id": "another-request"})

    wrong_request = WrongRequestProvider("wrong", GeocodeDisposition.NO_MATCH)
    nested = FallbackGeocodingProvider({"wrong": wrong_request})
    unused = FixtureProvider("unused", GeocodeDisposition.MATCHED, candidates=(_candidate("c", 42.0),))

    with pytest.raises(GeocodingError, match="mismatched request ID"):
        FallbackGeocodingProvider({"nested": nested, "unused": unused}).forward(
            ForwardGeocodeRequest(request_id="lookup", query="Example place")
        )

    assert unused.calls == []


@pytest.mark.parametrize(
    "response_for",
    [
        lambda url: TransportResponse(status=403, final_url=url, body=b"[]"),
        lambda _url: TransportResponse(status=200, final_url="https://unapproved.example/result", body=b"[]"),
    ],
    ids=["remote-denial", "unapproved-host"],
)
def test_nominatim_policy_denial_does_not_trigger_fallback(
    tmp_path: Path, response_for: Callable[[str], TransportResponse]
) -> None:
    provider = NominatimProvider(
        NominatimConfig(
            external_transfer_authorized=True,
            user_agent="HIKARI/0.1 research contact=hikari@example.test",
        ),
        cache_root=tmp_path,
        transport=lambda url, *_: response_for(url),
    )
    unused = FixtureProvider("unused", GeocodeDisposition.MATCHED)

    with pytest.raises(GeocodingDenied):
        FallbackGeocodingProvider({"nominatim": provider, "unused": unused}).forward(
            ForwardGeocodeRequest(request_id="lookup", query="Example place")
        )

    assert unused.calls == []

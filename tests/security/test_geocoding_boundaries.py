from __future__ import annotations

from pathlib import Path

import pytest

from hikari.geocoding.base import GeocodingDenied, GeocodingProviderError
from hikari.geocoding.models import ForwardGeocodeRequest
from hikari.geocoding.nominatim import NominatimConfig, NominatimProvider, TransportResponse


def test_live_lookup_requires_authorization_and_rejects_secret_like_query(tmp_path: Path) -> None:
    provider = NominatimProvider(
        NominatimConfig(
            external_transfer_authorized=False,
            user_agent="HIKARI/0.1 research contact=hikari@example.test",
        ),
        cache_root=tmp_path,
        transport=lambda *_: (_ for _ in ()).throw(AssertionError("transport called")),
    )
    with pytest.raises(GeocodingDenied, match="authorized"):
        provider.forward(ForwardGeocodeRequest(request_id="f", query="Example place"))

    authorized = NominatimProvider(
        NominatimConfig(
            external_transfer_authorized=True,
            user_agent="HIKARI/0.1 research contact=hikari@example.test",
        ),
        cache_root=tmp_path / "authorized",
        transport=lambda *_: (_ for _ in ()).throw(AssertionError("transport called")),
    )
    with pytest.raises(GeocodingDenied, match="sensitive"):
        authorized.forward(
            ForwardGeocodeRequest(request_id="secret", query="api_key=sk-secret location")
        )
    with pytest.raises(GeocodingDenied, match="sensitive"):
        authorized.forward(
            ForwardGeocodeRequest(
                request_id="structured-secret",
                query="Example place",
                structured_address={"street": "password=classified"},
            )
        )


def test_redirect_to_unapproved_host_is_rejected(tmp_path: Path) -> None:
    provider = NominatimProvider(
        NominatimConfig(
            external_transfer_authorized=True,
            user_agent="HIKARI/0.1 research contact=hikari@example.test",
        ),
        cache_root=tmp_path,
        transport=lambda url, *_: TransportResponse(
            status=200, final_url="https://evil.example/result", body=b"[]"
        ),
    )
    with pytest.raises(GeocodingProviderError, match="host"):
        provider.forward(ForwardGeocodeRequest(request_id="f", query="Example place"))

from __future__ import annotations

import os
from pathlib import Path

import pytest

from hikari.geocoding.models import ForwardGeocodeRequest, ReverseGeocodeRequest
from hikari.geocoding.nominatim import NominatimConfig, NominatimProvider


pytestmark = pytest.mark.skipif(
    os.environ.get("HIKARI_RUN_LIVE_NOMINATIM") != "1"
    or not os.environ.get("HIKARI_NOMINATIM_USER_AGENT"),
    reason="live Nominatim is opt-in and requires an identifying User-Agent",
)


def test_bounded_public_nominatim_forward_reverse_and_cache(tmp_path: Path) -> None:
    provider = NominatimProvider(
        NominatimConfig(
            external_transfer_authorized=True,
            user_agent=os.environ["HIKARI_NOMINATIM_USER_AGENT"],
            max_results=2,
        ),
        cache_root=tmp_path,
    )
    request = ForwardGeocodeRequest(
        request_id="live-forward-1",
        query="United States Geological Survey Reston Virginia",
        country_codes=("us",),
        limit=2,
    )
    first = provider.forward(request)
    replay = provider.forward(request.model_copy(update={"request_id": "live-forward-2"}))
    assert first.candidates
    assert replay.cached is True
    assert "OpenStreetMap" in first.attribution

    candidate = first.candidates[0]
    reverse = provider.reverse(
        ReverseGeocodeRequest(
            request_id="live-reverse-1",
            latitude=candidate.latitude,
            longitude=candidate.longitude,
        )
    )
    assert reverse.requires_human_review is True

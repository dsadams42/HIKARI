from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.geocoding.models import (
    ForwardGeocodeRequest,
    GeocodingPolicy,
    ReverseGeocodeRequest,
)


def test_policy_requires_https_identifying_agent_and_bounded_nonbulk_use() -> None:
    policy = GeocodingPolicy(
        policy_id="public-nominatim",
        user_agent="HIKARI/0.1 research contact=hikari@example.test",
    )
    assert policy.max_results == 5
    assert policy.allow_autocomplete is False
    assert policy.allow_systematic_bulk is False

    with pytest.raises(ValidationError):
        GeocodingPolicy(policy_id="bad", endpoint="http://example.test")
    with pytest.raises(ValidationError):
        GeocodingPolicy(policy_id="bad", user_agent="HIKARI")


def test_requests_are_bounded_and_coordinates_are_wgs84() -> None:
    request = ForwardGeocodeRequest(
        request_id="forward-1", query="Synthetic Research Station"
    )
    assert request.limit == 5
    with pytest.raises(ValidationError):
        ForwardGeocodeRequest(request_id="bad", query="x", limit=51)
    with pytest.raises(ValidationError):
        ReverseGeocodeRequest(request_id="bad", latitude=91, longitude=0)

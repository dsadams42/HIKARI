from __future__ import annotations

import json
from pathlib import Path

from hikari.geocoding.models import ForwardGeocodeRequest, ReverseGeocodeRequest
from hikari.geocoding.nominatim import (
    NominatimConfig,
    NominatimProvider,
    TransportResponse,
)


def _config() -> NominatimConfig:
    return NominatimConfig(
        external_transfer_authorized=True,
        user_agent="HIKARI/0.1 research contact=hikari@example.test",
    )


def test_forward_maps_parameters_parses_candidates_and_reuses_cache(tmp_path: Path) -> None:
    calls: list[tuple[str, dict[str, str], dict[str, str]]] = []

    def transport(url: str, parameters: dict[str, str], headers: dict[str, str], _: float) -> TransportResponse:
        calls.append((url, parameters, headers))
        return TransportResponse(
            status=200,
            final_url=url,
            body=json.dumps(
                [
                    {
                        "place_id": 12,
                        "lat": "40.0",
                        "lon": "-75.0",
                        "display_name": "Synthetic Research Station",
                        "boundingbox": ["39.9", "40.1", "-75.1", "-74.9"],
                        "category": "amenity",
                        "type": "research",
                        "osm_type": "node",
                        "osm_id": 123,
                        "importance": 0.7,
                        "address": {"country": "Example"},
                    }
                ]
            ).encode(),
        )

    provider = NominatimProvider(_config(), cache_root=tmp_path, transport=transport)
    request = ForwardGeocodeRequest(request_id="f-1", query="Synthetic Research Station")
    first = provider.forward(request)
    second = provider.forward(request)

    assert len(calls) == 1
    assert calls[0][1]["format"] == "jsonv2"
    assert calls[0][2]["User-Agent"].startswith("HIKARI/")
    assert first.candidates[0].address["country"] == "Example"
    assert first.cached is False and second.cached is True
    assert second.attribution == "© OpenStreetMap contributors"


def test_reverse_maps_wgs84_coordinates_and_preserves_ambiguity(tmp_path: Path) -> None:
    def transport(url: str, parameters: dict[str, str], headers: dict[str, str], _: float) -> TransportResponse:
        assert parameters["lat"] == "40.5"
        assert parameters["lon"] == "-75.25"
        return TransportResponse(
            status=200,
            final_url=url,
            body=json.dumps(
                {
                    "place_id": 9,
                    "lat": "40.5",
                    "lon": "-75.25",
                    "display_name": "Boundary Place",
                    "address": {"county": "A", "state": "B"},
                }
            ).encode(),
        )

    response = NominatimProvider(_config(), cache_root=tmp_path, transport=transport).reverse(
        ReverseGeocodeRequest(request_id="r-1", latitude=40.5, longitude=-75.25)
    )
    assert response.candidates[0].display_name == "Boundary Place"
    assert response.requires_human_review is True
    assert any("boundary" in warning.lower() for warning in response.warnings)

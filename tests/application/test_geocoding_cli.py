from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.cli import main
from hikari.geocoding.models import GeocodeDisposition, GeocodeResponse


class FixtureProvider:
    def forward(self, request: object) -> GeocodeResponse:
        return GeocodeResponse(
            request_id=getattr(request, "request_id"),
            provider_id="fixture",
            candidates=(),
            disposition=GeocodeDisposition.NO_MATCH,
            attribution="© OpenStreetMap contributors",
            license="ODbL 1.0",
        )

    reverse = forward


def test_geocode_status_is_offline_and_describes_public_policy(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["geocode", "status", "--workspace", str(tmp_path)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["provider"] == "nominatim"
    assert payload["public_minimum_interval_seconds"] == 1.0
    assert payload["live_authorized"] is False
    assert "OpenStreetMap" in payload["attribution"]


def test_forward_cli_returns_review_only_result_from_injected_provider(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(
        [
            "geocode",
            "forward",
            "--workspace",
            str(tmp_path),
            "--query",
            "Synthetic Station",
            "--authorize-external-transfer",
            "--user-agent",
            "HIKARI/0.1 contact=hikari@example.test",
        ],
        geocoding_provider=FixtureProvider(),
    ) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["disposition"] == "no_match"
    assert payload["requires_human_review"] is True

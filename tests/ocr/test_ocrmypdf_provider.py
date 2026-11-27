from __future__ import annotations

from pathlib import Path

import pytest

from hikari.ocr.models import OcrPolicy, OcrRequest
from hikari.ocr.ocrmypdf_provider import OcrMyPdfProvider


def test_ocr_provider_reports_missing_system_dependencies() -> None:
    provider = OcrMyPdfProvider(
        executable_lookup=lambda _name: None,
        module_available=lambda _name: False,
    )
    availability = provider.availability()
    assert availability.available is False
    assert "ocrmypdf" in availability.missing_dependencies
    assert "tesseract" in availability.missing_dependencies


def test_ocr_provider_runs_bounded_injected_engine(tmp_path: Path) -> None:
    calls: list[tuple[Path, Path, tuple[str, ...]]] = []

    def runner(source: Path, destination: Path, languages: tuple[str, ...], _policy: OcrPolicy) -> None:
        calls.append((source, destination, languages))
        destination.write_bytes(b"%PDF-ocr-output")

    provider = OcrMyPdfProvider(
        runner=runner,
        executable_lookup=lambda _name: "available",
        module_available=lambda _name: True,
    )
    result = provider.process(
        OcrRequest(
            source_artifact_id="artifact-1",
            content=b"%PDF-source",
            languages=("eng", "rus"),
        ),
        OcrPolicy(max_output_bytes=100),
    )
    assert result.content == b"%PDF-ocr-output"
    assert result.languages == ("eng", "rus")
    assert calls and calls[0][2] == ("eng", "rus")

    with pytest.raises(ValueError, match="output byte limit"):
        provider.process(
            OcrRequest(
                source_artifact_id="artifact-2",
                content=b"%PDF-source",
                languages=("eng",),
            ),
            OcrPolicy(max_output_bytes=5),
        )

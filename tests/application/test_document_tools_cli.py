from __future__ import annotations

import json
from pathlib import Path

from hikari.cli import main


def test_document_status_reports_safe_operational_boundaries(
    tmp_path: Path, capsys: object
) -> None:
    assert main(["documents", "status", "--workspace", str(tmp_path)]) == 0

    payload = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert payload["delimited_text"]["encodings"] == [
        "utf-8",
        "utf-8-sig",
        "utf-16-le",
        "utf-16-be",
    ]
    assert set(payload["spreadsheets"]["formats"]) >= {"xlsx", "xls", "ods"}
    assert payload["pdf_layout"]["available"] is True
    assert isinstance(payload["ocr"]["available"], bool)
    assert "workspace" not in json.dumps(payload).lower()


def test_document_inspect_preserves_and_parses_operator_supplied_csv(
    tmp_path: Path, capsys: object
) -> None:
    source = tmp_path / "measurements.csv"
    source.write_text("station,value,unit\nA-1,4.5,mg/L\n", encoding="utf-8")

    assert main(
        [
            "documents",
            "inspect",
            "--workspace",
            str(tmp_path / "workspace"),
            "--path",
            str(source),
            "--media-type",
            "text/csv",
        ]
    ) == 0

    payload = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert payload["artifact"]["content_hash"]
    assert payload["parse"]["classification"] == "structured"
    assert payload["parse"]["fragment_count"] >= 2
    assert payload["parse"]["encoding"] == "utf-8"
    assert str(source) not in json.dumps(payload)

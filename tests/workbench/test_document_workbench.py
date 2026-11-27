from __future__ import annotations

import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

from hikari.workbench.viewmodels import document_diagnostics


ROOT = Path(__file__).parents[2]


def test_document_diagnostics_is_safe_and_explicit() -> None:
    status = document_diagnostics()

    assert status["spreadsheet"]["available"] is True
    assert status["pdf_layout"]["available"] is True
    assert "missing_dependencies" in status["ocr"]
    assert "\\Users\\" not in json.dumps(status)


def test_document_tools_page_renders_without_dependencies_or_files() -> None:
    page = ROOT / "src" / "hikari" / "workbench" / "app_pages" / "documents.py"
    app = AppTest.from_file(str(page), default_timeout=20).run()

    assert not app.exception
    assert any("Document intelligence" in item.value for item in app.subheader)
    assert any("OCR" in item.label for item in app.metric)

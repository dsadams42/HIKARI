import base64
import io
import json
import zipfile

import pytest
from reportlab.pdfgen.canvas import Canvas
from test_spreadsheets import _xlsx

from hikari.evidence.workflow_adapters import DOCUMENT_OPERATORS


def _execute(operation, port, file, configuration=None):
    definition = DOCUMENT_OPERATORS[operation]
    policy = definition.config_model.model_validate(configuration or {})
    return json.loads(next(iter(definition.execute(policy, {port: file}, workspace=file.parent, provider=None).values())))


def test_routes_text_and_selectable_pdf_with_locators(tmp_path):
    text = tmp_path / "report.txt"
    text.write_text("Baseline note\nRevised estimate\n", encoding="utf-8")
    report = _execute("document_structure_assessment", "document", text, {"max_fragments": 1})
    assert report["route"] == "text"
    assert report["omitted_fragments"] == 1
    assert report["fragments"][0]["location"]["character_start"] == 0
    pdf = tmp_path / "report.pdf"
    page = Canvas(str(pdf))
    page.drawString(40, 300, "Station report")
    page.save()
    report = _execute("document_structure_assessment", "document", pdf)
    assert report["route"] == "pdf_text"
    assert report["fragments"][0]["location"]["page"] == 1


def test_image_routes_to_required_ocr_without_invented_text(tmp_path):
    image = tmp_path / "picture.png"
    image.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aD1kAAAAASUVORK5CYII="))
    report = _execute("document_structure_assessment", "document", image)
    assert report["route"] == "ocr_required"
    assert report["complete"] is False and report["fragments"] == []
    image.write_bytes(b"not a PNG")
    with pytest.raises(ValueError, match="declared image format"):
        _execute("document_structure_assessment", "document", image)


def test_extracts_sparse_workbook_cells_with_original_coordinates_and_types(tmp_path):
    workbook = tmp_path / "sparse.xlsx"
    data = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_xlsx([["Count", "12"]]))) as seed, zipfile.ZipFile(data, "w") as output:
        for name in seed.namelist():
            fragment = seed.read(name)
            if name == "xl/worksheets/sheet1.xml":
                fragment = fragment.replace(b'row r="1"', b'row r="5"').replace(b'r="A1"', b'r="C5"')
                fragment = fragment.replace(b'<c r="B1" t="s"><v>1</v>', b'<c r="D5"><v>12</v>')
            output.writestr(name, fragment)
    workbook.write_bytes(data.getvalue())
    result = _execute("structured_table_extraction", "document", workbook, {"row_start": 5, "row_end": 5})
    assert result["sheet_name"] == "Measurements"
    cells = result["rows"][0]["cells"]
    assert [(cell["location"]["row"], cell["location"]["column"], cell["value"]) for cell in cells] == [(5, 3, "Count"), (5, 4, 12)]
    assert cells[1]["location"]["scalar_type"] in {"int", "float"}
    assert result["requires_scientific_review"] is True
    assert any("formula" in warning.lower() for warning in result["warnings"])


def test_pdf_table_adapter_preserves_locations_and_uncertainty(tmp_path):
    pytest.importorskip("pdfplumber")
    pdf = tmp_path / "table.pdf"
    page = Canvas(str(pdf))
    page.grid([40, 125, 200], [400, 422, 444])
    for x, y, value in [(50, 430, "Sample"), (138, 430, "Mass g"), (50, 410, "A-1"), (138, 410, "12")]:
        page.drawString(x, y, value)
    page.save()
    route = _execute("document_structure_assessment", "document", pdf)
    assert route["route"] == "pdf_layout_with_review"
    table = _execute("structured_table_extraction", "document", pdf)
    assert table["requires_scientific_review"] and table["status"] == "candidate_tables"
    item, = table["tables"]
    assert item["page"] == 1 and item["table_id"] == route["table_candidates"][0]["table_id"]
    assert [(cell["row"], cell["column"], cell["content"]) for cell in item["cells"]] == [
        (1, 1, "Sample"), (1, 2, "Mass g"), (2, 1, "A-1"), (2, 2, "12")]

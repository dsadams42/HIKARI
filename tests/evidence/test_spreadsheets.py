from __future__ import annotations

import hashlib
import io
import zipfile

import pytest

from hikari.evidence.models import ArtifactType, SourceArtifact
from hikari.evidence.spreadsheets import SpreadsheetPolicy, parse_workbook


def _xlsx(rows: list[list[str]]) -> bytes:
    shared = [value for row in rows for value in row]
    strings = "".join(f"<si><t>{value}</t></si>" for value in shared)
    cells: list[str] = []
    index = 0
    for row_number, row in enumerate(rows, start=1):
        row_cells = []
        for column_number, _value in enumerate(row, start=1):
            column = chr(64 + column_number)
            row_cells.append(f'<c r="{column}{row_number}" t="s"><v>{index}</v></c>')
            index += 1
        cells.append(f'<row r="{row_number}">{"".join(row_cells)}</row>')
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Measurements" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/sharedStrings.xml",
            f'<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="{len(shared)}" uniqueCount="{len(shared)}">{strings}</sst>',
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetData>{"".join(cells)}</sheetData></worksheet>',
        )
    return stream.getvalue()


def _artifact(content: bytes) -> SourceArtifact:
    return SourceArtifact(
        artifact_id="artifact-workbook",
        source_uri="synthetic://workbook.xlsx",
        artifact_type=ArtifactType.DATASET,
        content_hash=hashlib.sha256(content).hexdigest(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        local_path="objects/workbook.xlsx",
    )


def test_workbook_parser_emits_typed_cell_locations_and_sheet_report() -> None:
    content = _xlsx([["station", "value"], ["S-1", "12"]])
    result = parse_workbook(_artifact(content), content, SpreadsheetPolicy())

    assert result.complete is True
    assert result.sheet_reports[0].sheet_name == "Measurements"
    assert result.sheet_reports[0].row_count == 2
    assert [fragment.content for fragment in result.fragments] == [
        "station", "value", "S-1", "12"
    ]
    assert result.fragments[-1].location.sheet == "Measurements"
    assert result.fragments[-1].location.row == 2
    assert result.fragments[-1].location.column == 2
    assert result.fragments[-1].location.scalar_type == "str"


def test_workbook_parser_rejects_malformed_and_budget_exhaustion() -> None:
    with pytest.raises(ValueError, match="cannot be parsed"):
        parse_workbook(_artifact(b"not-a-workbook"), b"not-a-workbook", SpreadsheetPolicy())

    content = _xlsx([["a", "b"], ["1", "2"]])
    with pytest.raises(ValueError, match="cell limit"):
        parse_workbook(
            _artifact(content),
            content,
            SpreadsheetPolicy(max_cells=3),
        )

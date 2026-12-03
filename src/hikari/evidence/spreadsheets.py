"""Bounded, non-executing workbook parsing through python-calamine."""

from __future__ import annotations

import hashlib
import io
from datetime import date, datetime, time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from hikari.evidence.models import EvidenceFragment, EvidenceLocation, SourceArtifact


class SpreadsheetModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SpreadsheetPolicy(SpreadsheetModel):
    max_bytes: int = Field(default=50_000_000, gt=0)
    max_sheets: int = Field(default=100, gt=0)
    max_rows_per_sheet: int = Field(default=100_000, gt=0)
    max_columns_per_sheet: int = Field(default=2_000, gt=0)
    max_cells: int = Field(default=1_000_000, gt=0)
    max_cell_characters: int = Field(default=1_000_000, gt=0)


class SheetParseReport(SpreadsheetModel):
    sheet_name: str
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)
    populated_cells: int = Field(ge=0)
    warnings: tuple[str, ...] = ()


class WorkbookParseReport(SpreadsheetModel):
    artifact_id: str
    complete: bool
    fragments: tuple[EvidenceFragment, ...]
    sheet_reports: tuple[SheetParseReport, ...]
    warnings: tuple[str, ...] = ()


def _cell_text(value: Any) -> str:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return str(value)


def _fragment_id(artifact_id: str, sheet: str, row: int, column: int, text: str) -> str:
    material = f"{artifact_id}:{sheet}:{row}:{column}:{text}".encode("utf-8")
    return f"fragment-{hashlib.sha256(material).hexdigest()[:20]}"


def parse_workbook(
    artifact: SourceArtifact,
    content: bytes,
    policy: SpreadsheetPolicy,
) -> WorkbookParseReport:
    if len(content) > policy.max_bytes:
        raise ValueError("workbook exceeds byte limit")
    try:
        from python_calamine import CalamineWorkbook

        workbook = CalamineWorkbook.from_filelike(io.BytesIO(content))
    except Exception as exc:
        raise ValueError(f"workbook cannot be parsed: {type(exc).__name__}") from exc
    try:
        if len(workbook.sheet_names) > policy.max_sheets:
            raise ValueError("workbook exceeds sheet limit")
        fragments: list[EvidenceFragment] = []
        reports: list[SheetParseReport] = []
        total_cells = 0
        for sheet_index, sheet_name in enumerate(workbook.sheet_names):
            sheet = workbook.get_sheet_by_index(sheet_index)
            end = sheet.end
            rows = int(end[0]) + 1 if end is not None else 0
            columns = int(end[1]) + 1 if end is not None else 0
            if rows > policy.max_rows_per_sheet:
                raise ValueError("workbook exceeds row limit")
            if columns > policy.max_columns_per_sheet:
                raise ValueError("workbook exceeds column limit")
            if rows * columns + total_cells > policy.max_cells:
                raise ValueError("workbook exceeds cell limit")
            warnings: list[str] = []
            if sheet.merged_cell_ranges:
                warnings.append("Sheet contains merged cells; tabular semantics require review.")
            populated = 0
            # Calamine retains leading rows in iter_rows, but crops leading columns.
            first_column = int(sheet.start[1]) + 1 if sheet.start is not None else 1
            for row_number, row in enumerate(sheet.iter_rows(), start=1):
                for column_number, value in enumerate(row, start=first_column):
                    total_cells += 1
                    if total_cells > policy.max_cells:
                        raise ValueError("workbook exceeds cell limit")
                    if value is None or value == "":
                        continue
                    text = _cell_text(value)
                    if len(text) > policy.max_cell_characters:
                        raise ValueError("workbook cell exceeds character limit")
                    populated += 1
                    fragments.append(
                        EvidenceFragment(
                            fragment_id=_fragment_id(
                                artifact.artifact_id,
                                sheet_name,
                                row_number,
                                column_number,
                                text,
                            ),
                            artifact_id=artifact.artifact_id,
                            content=text,
                            location=EvidenceLocation(
                                table=sheet_name,
                                sheet=sheet_name,
                                row=row_number,
                                column=column_number,
                                scalar_type=type(value).__name__,
                            ),
                            extraction_method="python-calamine-cell-v1",
                        )
                    )
            reports.append(
                SheetParseReport(
                    sheet_name=sheet_name,
                    row_count=rows,
                    column_count=columns,
                    populated_cells=populated,
                    warnings=tuple(warnings),
                )
            )
        return WorkbookParseReport(
            artifact_id=artifact.artifact_id,
            complete=True,
            fragments=tuple(fragments),
            sheet_reports=tuple(reports),
            warnings=tuple(
                warning for report in reports for warning in report.warnings
            ),
        )
    finally:
        workbook.close()


__all__ = [
    "SheetParseReport",
    "SpreadsheetPolicy",
    "WorkbookParseReport",
    "parse_workbook",
]

"""Convert explicit coverage denominators and targets into ranked research inputs."""

from __future__ import annotations

import hashlib
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.inventory.tables import read_table


class CoverageModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class CoverageCell(CoverageModel):
    dataset_version: str = Field(min_length=1, max_length=160)
    area_id: str = Field(min_length=1, max_length=160)
    area_label: str = Field(min_length=1, max_length=140)
    attribute: str = Field(min_length=1, max_length=100)
    total_eligible: int = Field(ge=0, le=10**12)
    labeled: int = Field(ge=0, le=10**12)
    target_coverage: Decimal = Field(gt=0, le=1, decimal_places=6)

    @model_validator(mode="after")
    def check_counts(self) -> CoverageCell:
        if self.labeled > self.total_eligible:
            raise ValueError("Labeled count cannot exceed the eligible denominator.")
        return self

    @property
    def shortfall(self) -> int:
        target = (self.total_eligible * self.target_coverage).to_integral_value(rounding=ROUND_CEILING)
        return max(0, int(target) - self.labeled)

    @property
    def coverage(self) -> Decimal:
        return Decimal(self.labeled) / Decimal(self.total_eligible)


class CoverageTarget(CoverageCell):
    gap_id: str = Field(pattern=r"^gap-[0-9a-f]{20}$")
    labels_needed: int = Field(gt=0)

    @model_validator(mode="after")
    def check_shortfall(self) -> CoverageTarget:
        if self.labels_needed != self.shortfall:
            raise ValueError("Coverage shortfall does not match the counts and target.")
        return self


class CoveragePlan(CoverageModel):
    input_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    dataset_version: str = Field(min_length=1, max_length=160)
    input_row_count: int = Field(gt=0)
    excluded_empty_area_count: int = Field(ge=0)
    already_at_target_count: int = Field(ge=0)
    remaining_gap_count: int = Field(ge=0)
    targets: tuple[CoverageTarget, ...] = Field(max_length=20)

    @model_validator(mode="after")
    def check_plan(self) -> CoveragePlan:
        counts = self.excluded_empty_area_count + self.already_at_target_count + self.remaining_gap_count
        if counts + len(self.targets) != self.input_row_count:
            raise ValueError("Coverage plan totals do not match the input row count.")
        keys = {(item.area_id, item.attribute) for item in self.targets}
        if len(keys) != len(self.targets) or any(
            item.dataset_version != self.dataset_version
            or item.gap_id != _gap_id(self.input_sha256, item.area_id, item.attribute)
            for item in self.targets
        ):
            raise ValueError("Coverage plan contains inconsistent target identifiers or versions.")
        return self

    def select(self, gap_id: str | None) -> CoverageTarget:
        if not self.targets:
            raise ValueError("There are no under-target regions to research.")
        if gap_id is None:
            return self.targets[0]
        for item in self.targets:
            if item.gap_id == gap_id:
                return item
        raise ValueError("Gap ID is not in this coverage plan.")


def _gap_id(digest: str, area_id: str, attribute: str) -> str:
    identity = f"{digest}\0{area_id}\0{attribute}".encode("utf-8")
    return "gap-" + hashlib.sha256(identity).hexdigest()[:20]


def plan_coverage(path: Path, *, limit: int = 5) -> CoveragePlan:
    if not 1 <= limit <= 20:
        raise ValueError("Coverage limit must be between 1 and 20.")
    rows, digest = read_table(path)
    for row in rows:
        if any(isinstance(row.get(key), bool) for key in ("total_eligible", "labeled", "target_coverage")):
            raise ValueError("Coverage counts and targets must be numbers, not booleans.")
    cells = [CoverageCell.model_validate(row) for row in rows]
    versions = {cell.dataset_version for cell in cells}
    if len(versions) != 1:
        raise ValueError("A coverage plan must use one inventory version.")
    keys = {(cell.area_id, cell.attribute) for cell in cells}
    if len(keys) != len(cells):
        raise ValueError("Coverage contains duplicate area and attribute keys.")
    gaps = sorted(
        (cell for cell in cells if cell.shortfall),
        key=lambda cell: (-cell.shortfall, cell.coverage, cell.area_id, cell.attribute),
    )
    targets = []
    for cell in gaps[:limit]:
        targets.append(CoverageTarget(
            **cell.model_dump(),
            gap_id=_gap_id(digest, cell.area_id, cell.attribute),
            labels_needed=cell.shortfall,
        ))
    return CoveragePlan(
        input_sha256=digest, dataset_version=cells[0].dataset_version,
        input_row_count=len(cells), excluded_empty_area_count=sum(not cell.total_eligible for cell in cells),
        already_at_target_count=sum(cell.total_eligible > 0 and not cell.shortfall for cell in cells),
        remaining_gap_count=len(gaps) - len(targets), targets=tuple(targets),
    )

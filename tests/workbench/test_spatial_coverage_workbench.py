from __future__ import annotations

from pathlib import Path

from hikari.coverage.models import (
    CoverageRecord,
    SpatialCoveragePolicy,
)
from hikari.coverage.spatial import SpatialCoveragePlanner
from hikari.resolution.models import Coordinate, Polygon
from hikari.workbench.viewmodels import spatial_coverage_summary, spatial_coverage_svg


def _report():  # type: ignore[no-untyped-def]
    policy = SpatialCoveragePolicy(
        policy_id="regional-grid",
        version="1.0.0",
        study_area=Polygon(
            polygon_id="study-area",
            vertices=(
                Coordinate(latitude=0, longitude=0),
                Coordinate(latitude=0, longitude=1.7),
                Coordinate(latitude=0.8, longitude=1.7),
                Coordinate(latitude=0.8, longitude=0),
            ),
        ),
        analysis_crs="EPSG:3857",
        cell_size_m=100_000,
    )
    return SpatialCoveragePlanner().assess(
        policy,
        (
            CoverageRecord(
                observation_id="west-observation",
                entity_id="west-station",
                attribute_id="temperature",
                evidence_fragment_ids=("fragment",),
                coordinate=Coordinate(latitude=0.4, longitude=0.4),
            ),
        ),
    )


def test_spatial_summary_exposes_policy_counts_ranked_targets_and_warnings() -> None:
    report = _report()

    summary = spatial_coverage_summary(report)

    assert summary["policy_id"] == "regional-grid"
    assert summary["policy_version"] == "1.0.0"
    assert summary["analysis_crs"] == "EPSG:3857"
    assert summary["covered_cells"] == 1
    assert summary["gap_cells"] == 1
    assert summary["ranked_targets"][0]["cell_id"] == report.gaps[0].cell_id
    assert summary["ranked_targets"][0]["centroid"]
    assert summary["ranked_targets"][0]["bounds_wgs84"]


def test_svg_projection_escapes_cell_labels_and_uses_report_geometry() -> None:
    report = _report()
    unsafe = report.model_copy(
        update={
            "cells": (
                report.cells[0].model_copy(update={"cell_id": '<script>alert("x")</script>'}),
                *report.cells[1:],
            )
        }
    )

    svg = spatial_coverage_svg(unsafe)

    assert svg.startswith('<svg role="img"')
    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg
    assert "<polygon" in svg


def test_collection_page_uses_backend_spatial_projection() -> None:
    page = (
        Path(__file__).parents[2]
        / "src"
        / "hikari"
        / "workbench"
        / "app_pages"
        / "collection.py"
    )
    source = page.read_text(encoding="utf-8")

    assert "collection_operator_summary" in source
    assert "spatial_coverage_svg" in source
    assert 'st.html(spatial_coverage_svg(' in source
    assert "Ranked spatial follow-up targets" in source
    assert "Collection round history" in source

"""Pure workbench projections with no Streamlit dependencies."""

from __future__ import annotations

import json
from html import escape
import os
import shutil
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from hikari.core.capability_registry import default_capability_registry
from hikari.multilingual.catalog import ModelCatalog, ModelStore
from hikari.persistence.database import Database
from hikari.persistence.repository import ScientificRepository
from hikari.review.service import ReviewService
from hikari.collection.models import CollectionRun
from hikari.coverage.models import SpatialCoverageReport
from hikari.ocr.ocrmypdf_provider import OcrMyPdfProvider
from hikari.geocoding.cache import GeocodingCache


def project_summary(project: Path) -> dict[str, Any]:
    demonstrations = tuple((project / "demonstrations").glob("example_*"))
    packages = tuple(project.glob("adaptation*/project-package.json"))
    database_path = project / "execution" / "hikari.sqlite3"
    observations = 0
    if database_path.is_file():
        observations = ScientificRepository(Database(database_path)).observation_count()
    return {
        "project_id": project.name,
        "demonstrations": len(demonstrations),
        "packages": len(packages),
        "observations": observations,
    }


def observation_rows(repository: ScientificRepository) -> list[dict[str, Any]]:
    review = ReviewService(repository)
    return [
        {
            "observation_id": item.observation_id,
            "entity_id": item.entity_id,
            "attribute": item.attribute_id,
            "value": json.dumps(item.value, ensure_ascii=False, sort_keys=True),
            "unit": item.unit,
            "evidence_count": len(item.evidence_fragment_ids),
            "review_status": review.status(item.observation_id).value,
        }
        for item in repository.list_observations()
        if repository.entity_normalization_output_id(item.observation_id) is None
    ]


def multilingual_observation(
    repository: ScientificRepository,
    observation_id: str,
    *,
    catalog: ModelCatalog | None = None,
) -> dict[str, Any]:
    """Project multilingual lineage without exposing managed filesystem paths."""

    observation = repository.get_observation(observation_id)
    fragments = []
    for fragment_id in observation.evidence_fragment_ids:
        fragment = repository.get_fragment(fragment_id)
        artifact = repository.get_artifact(fragment.artifact_id)
        fragments.append(
            {
                "fragment_id": fragment.fragment_id,
                "artifact_id": artifact.artifact_id,
                "source_uri": artifact.source_uri,
                "content_hash": artifact.content_hash,
                "location": fragment.location.model_dump(mode="json"),
                "original_text": fragment.content,
                "authoritative_source": True,
            }
        )
    catalog_by_digest = {
        item.model_digest: item for item in (catalog.entries if catalog else ())
    }
    translations = []
    requires_review = False
    for translation_id in observation.translation_record_ids:
        item = repository.get_translation(translation_id)
        entry = catalog_by_digest.get(item.model_digest)
        failed = tuple(
            check.model_dump(mode="json")
            for check in item.preservation_checks
            if not check.passed
        )
        requires_review = requires_review or item.review_required or bool(failed)
        translations.append(
            {
                "translation_id": item.translation_id,
                "fragment_id": item.fragment_id,
                "literal_text": item.literal_text,
                "derived": True,
                "source_language": item.source_language,
                "target_language": item.target_language,
                "route": list(item.route),
                "provider_id": item.provider_id,
                "provider_version": item.provider_version,
                "request_id": item.request_id,
                "runtime_ms": item.runtime_ms,
                "model_id": item.model_id,
                "model_digest": item.model_digest,
                "license": (
                    item.provider_metadata.get("license")
                    or (entry.license if entry is not None else None)
                ),
                "upstream_revision": (
                    item.provider_metadata.get("upstream_revision")
                    or (entry.upstream_revision if entry is not None else None)
                ),
                "disposition": item.disposition.value,
                "failed_checks": list(failed),
                "warnings": list(item.warnings),
                "review_required": item.review_required,
            }
        )
    interpretations = []
    for interpretation_id in observation.translation_interpretation_ids:
        item = repository.get_translation_interpretation(interpretation_id)
        requires_review = requires_review or item.review_required
        interpretations.append(
            {
                "interpretation_id": item.interpretation_id,
                "translation_id": item.translation_id,
                "interpreted_text": item.interpreted_text,
                "derived": True,
                "backend_id": item.backend_id,
                "model_id": item.model_id,
                "glossary_refs": list(item.glossary_refs),
                "alternatives": list(item.alternatives),
                "warnings": list(item.warnings),
                "review_required": item.review_required,
            }
        )
    return {
        "observation_id": observation_id,
        "fragments": fragments,
        "translations": translations,
        "interpretations": interpretations,
        "requires_review": requires_review,
    }


def multilingual_diagnostics(
    workspace: Path,
    *,
    catalog_path: Path | None = None,
    model_store: Path | None = None,
) -> dict[str, Any]:
    """Return safe local-provider diagnostics without credentials or model paths."""

    catalog_path = catalog_path or (
        Path(__file__).resolve().parents[1] / "multilingual" / "catalog.json"
    )
    model_store = model_store or workspace.resolve() / "translation-models"
    try:
        catalog = ModelCatalog.from_path(catalog_path)
        installed = ModelStore(model_store, catalog).installed_models()
        entries = len(catalog.entries)
        error = None
    except (OSError, TypeError, ValueError, KeyError) as exc:
        installed = ()
        entries = 0
        error = type(exc).__name__
    return {
        "lingua_available": find_spec("lingua") is not None,
        "ctranslate2_available": find_spec("ctranslate2") is not None,
        "sentencepiece_available": find_spec("sentencepiece") is not None,
        "transformers_available": find_spec("transformers") is not None,
        "catalog_entries": entries,
        "available_models": [
            {
                "entry_id": item.entry_id,
                "model_id": item.model_id,
                "strategy": item.strategy,
                "supported_languages": list(item.supported_languages),
                "license": item.license,
            }
            for item in catalog.entries
        ] if error is None else [],
        "installed_models": [
            {
                "entry_id": item.entry.entry_id,
                "model_id": item.entry.model_id,
                "route": list(item.entry.route) if item.entry.route else None,
                "supported_languages": list(item.entry.supported_languages),
                "license": item.entry.license,
                "model_digest": item.model_digest,
            }
            for item in installed
        ],
        "error_type": error,
    }


def diagnostics(workspace: Path) -> dict[str, Any]:
    capabilities = default_capability_registry().definitions()
    return {
        "workspace": str(workspace.resolve()),
        "codex_available": shutil.which("codex") is not None,
        "codex_web_available": shutil.which("codex") is not None,
        "codex_web_authorized": os.environ.get("HIKARI_AUTHORIZE_CODEX_WEB") == "1",
        "firecrawl_credential_present": bool(os.environ.get("FIRECRAWL_API_KEY")),
        "firecrawl_authorized": os.environ.get("HIKARI_AUTHORIZE_FIRECRAWL") == "1",
        "implemented_capabilities": sum(
            item.status.value == "implemented" for item in capabilities
        ),
        "registered_capabilities": len(capabilities),
        "multilingual": multilingual_diagnostics(workspace),
        "documents": document_diagnostics(),
    }


def document_diagnostics() -> dict[str, Any]:
    """Report local document-tool availability without exposing executable paths."""

    ocr = OcrMyPdfProvider().availability()
    return {
        "delimited_text": {
            "available": True,
            "encodings": ["utf-8", "utf-8-sig", "utf-16-le", "utf-16-be"],
            "delimiters": [",", "tab", ";"],
        },
        "spreadsheet": {
            "available": find_spec("python_calamine") is not None,
            "formats": ["xls", "xlsx", "xlsm", "xlsb", "ods"],
        },
        "pdf_layout": {
            "available": find_spec("pdfplumber") is not None,
            "candidate_tables_are_heuristic": True,
        },
        "ocr": {
            "available": ocr.available,
            "provider": ocr.provider_id,
            "provider_version": ocr.provider_version,
            "missing_dependencies": list(ocr.missing_dependencies),
            "derived_artifact_only": True,
        },
    }


def geocoding_diagnostics(workspace: Path) -> dict[str, Any]:
    cache = GeocodingCache(workspace.resolve() / "geocoding-cache")
    return {
        "provider": "nominatim",
        "endpoint": "https://nominatim.openstreetmap.org",
        "attribution": "© OpenStreetMap contributors",
        "license": "ODbL 1.0",
        "cached_entries": cache.count(),
        "public_minimum_interval_seconds": 1.0,
        "requires_explicit_authorization": True,
        "live_authorized": False,
        "results_are_review_candidates": True,
    }


def spatial_coverage_summary(report: SpatialCoverageReport) -> dict[str, Any]:
    """Project a spatial report into safe operator-facing diagnostics."""

    return {
        "policy_id": report.policy_id,
        "policy_version": report.policy_version,
        "policy_digest": report.policy_digest,
        "analysis_crs": report.analysis_crs,
        "satisfied": report.satisfied,
        "total_cells": len(report.cells),
        "covered_cells": report.covered_cell_count,
        "provisional_cells": report.provisional_cell_count,
        "gap_cells": report.gap_cell_count,
        "excluded_observation_ids": list(report.excluded_observation_ids),
        "warnings": list(report.warnings),
        "ranked_targets": [
            {
                "rank": index,
                "gap_id": gap.gap_id,
                "cell_id": gap.cell_id,
                "status": gap.status.value,
                "centroid": gap.centroid.model_dump(mode="json"),
                "bounds_wgs84": list(gap.bounds_wgs84),
                "observation_deficit": gap.observation_deficit,
                "nearest_observation_distance_m": gap.nearest_observation_distance_m,
                "priority_weight": gap.priority_weight,
                "priority_score": gap.priority_score,
                "reason": gap.reason,
                "follow_up_objective": gap.follow_up_objective,
            }
            for index, gap in enumerate(report.gaps, start=1)
        ],
        "cells": [
            {
                "cell_id": cell.cell_id,
                "status": cell.status.value,
                "centroid": cell.centroid.model_dump(mode="json"),
                "bounds_wgs84": list(cell.bounds_wgs84),
                "supported_observation_count": cell.supported_observation_count,
                "provisional_observation_count": len(
                    cell.provisional_observation_ids
                ),
                "excluded_observation_count": len(cell.excluded_observation_ids),
            }
            for cell in report.cells
        ],
    }


def collection_operator_summary(run: CollectionRun) -> dict[str, Any]:
    latest = run.rounds[-1] if run.rounds else None
    spatial_report = (
        latest.coverage_report.spatial_report if latest is not None else None
    )
    pending_spatial_gap = None
    if spatial_report is not None and run.next_gap_ids:
        pending_spatial_gap = next(
            (gap for gap in spatial_report.gaps if gap.gap_id in run.next_gap_ids),
            None,
        )
    selected_cell_id = None
    if pending_spatial_gap is not None:
        selected_cell_id = pending_spatial_gap.cell_id
    elif latest is not None and latest.objective.spatial_target is not None:
        selected_cell_id = latest.objective.spatial_target.cell_id
    return {
        "collection_id": run.collection_id,
        "state": run.state.value,
        "stop_reason": run.stop_reason,
        "round_count": len(run.rounds),
        "selected_gap_ids": list(run.next_gap_ids),
        "selected_cell_id": selected_cell_id,
        "selected_spatial_target": (
            {
                "gap_id": pending_spatial_gap.gap_id,
                "cell_id": pending_spatial_gap.cell_id,
                "centroid": pending_spatial_gap.centroid.model_dump(mode="json"),
                "bounds_wgs84": list(pending_spatial_gap.bounds_wgs84),
                "follow_up_objective": pending_spatial_gap.follow_up_objective,
            }
            if pending_spatial_gap is not None
            else None
        ),
        "spatial_coverage": (
            spatial_coverage_summary(spatial_report)
            if spatial_report is not None
            else None
        ),
        "rounds": [
            {
                "round": item.round_number,
                "workflow_state": item.workflow_state.value,
                "targeted_gap_ids": list(item.targeted_gap_ids),
                "targeted_cell_id": (
                    item.objective.spatial_target.cell_id
                    if item.objective.spatial_target is not None
                    else None
                ),
                "queries": list(item.queries),
                "observations": len(item.observation_ids),
                "coverage_satisfied": item.coverage_report.satisfied,
            }
            for item in run.rounds
        ],
    }


def spatial_coverage_svg(
    report: SpatialCoverageReport, *, width: int = 720, height: int = 320
) -> str:
    """Render report geometry only as a dependency-free, escaped SVG overview."""

    cell_rings = [
        (cell, _geometry_rings(cell.geometry_geojson)) for cell in report.cells
    ]
    positions = [point for _, rings in cell_rings for ring in rings for point in ring]
    if not positions:
        return (
            '<svg role="img" aria-label="Empty spatial coverage report" '
            f'viewBox="0 0 {width} {height}"><title>Empty spatial coverage report</title></svg>'
        )
    min_x = min(point[0] for point in positions)
    max_x = max(point[0] for point in positions)
    min_y = min(point[1] for point in positions)
    max_y = max(point[1] for point in positions)
    span_x = max(max_x - min_x, 1e-12)
    span_y = max(max_y - min_y, 1e-12)
    padding = 12.0

    def project(point: tuple[float, float]) -> tuple[float, float]:
        x = padding + ((point[0] - min_x) / span_x) * (width - 2 * padding)
        y = padding + ((max_y - point[1]) / span_y) * (height - 2 * padding)
        return x, y

    colors = {
        "covered": "#3AA76D",
        "undersampled": "#E5A13C",
        "distance_gap": "#D35C5C",
        "ambiguous": "#7B6FD0",
        "outside": "#7A8793",
    }
    polygons: list[str] = []
    for cell, rings in cell_rings:
        label = escape(cell.cell_id, quote=True)
        status = escape(cell.status.value, quote=True)
        fill = colors.get(cell.status.value, "#7A8793")
        for ring in rings:
            points = " ".join(
                f"{x:.2f},{y:.2f}" for x, y in (project(point) for point in ring)
            )
            polygons.append(
                f'<polygon points="{points}" fill="{fill}" fill-opacity="0.72" '
                f'stroke="#17202A" stroke-width="1" data-cell-id="{label}">'
                f"<title>{label} · {status}</title></polygon>"
            )
    return (
        '<svg role="img" aria-label="Spatial coverage grid" '
        f'viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg">'
        "<title>Spatial coverage grid</title>"
        + "".join(polygons)
        + "</svg>"
    )


def _geometry_rings(geometry: dict[str, Any]) -> list[list[tuple[float, float]]]:
    geometry_type = geometry.get("type")
    coordinates = geometry.get("coordinates")
    if geometry_type == "Polygon" and isinstance(coordinates, list):
        return [_numeric_ring(ring) for ring in coordinates if isinstance(ring, list)]
    if geometry_type == "MultiPolygon" and isinstance(coordinates, list):
        return [
            _numeric_ring(ring)
            for polygon in coordinates
            if isinstance(polygon, list)
            for ring in polygon
            if isinstance(ring, list)
        ]
    return []


def _numeric_ring(values: list[Any]) -> list[tuple[float, float]]:
    ring: list[tuple[float, float]] = []
    for point in values:
        if (
            isinstance(point, list)
            and len(point) >= 2
            and isinstance(point[0], (int, float))
            and isinstance(point[1], (int, float))
        ):
            ring.append((float(point[0]), float(point[1])))
    return ring


__all__ = [
    "diagnostics",
    "collection_operator_summary",
    "multilingual_diagnostics",
    "multilingual_observation",
    "observation_rows",
    "project_summary",
    "spatial_coverage_summary",
    "spatial_coverage_svg",
]

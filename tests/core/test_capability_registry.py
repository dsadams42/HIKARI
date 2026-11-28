from __future__ import annotations

from hikari.core.capability_registry import (
    CapabilityStatus,
    default_capability_registry,
)


def test_registry_reports_executable_multilingual_capabilities() -> None:
    registry = default_capability_registry()

    assert registry.get("evidence_extraction").status is CapabilityStatus.IMPLEMENTED
    assert registry.get("language_identification").status is CapabilityStatus.IMPLEMENTED
    assert registry.get("evidence_translation").status is CapabilityStatus.IMPLEMENTED
    assert "identify" in registry.get("language_identification").supported_operations
    assert "translate" in registry.get("evidence_translation").supported_operations
    assert registry.get("scientific_validation").status is CapabilityStatus.IMPLEMENTED
    assert registry.get("coverage_assessment").supported_operations == (
        "assess",
        "assess_entity_readiness",
        "target_follow_up",
    )
    spatial = registry.get("spatial_coverage_planning")
    assert spatial.status is CapabilityStatus.IMPLEMENTED
    assert spatial.supported_operations == (
        "generate_cells",
        "assign_observations",
        "measure_coverage",
        "rank_spatial_gaps",
    )
    assert any("raster" in limitation.lower() for limitation in spatial.limitations)
    assert registry.get("scientific_validation").validation_requirements


def test_registry_reports_document_intelligence_capabilities_and_boundaries() -> None:
    registry = default_capability_registry()

    assert registry.get("document_parsing").status is CapabilityStatus.IMPLEMENTED
    assert "parse_spreadsheet" in registry.get("document_parsing").supported_operations
    assert registry.get("document_layout_extraction").status is CapabilityStatus.IMPLEMENTED
    assert "extract_candidate_tables" in registry.get(
        "document_layout_extraction"
    ).supported_operations
    ocr = registry.get("document_ocr")
    assert ocr.status is CapabilityStatus.IMPLEMENTED
    assert any("optional" in limitation.lower() for limitation in ocr.limitations)


def test_registry_reports_geocoding_as_provider_bounded_capability() -> None:
    geocoding = default_capability_registry().get("geocoding")
    assert geocoding.status is CapabilityStatus.EXPERIMENTAL
    assert geocoding.supported_operations == (
        "forward_geocode",
        "reverse_geocode",
        "rank_candidates",
        "cache_lookup",
        "assess_location",
        "provider_fallback",
    )
    assert any("authoriz" in item.lower() for item in geocoding.limitations)


def test_registry_reports_known_and_unknown_capability_gaps() -> None:
    registry = default_capability_registry()

    gaps = registry.gaps_for(["evidence_extraction", "scientific_validation", "image_segmentation"])

    assert [gap.capability_id for gap in gaps] == ["image_segmentation"]
    assert gaps[0].known_capability is False

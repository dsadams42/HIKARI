from __future__ import annotations

from hikari.core.capability_registry import (
    CapabilityStatus,
    default_capability_registry,
)


def test_registry_distinguishes_implemented_and_proposed_capabilities() -> None:
    registry = default_capability_registry()

    assert registry.get("evidence_extraction").status is CapabilityStatus.IMPLEMENTED
    assert registry.get("scientific_validation").status is CapabilityStatus.IMPLEMENTED
    assert registry.get("coverage_assessment").supported_operations == (
        "assess",
        "target_follow_up",
    )
    assert registry.get("scientific_validation").validation_requirements


def test_registry_reports_known_and_unknown_capability_gaps() -> None:
    registry = default_capability_registry()

    gaps = registry.gaps_for(["evidence_extraction", "scientific_validation", "image_segmentation"])

    assert [gap.capability_id for gap in gaps] == ["image_segmentation"]
    assert gaps[0].known_capability is False

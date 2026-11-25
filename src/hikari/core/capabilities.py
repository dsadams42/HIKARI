"""Controlled vocabulary and current implementation status for capabilities."""

KNOWN_CAPABILITIES = frozenset(
    {
        "task_planning",
        "information_discovery",
        "information_acquisition",
        "evidence_extraction",
        "deterministic_transformation",
        "evidence_synthesis",
        "entity_resolution",
        "spatial_resolution",
        "scientific_validation",
        "coverage_assessment",
    }
)

# Only capabilities exercised by the first single-task substrate.
IMPLEMENTED_CAPABILITIES = frozenset(
    {
        "evidence_extraction",
        "scientific_validation",
    }
)

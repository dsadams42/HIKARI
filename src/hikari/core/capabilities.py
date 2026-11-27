"""Controlled vocabulary and current implementation status for capabilities."""

KNOWN_CAPABILITIES = frozenset(
    {
        "task_planning",
        "information_discovery",
        "information_acquisition",
        "document_parsing",
        "document_layout_extraction",
        "document_ocr",
        "language_identification",
        "evidence_translation",
        "evidence_extraction",
        "deterministic_transformation",
        "evidence_synthesis",
        "entity_resolution",
        "spatial_resolution",
        "geocoding",
        "spatial_coverage_planning",
        "scientific_validation",
        "coverage_assessment",
    }
)

# Tools with bounded operator surfaces that are not yet available as compiled workflow
# operations. Adaptation must surface these as capability gaps until orchestration exists.
EXPERIMENTAL_CAPABILITIES = frozenset({"geocoding"})

# Capabilities with executable Phase III implementations.  Availability is still
# checked per workflow because a provider, policy, or authorization may be absent.
IMPLEMENTED_CAPABILITIES = frozenset(
    {
        "task_planning",
        "information_discovery",
        "information_acquisition",
        "document_parsing",
        "document_layout_extraction",
        "document_ocr",
        "language_identification",
        "evidence_translation",
        "evidence_extraction",
        "deterministic_transformation",
        "evidence_synthesis",
        "entity_resolution",
        "spatial_resolution",
        "spatial_coverage_planning",
        "scientific_validation",
        "coverage_assessment",
    }
)

# The original one-shot ExecutionEngine has no service orchestration and may only
# perform bounded extraction directly.  Other capabilities execute through the
# Phase III workflow runtime and its registered application-owned handlers.
DIRECT_REASONING_CAPABILITIES = frozenset({"evidence_extraction"})

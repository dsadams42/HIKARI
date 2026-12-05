"""Controlled vocabulary and current implementation status for capabilities."""

ARTIFACT_CAPABILITIES = frozenset({
    "inventory_audit", "inventory_coverage_planning", "inventory_acquisition_brief",
    "boundary_release_comparison", "evidence_feasibility_assessment",
    "dataset_profiling", "dataset_access_assessment", "schema_mapping",
    "dataset_harmonization", "dataset_integration", "dataset_semantic_assessment",
    "dataset_comparison", "fitness_for_use_assessment", "scientific_aggregation",
    "source_relationship_assessment", "claim_reconciliation",
    "document_structure_assessment", "structured_table_extraction", "vector_spatial_analysis",
    "raster_spatial_analysis", "sampling_design", "uncertainty_propagation", "parquet_export", "geoparquet_export",
    "geographic_reference_preparation", "geographic_reference_resolution",
    "geographic_dataset_construction", "artifact_readback", "scientific_record_assembly",
})

KNOWN_CAPABILITIES = ARTIFACT_CAPABILITIES | frozenset(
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

# Capabilities unavailable in a default registry. The application can enable
# geocoding for a package that declares policy and has an operator provider.
EXPERIMENTAL_CAPABILITIES = frozenset({"geocoding"})

# Capabilities with executable Phase III implementations.  Availability is still
# checked per workflow because a provider, policy, or authorization may be absent.
IMPLEMENTED_CAPABILITIES = ARTIFACT_CAPABILITIES | frozenset(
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

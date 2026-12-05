"""Generate the capability inventory from the registry and reviewed evidence."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from hikari.core.capability_registry import default_capability_registry


ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "docs" / "capability_inventory.json"
ARTIFACT_TESTS = "tests/integration/test_artifact_workflows.py"
DATASET_WORKFLOW_TEST = f"{ARTIFACT_TESTS}::test_dataset_discovery_stages_a_bounded_harmonized_sample"
DATASET_ASSESSMENT_TEST = f"{ARTIFACT_TESTS}::test_release_comparison_and_fitness_on_a_bounded_profile"
METHODS_TEST = f"{ARTIFACT_TESTS}::test_document_vector_sampling_and_uncertainty_deliver_scientific_artifacts"
RELATED_PRODUCTS_TEST = f"{ARTIFACT_TESTS}::test_constructed_geography_and_tabular_products_can_be_read_back"
RECORD_ASSEMBLY_TEST = ("tests/integration/test_scientific_record_assembly.py"
                        "::test_materialized_record_assembly_reaches_review_and_exports_related_products")
GEOGRAPHIC_REFERENCE_TEST = ("tests/integration/test_geographic_reference_resolution.py"
                            "::test_reference_resolution_compiles_to_related_parquet_drafts")
CLAIMS_TEST = ("tests/integration/test_scientific_assessment_workflows.py"
               "::test_persisted_documentary_assessments_preserve_conflict_and_review_scope")
REVIEWED_INTEGRATION = {
    "inventory_audit": (
        f"{ARTIFACT_TESTS}::test_audit_consumes_a_reviewed_reference_from_the_same_project",
        "Audited a fictional inventory against a reviewed, same-project observation run.",
    ),
    "inventory_coverage_planning": (
        f"{ARTIFACT_TESTS}::test_reviewed_replay_brief_binds_coverage_artifact_and_resumes",
        "Passed a plan from fictional coverage counts to a downstream capability.",
    ),
    "inventory_acquisition_brief": (
        f"{ARTIFACT_TESTS}::test_reviewed_replay_brief_binds_coverage_artifact_and_resumes",
        "Used a bounded fictional replay provider, resumed the workflow, and reviewed and exported its brief.",
    ),
    "boundary_release_comparison": (
        f"{ARTIFACT_TESTS}::test_boundary_and_feasibility_produce_distinct_reviewable_deliverables",
        "Produced reviewable outputs from synthetic bounded vector releases.",
    ),
    "evidence_feasibility_assessment": (
        f"{ARTIFACT_TESTS}::test_boundary_and_feasibility_produce_distinct_reviewable_deliverables",
        "Produced a reviewable feasibility report from fictional dated evidence and an explicit policy.",
    ),
    "dataset_profiling": (DATASET_WORKFLOW_TEST, "Profiled acquired samples in two different quantity and schema contexts."),
    "dataset_access_assessment": (DATASET_WORKFLOW_TEST, "Verified replay access and preserved exact sample bytes through export."),
    "dataset_semantic_assessment": (DATASET_WORKFLOW_TEST, "Validated a structured injected interpretation against a supplied dictionary."),
    "schema_mapping": (DATASET_WORKFLOW_TEST, "Preserved a tentative documented correspondence for review."),
    "dataset_harmonization": (DATASET_WORKFLOW_TEST, "Staged distinct approved unit conversions in two synthetic contexts."),
    "dataset_integration": (f"{ARTIFACT_TESTS}::test_dataset_join_preserves_competing_and_unmatched_values",
                            "Flagged competing measurements, duplicate keys, and unmatched rows."),
    "dataset_comparison": (DATASET_ASSESSMENT_TEST, "Compared two local dataset snapshots with explicit record correspondence."),
    "fitness_for_use_assessment": (DATASET_ASSESSMENT_TEST, "Kept sample completeness and scientific judgment unresolved."),
    "scientific_aggregation": (DATASET_ASSESSMENT_TEST,
                               "Published a mean and an abstention as a composable dataset with exact values and operands."),
    "source_relationship_assessment": (CLAIMS_TEST, "Preserved typed documentary relationships and reviewed evidence references."),
    "claim_reconciliation": (CLAIMS_TEST, "Preserved conflicting values across pause, resume, review and export."),
    "document_structure_assessment": (METHODS_TEST, "Routed a local scientific note through the registered document adapter."),
    "parquet_export": (f"{ARTIFACT_TESTS}::test_related_parquet_deliverables_preserve_separate_scope_and_review",
                       "Published and reopened a separate typed table, preserving unresolved scope and review."),
    "geoparquet_export": (f"{ARTIFACT_TESTS}::test_related_parquet_deliverables_preserve_separate_scope_and_review",
                          "Published and reopened a CRS84 layer with WKB geometries, feature IDs and lineage."),
    "geographic_dataset_construction": (RELATED_PRODUCTS_TEST,
                                        "Constructed CRS84 features from coordinates and WKT while preserving string IDs."),
    "geographic_reference_resolution": (GEOGRAPHIC_REFERENCE_TEST,
                                        "Matched supplied geographic reporting units and retained unresolved related rows."),
    "geographic_reference_preparation": (
        "tests/integration/test_geographic_reference_preparation.py",
        "Qualified publisher GeoJSON against an acquisition receipt and preserved exact reference identifiers.",
    ),
    "scientific_record_assembly": (RECORD_ASSEMBLY_TEST,
                                   "Assembled scoped observation views, retained field evidence, and reviewed a table and map."),
    "artifact_readback": (RELATED_PRODUCTS_TEST,
                          "Read related Parquet and GeoParquet graph outputs and reported matched and unresolved links."),
    "vector_spatial_analysis": (METHODS_TEST, "Verified a point correspondence, missing geometry, and an unmatched feature."),
    "raster_spatial_analysis": (METHODS_TEST, "Verified same-CRS point sampling and ASCII-grid artifact round trip."),
    "sampling_design": (METHODS_TEST, "Reproduced a seeded stratified sample for the same input frame."),
    "uncertainty_propagation": (METHODS_TEST, "Computed exact interval division and abstained for a denominator containing zero."),
}
REVIEWED_STANDALONE = {
    "scientific_record_assembly": {
        "level": "deterministic_standalone",
        "reference": ("tests/integration/test_scientific_record_assembly.py"
                      "::test_assembly_preserves_field_lineage_and_resolves_only_exact_scientific_groups"),
        "observation": "Separated dates and aggregation scopes, preserved alternative evidence, and flagged ineligible rows.",
    },
    "dataset_profiling": {
        "level": "deterministic_standalone",
        "reference": "tests/application/test_dataset_profiling.py::test_profile_operator_serializes_the_same_result_without_source_path",
        "observation": "The bounded profiling operator produced matching local output without exposing the source path.",
    },
    "structured_table_extraction": {
        "level": "deterministic_standalone", "reference": "tests/evidence/test_document_workflow_adapters.py",
        "observation": "Extracted sparse workbook cells and a ruled PDF candidate with source positions.",
    },
}
ROADMAP = {
    "II": {
        "dataset_profiling": "Profile source structure and observed field values.",
        "dataset_access_assessment": "Assess dataset access and use conditions.",
        "dataset_semantic_assessment": "Describe quantities, coverage, and scope for a scientific use.",
        "schema_mapping": "Record a reviewed mapping between source and target fields.",
        "dataset_harmonization": "Apply reviewed mappings, unit conversions, and normalization rules.",
        "dataset_integration": "Integrate harmonized datasets with explicit keys and cardinality checks.",
    },
    "III": {
        "dataset_comparison": "Compare records across scientific releases.",
        "source_relationship_assessment": "Trace repeated, revised, and related sources.",
        "claim_reconciliation": "Preserve and assess conflicting claims and their evidence.",
        "scientific_aggregation": "Apply explicit aggregation rules with supporting lineage.",
        "fitness_for_use_assessment": "Assess fitness for a specified use against reviewable criteria.",
    },
    "IV": {
        "document_structure_assessment": "Route different document forms to matching evidence tools.",
        "structured_table_extraction": "Extract structured tables with evidence locations.",
        "vector_spatial_analysis": "Run bounded vector analyses through typed artifacts.",
        "raster_spatial_analysis": "Run bounded raster analyses through typed artifacts.",
        "sampling_design": "Apply an explicit sampling design and retain its limitations.",
        "uncertainty_propagation": "Propagate or characterize uncertainty with explicit assumptions.",
        "visual_evidence_extraction": "Use an approved multimodal route for visual evidence.",
    },
    "V": {
        "geographic_dataset_construction": "Construct reviewable vector features from declared source fields.",
        "artifact_readback": "Validate declared structure and relationships across published products.",
    },
    "VI": {
        "scientific_record_assembly": "Assemble evidenced fields under explicit scientific correspondence policies.",
    },
    "VII": {
        "geographic_reference_resolution": "Ground reported references in a supplied, scoped polygon reference release.",
    },
    "VIII": {
        "geographic_reference_preparation": "Qualify bounded polygon references from acquired publisher bytes.",
    },
}

LIMITATIONS = {
    "dataset_profiling": ["Bounded local files and samples. No GeoPackage or unbounded scan."],
    "dataset_access_assessment": ["Requires an approved explicit endpoint and a bounded sample."],
    "dataset_semantic_assessment": ["Proposal only. Explicit bounded-context transfer and scientific review required."],
    "schema_mapping": ["Exact names and documented matching definitions give tentative candidates."],
    "dataset_harmonization": ["Explicit tabular policy required. Filter predicates are typed scalar equalities."],
    "dataset_integration": ["Exact-key one-to-one or many-to-one left joins and bounded append."],
    "source_relationship_assessment": ["Uses declared links and citations. Source independence remains unverified."],
    "claim_reconciliation": ["Reports compatible scope and competing claims; does not change the existing observation store."],
    "structured_table_extraction": ["Sparse XLS/XLSX cells and heuristic ruled text-PDF candidates. Headers, units, and footnotes require scientific review."],
    "document_structure_assessment": ["Scans are routed to an OCR-needed finding. OCR execution requires a separate installed provider."],
    "raster_spatial_analysis": ["Bounded ASCII grids only. No reprojection, TIFF, clipping, or zonal statistics."],
    "vector_spatial_analysis": ["Polygon intersection and point membership in supported projected CRS."],
    "sampling_design": ["Probability statements concern the declared supplied frame."],
    "uncertainty_propagation": ["Two-operand exact intervals. No probabilistic or covariance models."],
    "geographic_dataset_construction": ["Bounded two-dimensional CRS84 only. Explicit source fields and any feature identifier required."],
    "scientific_record_assembly": [
        "Exact declared identifiers, scope, and compatible measurement metadata. Scientific correspondence requires review.",
        "Uses supplied observation and evidence references. Unresolved conflicts and missing associations remain visible.",
    ],
    "geographic_reference_resolution": [
        "Supplied CRS84 polygons and declared reference authority, grain and validity. Exact identifiers or scoped normalized names.",
        "Ambiguity, unknown periods and invalid geometry remain visible. Measurement attribution and geographic disclosure require separate review.",
    ],
    "geographic_reference_preparation": [
        "Bounded valid CRS84 Polygon and MultiPolygon features. Source authority and an expected identifier roster are declared explicitly.",
        "Preparation preserves reference scope. Scientific attribution requires separate review.",
    ],
    "artifact_readback": ["Structural verification of one or two WKB GeoParquet or Parquet products. Scientific approval is separate."],
}

FAMILIES = {
    "I": "scientific_artifact_adapters", "II": "dataset_intelligence",
    "III": "scientific_synthesis_and_assessment", "IV": "extended_scientific_operators",
    "V": "compositional_scientific_products", "VI": "operational_scientific_records",
    "VII": "geographic_grounding", "VIII": "acquired_geographic_references",
}
REHEARSALS = (
    {
        "record": "runs/capability-expansion-20261203T131646Z-597da62e/provenance.json",
        "output_scope": "Fictional two-operation coverage planning and acquisition brief proposal.",
        "proposed_capabilities": ["inventory_coverage_planning", "inventory_acquisition_brief"],
        "formulation_result": "unresolved",
        "preview_compiled": False,
        "offline_diagnosis": "runs/capability-expansion-20261203T131646Z-597da62e/offline-diagnosis.json",
        "diagnostic": (
            "Codex returned a structured response with a launch authorization question and four bindings that used "
            "capability port or artifact type names where the workflow required different names."
        ),
        "reasoning_usage": {"input_tokens": 13_371, "cached_input_tokens": 0, "output_tokens": 642},
        "elapsed_seconds": 15.063,
        "elapsed_measurement": "monotonic_clock",
    },
    {
        "record": "runs/capability-expansion-20261203T131932Z-e040f10e/provenance.json",
        "output_scope": "Fictional single-operation coverage plan with a worked binding example in the prompt.",
        "proposed_capabilities": ["inventory_coverage_planning"],
        "formulation_result": "draft_validated",
        "preview_compiled": True,
        "offline_execution": "runs/capability-expansion-20261203T131932Z-e040f10e/offline-execution/provenance.json",
        "diagnostic": "The proposal passed validation and compiled to artifact input binding, gap ranking, and human review.",
        "draft_package_sha256": "6fd0654fb269dd49079b17ba870ae10c8c18c21faa8f1fb2234e3bdb30f1810b",
        "reasoning_usage": {"input_tokens": 13_589, "cached_input_tokens": 0, "output_tokens": 138},
        "elapsed_seconds": 5.414,
        "elapsed_measurement": "estimated_from_log_timestamps",
    },
)


def inventory() -> dict[str, object]:
    definitions = default_capability_registry().definitions()
    registry_ids = {item.capability_id for item in definitions}
    if missing := REVIEWED_INTEGRATION.keys() - registry_ids:
        raise ValueError(f"Reviewed capabilities absent from the registry: {', '.join(sorted(missing))}")
    phases = {capability_id: phase for phase, entries in ROADMAP.items() for capability_id in entries}
    capabilities = []
    for definition in definitions:
        capability_id = definition.capability_id
        entry = definition.model_dump(mode="json", include={
            "capability_id", "purpose", "version", "status", "supported_operations", "execution_modes",
            "requires_provider", "requires_reasoning", "review_required", "limitations", "validation_requirements",
            "verification_status", "dependencies",
        })
        phase = phases.get(capability_id, "I" if capability_id in REVIEWED_INTEGRATION else None)
        entry["capability_family"] = FAMILIES[phase] if phase else "observation_collection"
        entry["integration_status"] = "artifact_graph" if definition.artifact_outputs else "legacy_registry"
        entry["limitations"].extend(LIMITATIONS.get(capability_id, ()))
        if definition.requires_reasoning:
            entry["dependencies"].append("explicitly authorized reasoning backend")
        if definition.requires_provider:
            entry["dependencies"].append("explicitly authorized acquisition provider")
        if definition.artifact_outputs:
            entry["artifact_contract"] = {
                "inputs": definition.artifact_inputs,
                "optional_inputs": definition.optional_artifact_inputs,
                "outputs": definition.artifact_outputs,
                "configuration_schema": definition.configuration_parameters,
            }
        evidence = []
        if reviewed := REVIEWED_INTEGRATION.get(capability_id):
            reference, observation = reviewed
            injected_reasoning = reference in {DATASET_WORKFLOW_TEST, RECORD_ASSEMBLY_TEST}
            level = "injected_reasoning_integration" if injected_reasoning else "deterministic_integration"
            evidence.append({
                "level": level, "reference": reference, "observation": observation,
            })
        if phase:
            entry["expansion_phase"] = phase
        if standalone := REVIEWED_STANDALONE.get(capability_id):
            evidence.append(standalone)
        if evidence:
            entry["verification_evidence"] = evidence
            entry["verification_status"] = evidence[0]["level"]
        capabilities.append(entry)
    return {
        "schema_version": "1.0",
        "registry_source": "src/hikari/core/capability_registry.py",
        "regenerate_command": "uv run python scripts/capability_inventory.py",
        "expansion_plan": "docs/capability_expansion.md",
        "historical_verification_ledgers": ["docs/phase_iii_completion_ledger.json", "docs/phase_iv_completion_ledger.json"],
        "interpretation": {
            "status": "Implementation availability reported by the current registry.",
            "verification_status": "The registry's own qualification, when recorded.",
            "deterministic_integration": "An exercised local path using developer-authored fictional fixtures.",
            "injected_reasoning_integration": "An exercised local path using synthetic replay and a controlled model response.",
            "deterministic_standalone": "An exercised capability using developer-authored local fixtures independently of workflow orchestration.",
            "actual_reasoning_rehearsal": "A real backend request against fictional task metadata. These tasks differ in complexity.",
            "independent_scientific_adjudication": "Independent scientific adjudication has not been performed for these expansion checks.",
        },
        "capabilities": capabilities,
        "planned_capabilities": [
            {
                "capability_id": capability_id, "expansion_phase": phase, "status": "planned", "purpose": purpose,
                **({"verification_evidence": [REVIEWED_STANDALONE[capability_id]]} if capability_id in REVIEWED_STANDALONE else {}),
            }
            for phase, entries in ROADMAP.items() for capability_id, purpose in sorted(entries.items())
            if capability_id not in registry_ids
        ],
        "formulation_rehearsals": [
            {
                "level": "actual_reasoning_rehearsal",
                "backend": "Codex CLI 0.147.0",
                "model": "Codex CLI default, unpinned",
                "reasoning_dispatches": 1,
                "tool_budget": 0,
                "acquisition_dispatches": 0,
                "execution_performed": False,
                "record_type": "ignored_local_run",
                **rehearsal,
            }
            for rehearsal in REHEARSALS
        ],
        "offline_execution_followups": [{
            "record": "runs/capability-expansion-20261203T131932Z-e040f10e/offline-execution/provenance.json",
            "level": "deterministic_integration",
            "capability_id": "inventory_coverage_planning",
            "generated_package_used_without_edits": True,
            "approval_scope": "bounded offline pilot",
            "fixture_rows": 7,
            "expected_and_observed_ranked_shortfalls": [12, 7, 6, 4],
            "remaining_gap_count": 1,
            "already_at_target_count": 1,
            "excluded_empty_area_count": 1,
            "workflow_completed": True,
            "export_after_review": True,
            "reasoning_dispatches": 0,
            "acquisition_dispatches": 0,
        }],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the checked-in inventory is up to date")
    args = parser.parse_args(argv)
    generated = json.dumps(inventory(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.check:
        if not DESTINATION.is_file() or DESTINATION.read_text(encoding="utf-8") != generated:
            parser.exit(1, "Capability inventory is out of date. Run uv run python scripts/capability_inventory.py.\n")
        print(f"Verified {DESTINATION.relative_to(ROOT).as_posix()}")
    else:
        DESTINATION.write_text(generated, encoding="utf-8", newline="\n")
        print(f"Wrote {DESTINATION.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

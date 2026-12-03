"""Inspectable catalog of generalized capability contracts and status."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from hikari.core.capabilities import (
    EXPERIMENTAL_CAPABILITIES,
    IMPLEMENTED_CAPABILITIES,
    KNOWN_CAPABILITIES,
)
from hikari.core.contracts import IDENTIFIER_PATTERN


class CapabilityModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CapabilityStatus(str, Enum):
    IMPLEMENTED = "implemented"
    EXPERIMENTAL = "experimental"
    PROPOSED = "proposed"
    UNAVAILABLE = "unavailable"
    OPERATOR_ONLY = "operator_only"


class CapabilityDefinition(CapabilityModel):
    capability_id: str = Field(pattern=IDENTIFIER_PATTERN)
    purpose: str = Field(min_length=1)
    supported_operations: tuple[str, ...] = ()
    input_contract: dict[str, Any] = Field(default_factory=dict)
    output_contract: dict[str, Any] = Field(default_factory=dict)
    configuration_parameters: dict[str, Any] = Field(default_factory=dict)
    dependencies: tuple[str, ...] = ()
    available_tools: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    status: CapabilityStatus
    validation_requirements: tuple[str, ...] = ()


class CapabilityGapDefinition(CapabilityModel):
    capability_id: str = Field(pattern=IDENTIFIER_PATTERN)
    known_capability: bool
    current_status: CapabilityStatus
    reason: str


class CapabilityRegistry:
    def __init__(self, definitions: list[CapabilityDefinition]) -> None:
        identifiers = [definition.capability_id for definition in definitions]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("capability identifiers must be unique")
        self._definitions = {
            definition.capability_id: definition for definition in definitions
        }

    def get(self, capability_id: str) -> CapabilityDefinition:
        try:
            return self._definitions[capability_id]
        except KeyError as exc:
            raise KeyError(f"unknown capability: {capability_id}") from exc

    def definitions(self) -> tuple[CapabilityDefinition, ...]:
        return tuple(self._definitions[key] for key in sorted(self._definitions))

    def gaps_for(self, required: list[str] | tuple[str, ...]) -> tuple[CapabilityGapDefinition, ...]:
        gaps: list[CapabilityGapDefinition] = []
        for capability_id in required:
            definition = self._definitions.get(capability_id)
            if definition is None:
                gaps.append(
                    CapabilityGapDefinition(
                        capability_id=capability_id,
                        known_capability=False,
                        current_status=CapabilityStatus.UNAVAILABLE,
                        reason="No generalized capability is registered for this requirement.",
                    )
                )
            elif definition.status is not CapabilityStatus.IMPLEMENTED:
                gaps.append(
                    CapabilityGapDefinition(
                        capability_id=capability_id,
                        known_capability=True,
                        current_status=definition.status,
                        reason=(
                            f"Capability is registered as {definition.status.value}, "
                            "not implemented."
                        ),
                    )
                )
        return tuple(gaps)


_PURPOSES = {
    "task_planning": "Decompose bounded scientific objectives into explicit tasks.",
    "information_discovery": "Develop and refine project-guided source discovery strategies.",
    "information_acquisition": "Acquire and preserve source artifacts through approved providers.",
    "document_parsing": "Parse bounded scientific documents and tables into located evidence fragments.",
    "document_layout_extraction": "Extract positioned PDF text and heuristic candidate tables.",
    "document_ocr": "Create an auditable derived text layer for image-only PDFs through an optional provider.",
    "language_identification": "Identify the language of scientific evidence without changing its content.",
    "evidence_translation": "Translate evidence through explicit providers while retaining original provenance.",
    "evidence_extraction": "Produce structured candidate observations from supplied evidence.",
    "deterministic_transformation": "Apply trusted deterministic normalization and computation.",
    "evidence_synthesis": "Combine supported observations while retaining dependencies.",
    "entity_resolution": "Resolve entity identity without unsupported conflation.",
    "spatial_resolution": "Associate observations with geographic context and uncertainty.",
    "geocoding": "Generate reviewable place and coordinate candidates through an authorized provider.",
    "spatial_coverage_planning": (
        "Measure deterministic vector coverage and rank bounded geographic gaps."
    ),
    "scientific_validation": "Assess semantic evidence support and project scientific policy.",
    "coverage_assessment": "Identify collection gaps against project objectives.",
}

_OPERATIONS = {
    "task_planning": ("compile_workflow", "bind_task_variables"),
    "information_discovery": ("plan_queries", "scout_local_terminology", "rank_sources", "track_search_attempts", "table_as_search"),
    "information_acquisition": ("local", "replay", "live", "direct_retrieve"),
    "document_parsing": (
        "parse_text",
        "parse_html",
        "parse_json",
        "parse_delimited_text",
        "parse_spreadsheet",
        "parse_pdf_text",
    ),
    "document_layout_extraction": ("extract_positioned_text", "extract_candidate_tables"),
    "document_ocr": ("diagnose", "ocr_image_only_pdf"),
    "language_identification": ("identify", "identify_spans"),
    "evidence_translation": ("translate", "validate_preservation"),
    "evidence_extraction": ("bounded_structured_extraction",),
    "deterministic_transformation": ("transform", "derive"),
    "evidence_synthesis": ("multi_observation_derivation",),
    "entity_resolution": ("exact", "normalized", "candidate_similarity"),
    "spatial_resolution": ("validate_coordinates", "point_in_polygon"),
    "geocoding": (
        "forward_geocode",
        "reverse_geocode",
        "rank_candidates",
        "cache_lookup",
        "assess_location",
        "provider_fallback",
    ),
    "spatial_coverage_planning": (
        "generate_cells",
        "assign_observations",
        "measure_coverage",
        "rank_spatial_gaps",
    ),
    "scientific_validation": ("technical", "verify_quote", "semantic", "abstain"),
    "coverage_assessment": ("assess", "assess_entity_readiness", "target_follow_up"),
}

_LIMITATIONS = {
    "information_acquisition": (
        "Live acquisition requires explicit provider authorization and budget.",
    ),
    "document_parsing": (
        "Workbook formulas and macros are never executed; cached formula semantics may be incomplete.",
        "Undeclared legacy text encodings are rejected rather than guessed.",
    ),
    "document_layout_extraction": (
        "Candidate PDF tables are heuristic and require review; scanned documents require OCR.",
    ),
    "document_ocr": (
        "OCR is optional and requires separately installed OCRmyPDF and Tesseract dependencies.",
        "OCR output is a derived artifact and never replaces the original source.",
    ),
    "spatial_resolution": (
        "The initial deterministic implementation supports controlled WGS84 fixtures.",
    ),
    "geocoding": (
        "Live lookup requires explicit external-transfer authorization, an identifying User-Agent, and a bounded request budget.",
        "Provider results are derived candidates requiring review, not authoritative scientific coordinates.",
    ),
    "spatial_coverage_planning": (
        "Vector square-grid coverage only; raster, terrain, routing, and geocoding are unsupported.",
        "Antimeridian-crossing and unsupported polar study areas are rejected.",
        "Cell coverage is a sampling criterion and does not establish representativeness.",
    ),
    "scientific_validation": (
        "Automated validation produces draft decisions and never authoritative approval.",
    ),
}

_OPERATOR_CAPABILITIES = {
    "inventory_audit": ("Compare inventory fields against accepted observations", "inventory audit"),
    "inventory_coverage_planning": ("Prioritize gaps using exported eligible and labeled counts", "inventory plan"),
    "inventory_acquisition_brief": ("Research one measured gap and preserve source and access records", "inventory brief"),
    "boundary_release_comparison": ("Compare two bounded WGS84 GeoJSON releases and stage a crosswalk", "inventory boundaries"),
    "evidence_feasibility_assessment": ("Assess explicit methodological prerequisites against dated evidence", "inventory feasibility"),
}


def default_capability_registry() -> CapabilityRegistry:
    definitions = []
    for capability_id in sorted(KNOWN_CAPABILITIES):
        implemented = capability_id in IMPLEMENTED_CAPABILITIES
        experimental = capability_id in EXPERIMENTAL_CAPABILITIES
        definitions.append(
            CapabilityDefinition(
                capability_id=capability_id,
                purpose=_PURPOSES[capability_id],
                supported_operations=_OPERATIONS.get(capability_id, ()),
                status=(
                    CapabilityStatus.IMPLEMENTED
                    if implemented
                    else CapabilityStatus.EXPERIMENTAL
                    if experimental
                    else CapabilityStatus.PROPOSED
                ),
                limitations=(
                    _LIMITATIONS.get(capability_id, ())
                    if implemented or experimental
                    else ("No operational implementation is available.",)
                ),
                validation_requirements=(
                    "Validate typed input and output contracts.",
                    "Retain observable execution metadata.",
                ),
            )
        )
    definitions.extend(
        CapabilityDefinition(
            capability_id=capability_id, purpose=purpose, status=CapabilityStatus.OPERATOR_ONLY,
            supported_operations=(command,),
            limitations=("The operator can run this tool under its own validated input contract. The workflow compiler cannot invoke it.",),
            validation_requirements=("Preserve inputs and review resulting findings before scientific use.",),
        )
        for capability_id, (purpose, command) in _OPERATOR_CAPABILITIES.items()
    )
    return CapabilityRegistry(definitions)

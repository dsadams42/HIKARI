from __future__ import annotations

import json
from pathlib import Path

from hikari.adaptation.ledger import KnowledgeOrigin
from hikari.adaptation.single_pass import SinglePassAdapter
from hikari.backends.mock import MockReasoningBackend
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ReasoningRequest
from hikari.demonstrations.ingestion import ingest_collection
from hikari.initialization.formulation import ProjectFormulationService
from hikari.initialization.models import (
    ClarificationResponse,
    OnboardingMode,
    ProjectInitializationRequest,
)
from hikari.initialization.service import ProjectInitializationService
from hikari.projects.loader import package_digest
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.models import KnowledgeStatus


def _formulation() -> dict[str, object]:
    return {
        "project_summary": "Collect regional sensor dataset metadata.",
        "scientific_objectives": ["Inventory documented sensor datasets."],
        "target_entities": [{"entity_type": "sensor-dataset", "description": "A documented dataset."}],
        "attributes": [{"attribute_id": "dataset-name", "description": "Dataset name.", "json_type": "string", "unit": "", "required": True}],
        "task_variables": [{"variable_id": "region", "input_path": "region", "description": "Target region.", "data_type": "string", "required": True}],
        "conditional_requirements": [],
        "source_categories": ["institutional catalog"],
        "search_terminology": ["sensor dataset"],
        "evidence_requirements": ["Cite the catalog entry."],
        "transformation_proposals": [],
        "derivation_proposals": [],
        "validation_requirements": ["Verify public documentation exists."],
        "methodology_alternatives": [
            {"alternative_id": "public-only", "description": "Include only publicly accessible data.", "tradeoffs": ["Excludes documented restricted data."]},
            {"alternative_id": "documented-all", "description": "Include documented datasets regardless of access.", "tradeoffs": ["Requires an access-status field."]},
        ],
        "clarification_questions": [{
            "question_id": "clarify-access-scope",
            "unresolved_requirement": "Dataset access scope is undefined.",
            "question": "Should restricted but documented datasets be included?",
            "why_it_matters": "The choice changes inventory completeness and interpretation.",
            "interpretations": [
                {
                    "scientific_interpretation": "public only",
                    "downstream_consequence": "measures accessible inventory",
                },
                {
                    "scientific_interpretation": "all documented",
                    "downstream_consequence": "measures documented inventory",
                },
            ],
            "required_before_safe_execution": True,
            "conservative_provisional_policy": "Collect public datasets only.",
            "priority": 90,
        }],
        "required_capabilities": ["information_discovery", "information_acquisition", "evidence_extraction", "scientific_validation", "coverage_assessment"],
        "additional_capability_requirements": [],
    }


def _write_demonstrations(root: Path) -> None:
    for index, region in enumerate(("north", "south"), start=1):
        folder = root / f"example_{index:03d}"
        folder.mkdir(parents=True)
        (folder / "input.json").write_text(json.dumps({"objective": "Inventory sensor datasets", "region": region}), encoding="utf-8")
        (folder / "output.csv").write_text("dataset_name,region,source_url\nSynthetic Sensors," + region + ",https://example.test/catalog\n", encoding="utf-8")


def _adaptation(demo_ids: list[str]) -> dict[str, object]:
    return {
        "project_summary": "Historical sensor dataset inventory.",
        "scientific_objective": "Inventory documented sensor datasets.",
        "entity_types": ["sensor-dataset"],
        "attribute_definitions": [{"name": "dataset_name", "description": "Documented dataset name."}],
        "knowledge_assertions": [{
            "description": "Every record retains a source URL.",
            "category": "evidence",
            "origin": "cross_demonstration_abstraction",
            "status": "supported_by_demonstrations",
            "supporting_demonstration_ids": demo_ids,
            "supporting_input_paths": [],
            "alternative_interpretations": [],
        }],
        "task_variables": [{"input_path": "region", "description": "Target region.", "data_type": "string"}],
        "conditional_requirements": [],
        "unresolved_requirements": [],
        "required_capabilities": ["evidence_extraction", "scientific_validation"],
        "additional_capability_gaps": [],
    }


def test_clarification_creates_immutable_child_package_and_confirmed_assertion(
    tmp_path: Path,
) -> None:
    formulation = ProjectFormulationService(
        MockReasoningBackend(_formulation()), default_capability_registry()
    )
    service = ProjectInitializationService(formulation_service=formulation)
    initial = service.initialize(
        ProjectInitializationRequest(
            project_id="sensor-inventory",
            project_name="Sensor inventory",
            mode=OnboardingMode.OBJECTIVE_DRIVEN,
            objective="Inventory regional sensor datasets.",
        )
    )
    parent_digest = package_digest(initial.package)

    revised = service.revise_with_clarifications(
        initial,
        (
            ClarificationResponse(
                question_id="clarify-access-scope",
                response="Include all documented datasets and record access status.",
                responder_id="scientist-1",
            ),
        ),
    )

    assert initial.package.package_version == "0.1.0-provisional"
    assert revised.package.package_version == "0.1.1-provisional"
    assert revised.parent_package_digest == parent_digest
    assert initial.package.unresolved
    assert revised.package.unresolved == ()
    confirmed = revised.ledger.assertions[-1]
    assert confirmed.origin is KnowledgeOrigin.EXPLICIT_USER_REQUIREMENT
    assert confirmed.status is KnowledgeStatus.HUMAN_CONFIRMED
    assert confirmed.authoritative is True
    lifecycle = PackageLifecycleRegistry(Database(tmp_path / "lifecycle.sqlite3"))
    lifecycle.register(initial.package)
    child = lifecycle.register(
        revised.package, parent_digest=revised.parent_package_digest
    )
    assert child.parent_digest == parent_digest


def test_hybrid_initialization_retains_objective_and_demonstration_knowledge(
    tmp_path: Path,
) -> None:
    source = tmp_path / "demonstrations"
    _write_demonstrations(source)
    collection = ingest_collection(source, tmp_path / "ingested", project_id="sensor-inventory")

    def backend(request: ReasoningRequest) -> dict[str, object]:
        if request.request_id.startswith("formulation-"):
            return _formulation() | {
                "research_policies": {
                    "rationale": "Try an institutional catalog for discovery.",
                    "search_probe_policy": {"query_templates": ["{terminology} catalog"]},
                },
            }
        demo_ids = [item.demonstration_id for item in collection.demonstrations]
        return _adaptation(demo_ids) | {
            "research_policies": {
                "rationale": "Verify the dataset name in a cited passage.",
                "supporting_demonstration_ids": demo_ids,
                "quote_requirements": [{"attribute_id": "dataset_name"}],
                "entity_evidence_alternatives": [["dataset_name", "source_url"]],
            },
        }

    reasoning = MockReasoningBackend(backend)
    service = ProjectInitializationService(
        formulation_service=ProjectFormulationService(reasoning, default_capability_registry()),
        demonstration_adapter=SinglePassAdapter(reasoning, default_capability_registry()),
    )
    outcome = service.initialize(
        ProjectInitializationRequest(
            project_id="sensor-inventory",
            project_name="Sensor inventory",
            mode=OnboardingMode.HYBRID,
            objective="Inventory regional sensor datasets.",
            demonstration_collection_id=collection.collection_id,
        ),
        collection=collection,
    )

    origins = {item.origin for item in outcome.ledger.assertions}
    assert KnowledgeOrigin.EXPLICIT_SCIENTIFIC_OBJECTIVE in origins
    assert KnowledgeOrigin.CROSS_DEMONSTRATION_ABSTRACTION in origins
    assert outcome.package.demonstration_ids == tuple(
        item.demonstration_id for item in collection.demonstrations
    )
    assert outcome.package.extensions["initialization"]["mode"] == "hybrid"
    assert outcome.package.output_schema["properties"]["dataset_name"] == {"type": "string"}
    assert outcome.package.search_probe_policy.query_templates == ("{terminology} catalog",)
    assert outcome.package.validation_policy.quote_requirements[0].attribute_id == "dataset_name"
    assert outcome.package.coverage_objective.entity_evidence_alternatives == (
        ("dataset_name", "source_url"),
    )
    assert len([item for item in outcome.ledger.assertions if item.category == "research-policy"]) == 2

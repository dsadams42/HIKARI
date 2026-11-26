from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import AgentDefinition
from hikari.coverage.models import CoverageObjective
from hikari.projects.models import KnowledgeRule, KnowledgeStatus, ProjectPackage
from hikari.validation.models import ScientificValidationPolicy
from hikari.workflow.models import WorkflowState


@pytest.mark.skipif(
    os.environ.get("HIKARI_RUN_LIVE_PHASE_III") != "1",
    reason="live Codex Phase III scientific execution is opt-in",
)
def test_live_codex_extracts_supported_synthetic_observation(
    tmp_path: Path,
) -> None:
    executable = shutil.which("codex")
    if executable is None:
        pytest.skip("Codex CLI is not on PATH")
    package = ProjectPackage(
        package_version="0.3.0",
        project_id="live-synthetic-monitoring",
        name="Live Synthetic Monitoring",
        objective="Extract a cited synthetic nitrogen observation.",
        required_capabilities=(
            "evidence_extraction",
            "scientific_validation",
            "coverage_assessment",
        ),
        ontology={
            "entity_types": ["monitoring-station"],
            "attributes": ["nitrogen"],
        },
        output_schema={
            "type": "object",
            "properties": {
                "entity_id": {"type": "string"},
                "nitrogen": {"type": "number"},
            },
            "required": ["entity_id", "nitrogen"],
            "additionalProperties": False,
        },
        knowledge_rules=(
            KnowledgeRule(
                rule_id="nitrogen-field",
                category="semantic",
                statement=(
                    "Use entity_id station-s-1 and attribute_id nitrogen for the "
                    "explicitly reported concentration; retain its reported unit."
                ),
                status=KnowledgeStatus.EXPLICITLY_PROVIDED,
            ),
        ),
        agents=(
            AgentDefinition(
                agent_id="live-extractor",
                purpose="Extract the supplied synthetic measurement.",
                instructions="Cite only a supplied evidence fragment.",
                capabilities=("evidence_extraction",),
                completion_criteria=("Return one cited observation.",),
            ),
        ),
        workflow={
            "steps": [
                "evidence_extraction",
                "scientific_validation",
                "coverage_assessment",
                "human_review",
            ]
        },
        validation_policy=ScientificValidationPolicy(
            policy_id="live-synthetic-policy",
            version="1.0.0",
            semantic_validation_required=False,
        ),
        coverage_objective=CoverageObjective(
            required_entities=("station-s-1",),
            required_attributes=("nitrogen",),
        ),
        demonstration_ids=("synthetic-demo-1", "synthetic-demo-2"),
    )
    backend = CodexCliBackend(
        CodexCliConfig(
            executable=executable,
            scratch_root=tmp_path / "codex-scratch",
            timeout_seconds=180,
            external_transfer_authorized=True,
        )
    )
    app = ResearchApplication(tmp_path / "workspace", extraction_backend=backend, allow_unregistered_experimental=True)

    execution = app.execute_local(
        package,
        ScientificTask(
            task_id="live-synthetic-task",
            objective="Extract the reported nitrogen measurement.",
            parameters={},
        ),
        (
            EvidenceInput(
                source_uri="synthetic://live/nitrogen",
                media_type="text/plain",
                content=(
                    b"Synthetic station S-1 explicitly reported nitrogen "
                    b"concentration 4.0 milligrams per liter."
                ),
            ),
        ),
        run_id="live-phase-three-run",
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    assert execution.workflow.state is WorkflowState.REQUIRES_HUMAN_INPUT
    observation = app.observations()[0]
    assert observation.entity_id == "station-s-1"
    assert observation.attribute_id == "nitrogen"
    assert observation.value == 4.0
    assert observation.evidence_fragment_ids
    coverage = execution.workflow.operations["coverage-assessment"].output
    assert coverage is not None
    assert coverage["coverage_report"]["satisfied"] is True

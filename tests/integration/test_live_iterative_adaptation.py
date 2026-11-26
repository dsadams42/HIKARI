from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from hikari.adaptation.diagnosis import FailureCategory, FailureEvidence
from hikari.adaptation.iterative import (
    CandidateDecision,
    DevelopmentEvaluation,
    IterativeAdaptationLimits,
    IterativePackageAdapter,
    SelectionCriteria,
)
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.demonstrations.models import DatasetPartition
from hikari.evaluation.metrics import EvaluationMetrics
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.models import KnowledgeRule, KnowledgeStatus, ProjectPackage


@pytest.mark.skipif(
    os.environ.get("HIKARI_RUN_LIVE_ITERATIVE_ADAPTATION") != "1",
    reason="live Codex iterative adaptation is opt-in",
)
def test_live_codex_proposes_a_bounded_project_package_revision(tmp_path: Path) -> None:
    executable = shutil.which("codex")
    if executable is None:
        pytest.skip("Codex CLI is not on PATH")
    package = ProjectPackage(
        package_version="0.1.0",
        project_id="live-iterative-synthetic",
        name="Live Iterative Synthetic",
        objective="Extract qualified synthetic measurements.",
        required_capabilities=("evidence_extraction",),
        ontology={"entity_types": ["station"], "attributes": ["value"]},
        output_schema={"type": "object", "properties": {"value": {"type": "number"}}, "required": ["value"]},
        knowledge_rules=(
            KnowledgeRule(
                rule_id="direct-value",
                category="extraction",
                statement="Extract the reported value.",
                status=KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
                supporting_demonstration_ids=("demo-live",),
            ),
        ),
        agents=(
            {
                "agent_id": "extractor",
                "purpose": "Extract values",
                "instructions": "Use supplied evidence only.",
                "capabilities": ["evidence_extraction"],
                "completion_criteria": ["Return a draft value."],
            },
        ),
    )
    registry = PackageLifecycleRegistry(Database(tmp_path / "packages.sqlite3"))
    digest = registry.register(package).package_digest
    registry.validate(digest, actor="test", rationale="Valid.")
    registry.mark_executable(digest, available_capabilities={"evidence_extraction"}, actor="test", rationale="Available.")
    registry.approve(digest, actor="scientist", rationale="Synthetic live test.")
    backend = CodexCliBackend(
        CodexCliConfig(
            executable=executable,
            scratch_root=tmp_path / "codex-scratch",
            timeout_seconds=180,
            external_transfer_authorized=True,
        )
    )

    def evaluate(candidate: ProjectPackage) -> DevelopmentEvaluation:
        correctness = 0.8 if candidate.package_version != "0.1.0" else 0.5
        return DevelopmentEvaluation(
            evaluation_id=f"development-{candidate.package_version}",
            partition=DatasetPartition.DEVELOPMENT,
            task_ids=("synthetic-development-task",),
            metrics=EvaluationMetrics(
                record_correctness=correctness,
                field_correctness=correctness,
                reference_coverage=1.0,
                correct_coverage=correctness,
                provenance_completeness=1.0,
                unsupported_observation_rate=0.0,
                appropriate_abstention=1.0,
                matched_records=1,
                reference_records=1,
                predicted_records=1,
                reasoning_calls=1,
                tool_calls=0,
                runtime_seconds=0.1,
            ),
            failures=(
                FailureEvidence(
                    failure_id="lost-qualifier",
                    category=FailureCategory.SCIENTIFIC_SEMANTICS,
                    summary="The current package does not preserve measurement qualifiers.",
                    task_ids=("synthetic-development-task",),
                ),
            ) if candidate.package_version == "0.1.0" else (),
        )

    result = IterativePackageAdapter(backend, registry).refine(
        initial_digest=digest,
        evaluate_development=evaluate,
        available_capabilities={"evidence_extraction"},
        limits=IterativeAdaptationLimits(max_iterations=1, max_candidates=1, max_reasoning_calls=1, max_runtime_seconds=180),
        criteria=SelectionCriteria(minimum_correct_coverage_improvement=0.05),
    )

    assert result.iterations[0].decision is CandidateDecision.ACCEPTED
    assert result.selected_digest != digest

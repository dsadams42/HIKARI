from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.evaluation.matching import MatchingConfig, match_records
from hikari.evaluation.metrics import EvaluationMetrics, calculate_metrics
from hikari.evaluation.reports import write_evaluation_report
from hikari.evaluation.treatments import (
    ExperimentTreatment,
    InitializationTreatment,
    TreatmentBudget,
    TreatmentOutput,
    TreatmentRunner,
    TreatmentSpec,
)


def test_initialization_treatments_are_orthogonal_to_execution_treatments() -> None:
    assert {item.value for item in InitializationTreatment} == {
        "o1_objective_only",
        "o2_objective_context",
        "o3_objective_context_exploration",
        "o4_objective_reviewed_pilots",
        "d1_demonstration_driven",
        "h1_hybrid",
    }
    assert not ({item.value for item in InitializationTreatment} & {item.value for item in ExperimentTreatment})


def test_record_matching_ignores_order_and_generated_ids_and_honors_tolerance() -> None:
    references = [
        {"reference_id": "ref-a", "station": "s-1", "date": "2026-01-01", "value": 10.0, "category": "ok"},
        {"reference_id": "ref-b", "station": "s-2", "date": "2026-01-01", "value": 20.0, "category": "ok"},
        {"reference_id": "ref-c", "station": "s-3", "date": "2026-01-01", "value": 30.0, "category": "review"},
    ]
    predictions = [
        {"runtime_id": "generated-999", "station": "s-2", "date": "2026-01-01", "value": 19.95, "category": "ok", "evidence_fragment_ids": ["f-2"]},
        {"runtime_id": "generated-111", "station": "s-1", "date": "2026-01-01", "value": 10.04, "category": "ok", "evidence_fragment_ids": ["f-1"]},
        {"runtime_id": "generated-extra", "station": "s-9", "date": "2026-01-01", "value": 99.0, "category": "bad"},
    ]

    result = match_records(
        predictions,
        references,
        MatchingConfig(
            key_fields=("station", "date"),
            evaluated_fields=("value", "category"),
            numerical_tolerances={"value": 0.1},
            ignored_fields=("reference_id", "runtime_id", "evidence_fragment_ids"),
        ),
    )

    assert [match.key for match in result.matches] == [
        ("s-1", "2026-01-01"),
        ("s-2", "2026-01-01"),
    ]
    assert all(match.record_correct for match in result.matches)
    assert result.unmatched_reference_indices == (2,)
    assert result.unmatched_prediction_indices == (2,)
    compared = match_records(
        [{"station": "s-1", "value": True}],
        [{"station": "s-1", "value": 1}],
        MatchingConfig(key_fields=("station",), evaluated_fields=("value",)),
    )
    assert not compared.matches[0].record_correct


def test_metrics_jointly_report_correctness_coverage_evidence_abstention_and_cost() -> None:
    references = [
        {"station": "s-1", "value": 10.0},
        {"station": "s-2", "value": 20.0},
        {"station": "s-3", "value": 30.0},
    ]
    predictions = [
        {"station": "s-1", "value": 10.0, "evidence_fragment_ids": ["f-1"], "supported": True},
        {"station": "s-2", "value": 25.0, "evidence_fragment_ids": [], "supported": False},
    ]
    matching = match_records(
        predictions,
        references,
        MatchingConfig(
            key_fields=("station",),
            evaluated_fields=("value",),
            numerical_tolerances={"value": 0.01},
        ),
    )

    metrics = calculate_metrics(
        matching,
        predictions=predictions,
        reference_count=len(references),
        exposed_fragment_ids={"f-1"},
        reference_evidence={0: {"f-1"}},
        expected_abstention_keys={("s-3",)},
        actual_abstention_keys={("s-3",)},
        reasoning_calls=3,
        tool_calls=2,
        runtime_seconds=1.25,
    )

    assert metrics.record_correctness == 0.5
    assert metrics.reference_coverage == pytest.approx(2 / 3)
    assert metrics.correct_coverage == pytest.approx(1 / 3)
    assert metrics.provenance_completeness == 0.5
    assert metrics.unsupported_observation_rate == 0.5
    assert metrics.appropriate_abstention == 1.0
    assert metrics.reasoning_calls == 3
    assert metrics.tool_calls == 2
    assert metrics.runtime_seconds == 1.25


def test_treatment_runner_exposes_only_protocol_allowed_context_and_writes_report(
    tmp_path: Path,
) -> None:
    runner = TreatmentRunner()
    seen: dict[str, dict[str, object]] = {}

    def executor(request: dict[str, object]) -> TreatmentOutput:
        serialized = json.dumps(request)
        assert "holdout-secret" not in serialized
        treatment = str(request["treatment"])
        seen[treatment] = request
        return TreatmentOutput(
            records=({"station": "s-1", "value": 10.0, "evidence_fragment_ids": ["f-1"], "supported": True},),
            abstention_keys=(),
            reasoning_calls=1,
            tool_calls=0,
            runtime_seconds=0.1,
        )

    common = {
        "task": {"region": "north"},
        "evidence": ({"fragment_id": "f-1", "content": "Synthetic value 10."},),
        "output_schema": {"type": "object"},
        "budget": TreatmentBudget(max_reasoning_calls=2, max_tool_calls=1),
    }
    specs = (
        TreatmentSpec(treatment=ExperimentTreatment.T1_SCHEMA_ONLY, **common),
        TreatmentSpec(
            treatment=ExperimentTreatment.T2_RAW_DEMONSTRATIONS,
            demonstrations=({"input": {"region": "south"}, "outputs": [{"value": 9.0}]},),
            **common,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T3_LEARNED_PACKAGE,
            project_package={"package_digest": "a" * 64, "kind": "learned"},
            **common,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE,
            project_package={"package_digest": "b" * 64, "kind": "benchmark-author-defined"},
            **common,
        ),
    )
    runs = tuple(runner.execute(spec, executor=executor) for spec in specs)

    assert "demonstrations" not in seen[ExperimentTreatment.T1_SCHEMA_ONLY.value]
    assert "project_package" not in seen[ExperimentTreatment.T2_RAW_DEMONSTRATIONS.value]
    assert "demonstrations" not in seen[ExperimentTreatment.T3_LEARNED_PACKAGE.value]
    assert seen[ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE.value]["project_package"] == {
        "package_digest": "b" * 64,
        "kind": "benchmark-author-defined",
    }
    assert all("reference_outputs" not in payload for payload in seen.values())

    metrics = EvaluationMetrics(
        record_correctness=1.0,
        field_correctness=1.0,
        reference_coverage=1.0,
        correct_coverage=1.0,
        provenance_completeness=1.0,
        unsupported_observation_rate=0.0,
        appropriate_abstention=None,
        matched_records=1,
        reference_records=1,
        predicted_records=1,
        reasoning_calls=1,
        tool_calls=0,
        runtime_seconds=0.1,
    )
    report = write_evaluation_report(
        tmp_path,
        experiment_id="synthetic-comparison",
        treatment_results={run.treatment: metrics for run in runs},
        package_associations={
            ExperimentTreatment.T3_LEARNED_PACKAGE: "a" * 64,
            ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE: "b" * 64,
        },
        partition="development",
        limitations=("Deterministic infrastructure exercise; not a learning result.",),
    )

    machine = json.loads(report.json_path.read_text(encoding="utf-8"))
    human = report.markdown_path.read_text(encoding="utf-8")
    assert set(machine["treatments"]) == {treatment.value for treatment in ExperimentTreatment}
    assert machine["partition"] == "development"
    assert "Deterministic infrastructure exercise" in human
    assert "T3 learned package" in human


def test_duplicate_matching_keys_are_rejected_instead_of_arbitrarily_paired() -> None:
    with pytest.raises(ValueError, match="duplicate matching key"):
        match_records(
            [{"station": "s-1", "value": 1}, {"station": "s-1", "value": 2}],
            [{"station": "s-1", "value": 1}],
            MatchingConfig(key_fields=("station",), evaluated_fields=("value",)),
        )

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.application.experiments import ComparativeExperimentService
from hikari.evaluation.matching import MatchingConfig
from hikari.evaluation.treatments import (
    ExperimentTreatment,
    TreatmentBudget,
    TreatmentOutput,
    TreatmentSpec,
)


def test_legacy_comparison_refuses_repeated_treatment_ids_without_overwriting(
    tmp_path: Path,
) -> None:
    treatment = ExperimentTreatment.T1_SCHEMA_ONLY
    spec = TreatmentSpec(
        treatment=treatment,
        task={"objective": "Read the record"},
        output_schema={"type": "object"},
        budget=TreatmentBudget(max_reasoning_calls=1, max_tool_calls=0),
    )

    def run(_context: dict[str, object]) -> TreatmentOutput:
        return TreatmentOutput(records=(), reasoning_calls=0, tool_calls=0, runtime_seconds=0)

    destination = tmp_path / "comparison"
    with pytest.raises(ValueError, match="study runner"):
        ComparativeExperimentService().run(
            experiment_id="duplicates",
            partition="development",
            specs=(spec, spec),
            executors={treatment: run},
            references=(),
            matching=MatchingConfig(key_fields=("id",), evaluated_fields=("value",)),
            destination=destination,
        )
    assert not destination.exists()


def test_comparative_service_executes_four_treatments_and_scores_actual_outputs(
    tmp_path: Path,
) -> None:
    common = {
        "task": {"region": "north"},
        "evidence": ({"fragment_id": "f-1", "content": "Synthetic value 4."},),
        "output_schema": {"type": "object"},
        "budget": TreatmentBudget(max_reasoning_calls=2, max_tool_calls=1),
    }
    specs = (
        TreatmentSpec(treatment=ExperimentTreatment.T1_SCHEMA_ONLY, **common),
        TreatmentSpec(
            treatment=ExperimentTreatment.T2_RAW_DEMONSTRATIONS,
            demonstrations=({"input": {"region": "south"}, "outputs": [{"value": 3}]},),
            **common,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T3_LEARNED_PACKAGE,
            project_package={"package_digest": "a" * 64},
            **common,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE,
            project_package={"package_digest": "b" * 64},
            **common,
        ),
    )

    def output(records, calls=1):  # type: ignore[no-untyped-def]
        return lambda request: TreatmentOutput(
            records=tuple(records),
            reasoning_calls=calls,
            tool_calls=0,
            runtime_seconds=0.01,
        )

    supported = {
        "entity_id": "station-1",
        "value": 4.0,
        "evidence_fragment_ids": ["f-1"],
        "supported": True,
    }
    result = ComparativeExperimentService().run(
        experiment_id="controlled-four-treatment-comparison",
        partition="development",
        specs=specs,
        executors={
            ExperimentTreatment.T1_SCHEMA_ONLY: output([]),
            ExperimentTreatment.T2_RAW_DEMONSTRATIONS: output(
                [{**supported, "value": 4.5}]
            ),
            ExperimentTreatment.T3_LEARNED_PACKAGE: output([supported]),
            ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE: output([supported], calls=0),
        },
        references=({"entity_id": "station-1", "value": 4.0, "evidence_fragment_ids": ["f-1"]},),
        matching=MatchingConfig(
            key_fields=("entity_id",),
            evaluated_fields=("value",),
            numerical_tolerances={"value": 0.01},
        ),
        destination=tmp_path / "evaluation",
        package_associations={
            ExperimentTreatment.T3_LEARNED_PACKAGE: "a" * 64,
            ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE: "b" * 64,
        },
        limitations=(
            "Controlled executor outputs test evaluation plumbing, not scientific performance.",
        ),
    )

    assert result.metrics["t1_schema_only"].reference_coverage == 0
    assert result.metrics["t2_raw_demonstrations"].record_correctness == 0
    assert result.metrics["t2_raw_demonstrations"].provenance_completeness == 1
    assert result.metrics["t2_raw_demonstrations"].unsupported_observation_rate == 1
    assert result.metrics["t3_learned_package"].correct_coverage == 1
    payload = json.loads(Path(result.report_json).read_text(encoding="utf-8"))
    assert set(payload["treatments"]) == {
        item.value for item in ExperimentTreatment
    }
    assert "Controlled executor outputs" in Path(result.report_markdown).read_text(
        encoding="utf-8"
    )
    runs = json.loads(Path(result.treatment_runs_json).read_text(encoding="utf-8"))
    assert runs["t3_learned_package"]["output"]["records"] == [supported]
    assert runs["t1_schema_only"]["exposed_context"] == [
        "task",
        "evidence",
        "output_schema",
        "budget",
    ]


@pytest.mark.parametrize(
    ("citations", "model_support", "annotated", "provenance", "unsupported", "unassessed"),
    [
        (["never-exposed"], True, True, 0.0, 1.0, 0),
        (["source", "never-exposed"], True, True, 0.0, 1.0, 0),
        ("source", True, True, 0.0, 1.0, 0),
        ([], True, True, 0.0, 1.0, 0),
        (["other"], True, True, 1.0, 1.0, 0),
        (["source"], False, True, 1.0, 0.0, 0),
        (["source"], True, False, 1.0, 0.0, 1),
    ],
)
def test_comparison_checks_provenance_and_uses_evaluator_owned_support(
    tmp_path: Path,
    citations: object,
    model_support: bool,
    annotated: bool,
    provenance: float,
    unsupported: float,
    unassessed: int,
) -> None:
    treatment = ExperimentTreatment.T1_SCHEMA_ONLY
    spec = TreatmentSpec(
        treatment=treatment,
        task={"objective": "Extract this station's temperature"},
        evidence=(
            {"fragment_id": "source", "content": "The station measured 21 C."},
            {"fragment_id": "other", "content": "The instrument was last calibrated in May."},
        ),
        output_schema={"type": "object"},
        budget=TreatmentBudget(max_reasoning_calls=1, max_tool_calls=0),
    )
    reference: dict[str, object] = {"station": "A", "temperature": 21}
    if annotated:
        reference["evidence_fragment_ids"] = ["source"]

    def execute(request: dict[str, object]) -> TreatmentOutput:
        assert "references" not in request
        return TreatmentOutput(
            records=({
                "station": "A",
                "temperature": 21,
                "evidence_fragment_ids": citations,
                "supported": model_support,
            },),
            reasoning_calls=1,
            tool_calls=0,
            runtime_seconds=0,
        )

    result = ComparativeExperimentService().run(
        experiment_id="citation-check",
        partition="development",
        specs=(spec,),
        executors={treatment: execute},
        references=(reference,),
        matching=MatchingConfig(key_fields=("station",), evaluated_fields=("temperature",)),
        destination=tmp_path,
    )
    metrics = result.metrics[treatment.value]
    assert metrics.record_correctness == 1.0
    assert metrics.provenance_completeness == provenance
    assert metrics.unsupported_observation_rate == unsupported
    assert metrics.support_unassessed_records == unassessed
    report = json.loads(Path(result.report_json).read_text(encoding="utf-8"))
    assert report["scoring_version"] == 2
    assert report["treatments"][treatment.value]["metrics"]["support_unassessed_records"] == unassessed


@pytest.mark.parametrize(
    ("key", "field"),
    [
        ("evidence_fragment_ids", "temperature"),
        ("station", "evidence_fragment_ids"),
        ("station", "supported"),
    ],
)
def test_comparison_keeps_evidence_metadata_out_of_record_matching(
    tmp_path: Path, key: str, field: str
) -> None:
    with pytest.raises(ValueError, match="Evidence metadata cannot be used"):
        ComparativeExperimentService().run(
            experiment_id="invalid-matching",
            partition="holdout",
            specs=(),
            executors={},
            references=(),
            matching=MatchingConfig(key_fields=(key,), evaluated_fields=(field,)),
            destination=tmp_path,
        )


def test_comparison_rejects_impossible_evaluator_evidence_annotations(tmp_path: Path) -> None:
    treatment = ExperimentTreatment.T1_SCHEMA_ONLY
    spec = TreatmentSpec(
        treatment=treatment,
        task={},
        evidence=({"fragment_id": "source", "content": "Synthetic evidence."},),
        output_schema={"type": "object"},
        budget=TreatmentBudget(max_reasoning_calls=0, max_tool_calls=0),
    )
    with pytest.raises(ValueError, match="evidence unavailable to every treatment: typo"):
        ComparativeExperimentService().run(
            experiment_id="missing-reference-fragment",
            partition="development",
            specs=(spec,),
            executors={},
            references=({"entity": "site", "value": 21, "evidence_fragment_ids": ["typo"]},),
            matching=MatchingConfig(key_fields=("entity",), evaluated_fields=("value",)),
            destination=tmp_path,
        )

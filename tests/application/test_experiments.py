from __future__ import annotations

import json
from pathlib import Path

from hikari.application.experiments import ComparativeExperimentService
from hikari.evaluation.matching import MatchingConfig
from hikari.evaluation.treatments import (
    ExperimentTreatment,
    TreatmentBudget,
    TreatmentOutput,
    TreatmentSpec,
)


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
        references=({"entity_id": "station-1", "value": 4.0},),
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

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st

from hikari.application.experiments import ComparativeExperimentService
from hikari.evaluation.matching import MatchingConfig
from hikari.evaluation.treatments import (
    ExperimentTreatment,
    TreatmentBudget,
    TreatmentOutput,
    TreatmentSpec,
)
from hikari.workbench.shared import PROJECT_ROOT, workbench_root


portfolio_root = PROJECT_ROOT / "benchmarks" / "synthetic"
manifests: list[dict[str, object]] = []
for path in sorted(portfolio_root.glob("*/manifest.json")):
    payload = json.loads(path.read_text(encoding="utf-8"))
    manifests.append(
        {
            "domain": path.parent.name,
            "adaptation pairs": payload.get("adaptation_pair_count", 0),
            "development tasks": payload.get("development_task_count", 0),
            "holdout tasks": payload.get("holdout_task_count", 0),
            "independently authored": payload.get("independently_authored", False),
        }
    )

st.subheader("Synthetic scientific portfolio", icon=":material/science:")
st.caption(
    "These agent-authored fixtures support integration and regression testing. "
    "They are not independent evidence of scientific generalization."
)
st.dataframe(
    pd.DataFrame(manifests),
    hide_index=True,
    width="stretch",
)

st.subheader("Controlled treatment infrastructure", icon=":material/experiment:")
st.warning(
    "This check exercises treatment isolation, record matching, metric calculation, "
    "and report export using controlled executor outputs. It does not measure Codex "
    "scientific performance.",
    title="Infrastructure check",
)

if st.button(
    "Run four-treatment infrastructure check",
    type="primary",
    icon=":material/play_arrow:",
    key="run_controlled_experiment",
):
    task = {"region": "synthetic-north"}
    evidence = ({"fragment_id": "f-1", "content": "Synthetic value 4."},)
    output_schema = {"type": "object"}
    budget = TreatmentBudget(max_reasoning_calls=2, max_tool_calls=1)
    specs = (
        TreatmentSpec(
            treatment=ExperimentTreatment.T1_SCHEMA_ONLY,
            task=task,
            evidence=evidence,
            output_schema=output_schema,
            budget=budget,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T2_RAW_DEMONSTRATIONS,
            demonstrations=(
                {"input": {"region": "synthetic-south"}, "outputs": [{"value": 3}]},
            ),
            task=task,
            evidence=evidence,
            output_schema=output_schema,
            budget=budget,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T3_LEARNED_PACKAGE,
            project_package={"package_digest": "a" * 64},
            task=task,
            evidence=evidence,
            output_schema=output_schema,
            budget=budget,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE,
            project_package={"package_digest": "b" * 64},
            task=task,
            evidence=evidence,
            output_schema=output_schema,
            budget=budget,
        ),
    )

    def controlled_output(
        records: tuple[dict[str, object], ...], *, reasoning_calls: int = 1
    ):
        def execute(_: dict[str, object]) -> TreatmentOutput:
            return TreatmentOutput(
                records=records,
                reasoning_calls=reasoning_calls,
                tool_calls=0,
                runtime_seconds=0.0,
            )

        return execute

    supported: dict[str, object] = {
        "entity_id": "synthetic-station-1",
        "value": 4.0,
        "evidence_fragment_ids": ["f-1"],
        "supported": True,
    }
    experiment_id = f"workbench-check-{uuid.uuid4().hex[:12]}"
    destination = workbench_root() / "evaluations" / experiment_id
    result = ComparativeExperimentService().run(
        experiment_id=experiment_id,
        partition="development",
        specs=specs,
        executors={
            ExperimentTreatment.T1_SCHEMA_ONLY: controlled_output(()),
            ExperimentTreatment.T2_RAW_DEMONSTRATIONS: controlled_output(
                ({**supported, "value": 4.5},)
            ),
            ExperimentTreatment.T3_LEARNED_PACKAGE: controlled_output((supported,)),
            ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE: controlled_output(
                (supported,), reasoning_calls=0
            ),
        },
        references=({"entity_id": "synthetic-station-1", "value": 4.0},),
        matching=MatchingConfig(
            key_fields=("entity_id",),
            evaluated_fields=("value",),
            numerical_tolerances={"value": 0.01},
        ),
        destination=destination,
        package_associations={
            ExperimentTreatment.T3_LEARNED_PACKAGE: "a" * 64,
            ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE: "b" * 64,
        },
        limitations=(
            "Controlled executor outputs verify evaluation plumbing only; they do not "
            "measure scientific performance.",
        ),
    )
    rows = [
        {"treatment": treatment, **metrics.model_dump(mode="json")}
        for treatment, metrics in result.metrics.items()
    ]
    st.success(f"Wrote inspectable reports to {destination}")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.json(result.model_dump(mode="json"), expanded=False)


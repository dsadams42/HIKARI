from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.evaluation.initialization import (
    InitializationExperimentOutput,
    InitializationExperimentRunner,
    InitializationExperimentSpec,
    run_initialization_comparison,
)
from hikari.evaluation.treatments import InitializationTreatment


@pytest.mark.parametrize(
    ("treatment", "expected", "forbidden"),
    [
        (InitializationTreatment.O1_OBJECTIVE_ONLY, {"objective"}, {"context", "exploration", "pilots", "demonstrations"}),
        (InitializationTreatment.O2_OBJECTIVE_CONTEXT, {"objective", "context"}, {"exploration", "pilots", "demonstrations"}),
        (InitializationTreatment.O3_OBJECTIVE_CONTEXT_EXPLORATION, {"objective", "context", "exploration"}, {"pilots", "demonstrations"}),
        (InitializationTreatment.O4_OBJECTIVE_REVIEWED_PILOTS, {"objective", "context", "exploration", "pilots"}, {"demonstrations"}),
        (InitializationTreatment.D1_DEMONSTRATION_DRIVEN, {"demonstrations"}, {"objective", "context", "exploration", "pilots"}),
        (InitializationTreatment.H1_HYBRID, {"objective", "context", "demonstrations"}, {"exploration", "pilots"}),
    ],
)
def test_initialization_treatments_expose_only_authorized_information(
    treatment: InitializationTreatment,
    expected: set[str],
    forbidden: set[str],
) -> None:
    spec = InitializationExperimentSpec(
        treatment=treatment,
        objective="Inventory synthetic sensor datasets.",
        supplementary_context="Preserve access ambiguity.",
        exploratory_evidence=({"fragment": "Public catalog lists Dataset A."},),
        reviewed_pilots=({"task": "Pilot A", "review": "accepted"},),
        demonstrations=({"input": {"region": "north"}, "output": [{"name": "A"}]},),
        max_reasoning_calls=3,
    )
    seen: dict[str, object] = {}

    def execute(context: dict[str, object]) -> InitializationExperimentOutput:
        seen.update(context)
        assert "holdout_reference" not in json.dumps(context)
        return InitializationExperimentOutput(
            package_valid=True,
            executable=True,
            assertion_count=4,
            unresolved_count=1,
            high_impact_clarification_count=1,
            capability_gap_count=0,
            review_actions_required=2,
            reasoning_calls=1,
            runtime_seconds=0.1,
        )

    result = InitializationExperimentRunner().execute(spec, executor=execute)

    assert expected <= set(seen)
    assert not (forbidden & set(seen))
    assert result.treatment is treatment
    assert result.output.high_impact_clarification_count == 1


def test_initialization_runner_enforces_reasoning_budget() -> None:
    spec = InitializationExperimentSpec(
        treatment=InitializationTreatment.O1_OBJECTIVE_ONLY,
        objective="A scientific objective.",
        max_reasoning_calls=1,
    )
    with pytest.raises(RuntimeError, match="reasoning-call budget"):
        InitializationExperimentRunner().execute(
            spec,
            executor=lambda _: InitializationExperimentOutput(
                package_valid=True,
                executable=True,
                assertion_count=1,
                unresolved_count=0,
                high_impact_clarification_count=0,
                capability_gap_count=0,
                review_actions_required=0,
                reasoning_calls=2,
                runtime_seconds=0.1,
            ),
        )


def test_initialization_comparison_writes_machine_readable_results(tmp_path: Path) -> None:
    specs = (
        InitializationExperimentSpec(
            treatment=InitializationTreatment.O1_OBJECTIVE_ONLY,
            objective="Inventory synthetic datasets.",
            max_reasoning_calls=2,
        ),
        InitializationExperimentSpec(
            treatment=InitializationTreatment.O2_OBJECTIVE_CONTEXT,
            objective="Inventory synthetic datasets.",
            supplementary_context="Keep access status distinct from existence.",
            max_reasoning_calls=2,
        ),
    )
    result = run_initialization_comparison(
        experiment_id="greenfield-initialization",
        specs=specs,
        executors={
            item.treatment: (lambda _: InitializationExperimentOutput(
                package_valid=True,
                executable=True,
                assertion_count=3,
                unresolved_count=1,
                high_impact_clarification_count=1,
                capability_gap_count=0,
                review_actions_required=1,
                reasoning_calls=1,
                runtime_seconds=0.1,
            ))
            for item in specs
        },
        destination=tmp_path,
        limitations=("Synthetic automated fixture; no independent scientist review.",),
    )
    payload = json.loads(Path(result.report_path).read_text(encoding="utf-8"))
    assert set(payload["treatments"]) == {
        "o1_objective_only",
        "o2_objective_context",
    }
    assert payload["limitations"]


def test_greenfield_runtime_manifests_do_not_reference_withheld_outputs() -> None:
    root = Path(__file__).parents[2] / "benchmarks" / "synthetic"
    manifests = tuple((root / "greenfield").glob("*/manifest.json"))
    assert len(manifests) >= 2
    for path in manifests:
        payload = json.loads(path.read_text(encoding="utf-8"))
        serialized = json.dumps(payload).lower()
        assert "reference_output" not in serialized
        assert "_references" not in serialized
        assert payload["synthetic"] is True
        assert len(payload["incompatible_interpretations"]) >= 2
    references = tuple((root / "_references" / "greenfield").glob("*/holdout.json"))
    assert len(references) == len(manifests)

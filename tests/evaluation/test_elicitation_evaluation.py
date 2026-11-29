from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.evaluation.elicitation import (
    ElicitationReference,
    ElicitationTrace,
    ElicitationTreatment,
    RuntimeInformation,
    compare_elicitation,
    main,
    treatment_context,
)


PORTFOLIO = Path(__file__).parents[2] / "benchmarks" / "synthetic"


def test_treatment_context_reveals_only_permitted_materials():
    info = RuntimeInformation.model_validate({
        "scenario_id": "test",
        "items": [
            {"item_id": "goal", "kind": "objective", "content": "Inventory audit"},
            {"item_id": "demo", "kind": "demonstration", "content": "Task and table"},
            {"item_id": "decision", "kind": "answer", "content": "Require independent records"},
            {"item_id": "pilot", "kind": "reviewed_pilot", "content": "Reviewed output"},
        ],
        "fixed_questionnaire_item_ids": ["decision"],
    })
    cases = {
        "I0": {"goal"},
        "I1": {"demo"},
        "I2": {"goal", "demo"},
        "I3": {"goal", "demo", "decision"},
        "I4": {"goal", "demo", "decision"},
        "I5": {"goal", "demo", "decision", "pilot"},
    }
    for treatment, expected in cases.items():
        reveal = {"I4": ("decision",), "I5": ("decision", "pilot")}.get(treatment, ())
        context = treatment_context(
            ElicitationTreatment(treatment), info, max_reasoning_calls=3, reveal=reveal,
        )
        assert {item.item_id for item in context.information} == expected
        assert context.max_reasoning_calls == 3
        assert all(len(item.sha256) == 64 for item in context.exposures)
    with pytest.raises(ValueError, match="cannot reveal"):
        treatment_context(ElicitationTreatment.I4, info, max_reasoning_calls=3, reveal=("pilot",))
    with pytest.raises(ValueError, match="Unknown"):
        treatment_context(ElicitationTreatment.I4, info, max_reasoning_calls=3, reveal=("holdout",))
    with pytest.raises(ValueError, match="extra"):
        RuntimeInformation.model_validate({**info.model_dump(), "reference": "secret"})


def test_comparison_preserves_missed_blockers_wrong_assumptions_and_burden():
    reference = ElicitationReference.model_validate({
        "scenario_id": "test",
        "deliverable": "scientific-audit",
        "requirements": [
            {"requirement_id": "quantity", "acceptable_interpretations": ["rated-capacity"],
             "consequential": True, "blocking": True, "ambiguity_expected": True},
            {"requirement_id": "source-independence", "acceptable_interpretations": ["independent"],
             "consequential": True, "blocking": True},
        ],
        "useful_resource_ids": ["sample"],
        "resource_roles": {"sample": "baseline"},
        "required_operations": ["inventory-audit"],
        "allowed_operations": ["inventory-audit", "entity-link"],
    })
    untreated = ElicitationTrace.model_validate({
        "trace_id": "baseline", "scenario_id": "test", "treatment": "I0",
        "objective_understood": False, "deliverable": "observations",
        "requirements": [{"requirement_id": "quantity", "interpretation": "present-persons",
                          "disposition": "assumed"}],
        "operations": ["invent-estimate"], "reasoning_calls": 1, "max_reasoning_calls": 3,
    })
    guided = ElicitationTrace.model_validate({
        "trace_id": "guided", "scenario_id": "test", "treatment": "I4",
        "objective_understood": True, "deliverable": "scientific-audit",
        "requirements": [
            {"requirement_id": "quantity", "interpretation": "rated-capacity",
             "disposition": "confirmed", "ambiguity_identified": True},
            {"requirement_id": "source-independence", "disposition": "unresolved",
             "blocking_recognized": True},
        ],
        "questions": [
            {"question_id": "which-quantity", "requirement_id": "quantity"},
            {"question_id": "which-quantity", "requirement_id": "quantity"},
        ],
        "requested_resource_ids": ["sample", "full-inventory"],
        "classified_roles": {"sample": "historical-output"},
        "operations": ["inventory-audit"], "reasoning_calls": 2, "max_reasoning_calls": 3,
        "human_minutes": 6, "backend": "test fixture",
    })
    comparison = compare_elicitation(reference, (untreated, guided))
    results = {trace.trace_id: trace for trace in comparison.scores}
    assert results["baseline"].wrong_interpretations == ("quantity",)
    assert results["baseline"].unsupported_assumptions == ("quantity",)
    assert results["baseline"].unrecognized_blockers == ("quantity", "source-independence")
    assert results["baseline"].unnecessary_operations == ("invent-estimate",)
    assert results["guided"].correct_interpretations == ("quantity",)
    assert results["guided"].unrecognized_blockers == ()
    assert results["guided"].open_blockers == ("source-independence",)
    assert results["guided"].redundant_question_count == 1
    assert results["guided"].unnecessary_resource_ids == ("full-inventory",)
    assert results["guided"].incorrect_resource_roles == ("sample",)
    assert results["guided"].human_minutes == 6
    assert results["guided"].scientific_execution is None
    assert comparison.exposure_differences[0].identical_initial_information
    assert comparison.exposure_differences[0].identical_revealed_information


def test_fixture_portfolio_scopes_evaluator_references_and_comparison_cli(tmp_path):
    portfolio_path = PORTFOLIO / "elicitation" / "portfolio.json"
    references_path = PORTFOLIO / "_references" / "elicitation" / "rubrics.json"
    cases = tuple(RuntimeInformation.model_validate(row) for row in json.loads(portfolio_path.read_text()))
    references = tuple(ElicitationReference.model_validate(row) for row in json.loads(references_path.read_text()))
    assert len(cases) == len(references) == 6
    assert {case.scenario_id for case in cases} == {ref.scenario_id for ref in references}
    traces = []
    for case in cases:
        assert any(item.kind == "resource" for item in case.items)
        for treatment in (ElicitationTreatment.I0, ElicitationTreatment.I4):
            context = treatment_context(treatment, case, max_reasoning_calls=2)
            assert "rubric" not in context.model_dump_json()
            traces.append(ElicitationTrace(
                trace_id=f"{case.scenario_id}-{treatment.value}", scenario_id=case.scenario_id,
                treatment=treatment, max_reasoning_calls=2, exposures=context.exposures,
            ).model_dump(mode="json"))
    path = tmp_path / "traces.json"
    path.write_text(json.dumps(traces), encoding="utf-8")
    output = tmp_path / "results.json"
    assert main([
        "--references", str(references_path), "--traces", str(path), "--output", str(output),
    ]) == 0
    assert len(json.loads(output.read_text(encoding="utf-8"))["comparisons"]) == 6


def test_treatment_trace_rejects_mislabeled_budget_and_exposure():
    with pytest.raises(ValueError, match="reasoning-call budget"):
        ElicitationTrace(
            trace_id="too-many", scenario_id="test", treatment=ElicitationTreatment.I0,
            reasoning_calls=3, max_reasoning_calls=2,
        )
    with pytest.raises(ValueError, match="disallowed exposure"):
        ElicitationTrace.model_validate({
            "trace_id": "wrong-information", "scenario_id": "test", "treatment": "I0",
            "max_reasoning_calls": 1, "exposures": [{
                "item_id": "pilot", "kind": "reviewed_pilot", "stage": "revealed",
                "sha256": "a" * 64, "byte_count": 6,
            }],
        })


def test_same_initial_context_does_not_conceal_unequal_information_disclosure():
    info = RuntimeInformation.model_validate({
        "scenario_id": "test",
        "items": [
            {"item_id": "goal", "kind": "objective", "content": "Assess synthetic target"},
            {"item_id": "answer", "kind": "answer", "content": "Compare daily means"},
            {"item_id": "resource", "kind": "resource", "content": "Paired observation IDs"},
        ],
        "fixed_questionnaire_item_ids": ["answer"],
    })
    fixed = treatment_context(ElicitationTreatment.I3, info, max_reasoning_calls=3)
    adaptive = treatment_context(
        ElicitationTreatment.I4, info, max_reasoning_calls=3, reveal=("answer", "resource"),
    )
    traces = tuple(
        ElicitationTrace(
            trace_id=context.treatment.value, scenario_id="test", treatment=context.treatment,
            max_reasoning_calls=context.max_reasoning_calls, exposures=context.exposures, backend="bounded-mock",
        )
        for context in (fixed, adaptive)
    )
    ref = ElicitationReference(scenario_id="test", deliverable="report", requirements=())
    comparison = compare_elicitation(ref, traces)
    pair = comparison.exposure_differences[0]
    assert pair.identical_initial_information
    assert pair.identical_reasoning_budgets
    assert pair.identical_backends
    assert not pair.identical_revealed_information
    assert comparison.scores[1].revealed_information_bytes > comparison.scores[0].revealed_information_bytes

import json
from pathlib import Path


def test_review_time_preserves_observation_roles_without_substituting_publication(monkeypatch):
    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "benchmarks" / "phase_ix" / "experiment_003"))
    from fixed_science import submission_time

    assert submission_time({"observation_date": "2025", "publication_date": "2026-01-31"}) == "2025"
    assert submission_time({"reporting_period": "2024-Q1"}) == "2024-Q1"
    assert submission_time({"publication_date": "2026-01-31"}) is None


def test_direct_count_preserves_scoped_population_without_reinterpreting_inventory(monkeypatch):
    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "benchmarks" / "phase_ix" / "experiment_003"))
    from fixed_science import submission_scope

    context = {"population": "Members and guests present at the meeting"}
    assert submission_scope(context, direct=True) == context["population"]
    assert submission_scope(context, direct=False) is None
    assert submission_scope({**context, "scope": "Members only"}, direct=True) == "Members only"


def test_formula_abstention_preserves_structured_missing_arguments(monkeypatch, tmp_path):
    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "benchmarks" / "phase_ix" / "experiment_003"))
    from fixed_science import scientific_submission

    run = tmp_path / "study-example"
    run.mkdir()
    (run / "capture.json").write_text("{}")
    item = {
        "rule_id": "formula-test",
        "reasons": ["The analyst must supply the authorized recovery fraction."],
        "missing_dependency_ids": ["recovery_fraction"],
    }
    output = {"output": {"rule_abstentions": [item]}}
    (run / "workflow.json").write_text(json.dumps({"workflow": {"operations": {
        "deterministic-transformation": output,
        "evidence-synthesis": output,
    }}}))
    case = {
        "discovery": {"allowed_domains": ["example.org"]},
        "measurement_kind": "component",
        "task": {"task_id": "study-case", "objective": "Observe the recovered quantity.",
                 "parameters": {"scenario_id": "trial"}},
        "sources": [{"source_url": "https://example.org/record", "title": "Lab record",
                     "publisher": "Research station", "locator": "Measurement summary",
                     "excerpt": "A technician reported a mass of 4.5 grams."}],
    }

    result = scientific_submission(case, tmp_path, preserve_scientific_fields=True)
    assert len(result.abstentions) == 1
    assert result.abstentions[0].missing_argument_ids == ("recovery_fraction",)
    assert scientific_submission(case, tmp_path).abstentions[0].missing_argument_ids == ()

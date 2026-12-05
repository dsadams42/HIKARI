import json

import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import IntakeInput, IntakeResource
from hikari.initialization.guided import build_guided_workflow
from hikari.initialization.material_review import review_materials, validate_learning_materials
from hikari.initialization.models import OnboardingMode


def attach(engine, session, pair, name, role, content, *, allowed=True):
    return engine.attach(session.session_id, IntakeResource(
        name=name, source_path=f"{pair}/{name}", pair=pair, roles=(role,), transfer_allowed=allowed,
    ), content)


def start(tmp_path, *, objective="Compare synthetic observations."):
    engine = Elicitation(tmp_path)
    session = engine.start(IntakeInput(
        project_id="lab", workflow_id="review", mode=OnboardingMode.HYBRID, objective=objective,
    ))
    return engine, session


def test_review_counts_effective_pairs_and_reports_duplicate_sources(tmp_path):
    engine, session = start(tmp_path)
    for pair in ("trial-1", "trial-2"):
        session = attach(engine, session, pair, "setup.json", "historical_input", b'{"password":"FAKE-SECRET"}')
        session = attach(engine, session, pair, "results.csv", "historical_output", b"id,score\nA,10\nB,30\n")
    session = attach(engine, session, "local", "reference.csv", "holdout_reference", b"hidden\nVALUE-ISOLATED\n")
    session = attach(engine, session, "documents", "notes.txt", "context", b"General notes.")
    history_before = engine.history(session.session_id)

    report = review_materials(engine, session)

    assert report == review_materials(engine, session)
    assert validate_learning_materials(engine, session) == report
    assert report["counts"]["complete_pairs"] == 1
    assert report["counts"]["duplicate_pairs"] == 1
    assert report["counts"]["preview_resources"] == 5
    assert report["counts"]["workflow_resources"] == 3
    assert {pair["pair"]: pair["status"] for pair in report["pairs"]} == {"trial-1": "complete", "trial-2": "duplicate"}
    assert report["pairs"][1]["duplicate_of"] == "trial-1"
    assert report["resources"][4]["category"] == "isolated"
    assert report["stages"]["workflow"]["output_records_profiled"] == 2
    assert report["stages"]["workflow"]["representative_output_records"] == 2
    serialized = json.dumps(report, allow_nan=False)
    assert "FAKE-SECRET" not in serialized and "VALUE-ISOLATED" not in serialized
    assert engine.history(session.session_id) == history_before


def test_reports_original_paths_for_malformed_and_blocked_halves(tmp_path):
    engine, session = start(tmp_path)
    session = attach(engine, session, "complete", "setup.json", "historical_input", b'{"units":"count"}')
    session = attach(engine, session, "complete", "numbers.csv", "historical_output", b"id,value\nA,10\n")
    session = attach(engine, session, "bad", "request-details.json", "historical_input", b'["PRIVATE-INPUT"]')
    session = attach(engine, session, "bad", "sheet.csv", "historical_output", b"id,id\nA,10\n")
    session = attach(engine, session, "withheld", "config.json", "historical_input", b'{"units":"kg"}')
    session = attach(engine, session, "withheld", "saved.csv", "historical_output", b"PRIVATE-CONTENT", allowed=False)
    session = attach(engine, session, "incomplete", "config.json", "historical_input", b'{"units":"g"}')

    report = review_materials(engine, session)

    assert report["counts"]["complete_pairs"] == 1
    assert {pair["pair"]: pair["status"] for pair in report["pairs"]} == {
        "complete": "complete", "bad": "invalid", "withheld": "blocked", "incomplete": "incomplete",
    }
    issues = {issue["code"]: issue for issue in report["issues"]}
    assert issues["invalid_json_input"]["resources"][0]["source_path"] == "bad/request-details.json"
    assert issues["duplicate_csv_header"]["resources"][0]["source_path"] == "bad/sheet.csv"
    assert {resource["source_path"] for resource in issues["blocked_pair_half"]["resources"]} == {
        "withheld/config.json", "withheld/saved.csv",
    }
    assert issues["missing_pair_half"]["resources"][0]["source_path"] == "incomplete/config.json"
    with pytest.raises(ValueError, match="bad/request-details.json"):
        validate_learning_materials(engine, session)

    session = engine.set_transfer(session.session_id, tuple(item.resource_id for item in session.resources[2:5]) + (
        session.resources[-1].resource_id,
    ), transfer_allowed=False, revision=session.revision)
    repaired = validate_learning_materials(engine, session, require_learning_source=True)
    assert repaired["counts"]["complete_pairs"] == 1
    assert not repaired["issues"]


def test_only_build_requires_a_pair_or_objective(tmp_path):
    engine, session = start(tmp_path, objective="")
    assert not validate_learning_materials(engine, session)["issues"]
    with pytest.raises(ValueError, match="historical pair or add a scientific objective"):
        validate_learning_materials(engine, session, require_learning_source=True)
    session = engine.revise(session.session_id, objective="Review synthetic notes.", downstream_use="", context="")
    assert not validate_learning_materials(engine, session, require_learning_source=True)["issues"]


def test_reports_malformed_csv_body_and_one_eligible_half_per_role(tmp_path):
    engine, session = start(tmp_path)
    session = attach(engine, session, "ambiguous", "before.json", "historical_input", b'{"units":"count"}')
    session = attach(engine, session, "ambiguous", "after.json", "historical_input", b'{"units":"kg"}')
    session = attach(engine, session, "ambiguous", "values.csv", "historical_output", b"id,value\nA,10\n")
    session = attach(engine, session, "malformed", "input.json", "historical_input", b'{"units":"g"}')
    session = attach(engine, session, "malformed", "output.csv", "historical_output", b'id,value\nA,"unclosed\n')

    report = review_materials(engine, session)

    assert {issue["code"] for issue in report["issues"]} == {"duplicate_pair_role", "invalid_csv_output"}
    assert report["counts"]["complete_pairs"] == 0
    assert {pair["status"] for pair in report["pairs"]} == {"invalid"}

    session = engine.set_transfer(session.session_id, (session.resources[1].resource_id,),
                                  transfer_allowed=False, revision=session.revision)
    assert review_materials(engine, session)["counts"]["complete_pairs"] == 1


def test_missing_trailing_csv_fields_are_profiled_as_empty_cells(tmp_path):
    engine, session = start(tmp_path)
    session = attach(engine, session, "sparse", "input.json", "historical_input", b'{"units":"count"}')
    session = attach(engine, session, "sparse", "output.csv", "historical_output", b"id,value\nA,10\nB\n")
    session = attach(engine, session, "wide", "input.json", "historical_input", b'{"units":"kg"}')
    session = attach(engine, session, "wide", "output.csv", "historical_output", b"id,value\nA,10,extra\n")

    report = review_materials(engine, session)

    assert {item["pair"]: item["status"] for item in report["pairs"]} == {"sparse": "complete", "wide": "invalid"}
    assert report["stages"]["workflow"]["output_records_profiled"] == 2


def test_build_preflights_original_historical_files_before_creating_a_candidate(tmp_path):
    engine, session = start(tmp_path / "intake")
    session = attach(engine, session, "trial-1", "original-name.json", "historical_input", b"{")
    session = attach(engine, session, "trial-1", "values.csv", "historical_output", b"id,value\nA,10\n")
    output = tmp_path / "candidate"
    with pytest.raises(ValueError, match="trial-1/original-name.json"):
        build_guided_workflow(
            engine, session.session_id, project_name="Synthetic observations", authorized=True,
            acknowledge_pilot_assumptions=False, output=output, backend=MockReasoningBackend({}),
        )
    assert not output.exists()


def test_build_rejects_a_material_selection_changed_after_authorization(tmp_path):
    engine, session = start(tmp_path / "intake")
    approved_revision = session.revision
    session = attach(engine, session, "notes", "context.txt", "context", b"Local synthetic notes.")
    output = tmp_path / "candidate"
    with pytest.raises(ValueError, match="approved intake revision changed"):
        build_guided_workflow(
            engine, session.session_id, project_name="Synthetic observations", authorized=True,
            acknowledge_pilot_assumptions=False, output=output, backend=MockReasoningBackend({}),
            expected_revision=approved_revision,
        )
    assert not output.exists()


def test_repeated_reviews_reuse_historical_validation_across_workbench_engines(tmp_path, monkeypatch):
    engine, session = start(tmp_path)
    session = attach(engine, session, "sample", "task.json", "historical_input", b'{"units":"count"}')
    session = attach(engine, session, "sample", "values.csv", "historical_output", b"id,value\nA,10\n")
    first = review_materials(engine, session)

    def parsed_again(*_args):
        pytest.fail("An unchanged managed file was profiled again.")

    monkeypatch.setattr("hikari.initialization.material_review.validate_historical_output", parsed_again)
    assert review_materials(Elicitation(tmp_path), session) == first


def test_managed_file_change_invalidates_cached_review(tmp_path):
    engine, session = start(tmp_path)
    session = attach(engine, session, "sample", "task.json", "historical_input", b'{"units":"count"}')
    session = attach(engine, session, "sample", "values.csv", "historical_output", b"id,value\nA,10\n")
    assert review_materials(engine, session)["counts"]["complete_pairs"] == 1

    engine._artifact_path(session.resources[-1]).write_bytes(b"unverified")

    issues = review_materials(engine, session)["issues"]
    assert [issue["code"] for issue in issues] == ["unreadable_historical_file"]
    assert issues[0]["resources"][0]["source_path"] == "sample/values.csv"


def test_coverage_counts_paired_examples_and_keeps_review_and_source_coverage_separate(tmp_path):
    engine, session = start(tmp_path)
    for name, category, method in (
        ("first", "alpha", "direct"), ("second", "beta", "derived"), ("copy", "alpha", "direct"),
    ):
        session = attach(engine, session, name, "input.json", "historical_input", json.dumps({
            "site_category": category, "sampling_method": method, "password": "PRIVATE-VALUE",
        }).encode())
        session = attach(engine, session, name, "output.csv", "historical_output",
                         b"value,source_excerpt,review_status\n10,Observed ten,held\n")
    session = attach(engine, session, "first", "review.txt", "reviewed_example", b"Reviewer held this row.")
    session = attach(engine, session, "first", "holdout.txt", "holdout_reference", b"SCORING-REFERENCE")

    coverage = review_materials(engine, session)["example_coverage"]

    assert coverage["scope_fields"] == ["site_category", "sampling_method"]
    assert [(e["name"], e["fields"], e["output_rows"]) for e in coverage["examples"]] == [
        ("first", {"site_category": "alpha", "sampling_method": "direct"}, 1),
        ("second", {"site_category": "beta", "sampling_method": "derived"}, 1),
    ]
    first, second = coverage["examples"]
    assert first["source_fields"] == ["source_excerpt"]
    assert first["review_labels"] == {"review_status": {"held": 1}}
    assert first["review_file_count"] == 1 and second["review_file_count"] == 0
    assert "PRIVATE-VALUE" not in json.dumps(coverage) and "SCORING-REFERENCE" not in json.dumps(coverage)


def test_guided_json_output_preserves_source_claims_and_original_pair(tmp_path):
    from hikari.demonstrations.source_preparation import prepare_source_packets
    from hikari.initialization.historical_sources import materialize_historical_pairs
    from hikari.initialization.material_review import validated_historical_pairs

    engine, session = start(tmp_path / "intake")
    session = attach(engine, session, "trial", "config.json", "historical_input", b'{"region":"north"}')
    result = b'[{"reading":8,"source_url":"https://example.org/report"}]'
    session = attach(engine, session, "trial", "results.json", "historical_output", result)
    pairs = validated_historical_pairs(engine, session)
    pair, = pairs
    assert pair.output_fields == ("reading", "source_url")
    assert pair.source_fields == ("source_url",)
    corpus = tmp_path / "source-review"
    materialize_historical_pairs(engine, pairs, corpus)
    assert (corpus / "example-001" / "output.json").read_bytes() == result
    sources = prepare_source_packets(corpus)
    assert sources.demonstration_count == sources.claim_count == sources.unique_source_count == 1

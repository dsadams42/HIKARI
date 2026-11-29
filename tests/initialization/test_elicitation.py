import json
from pathlib import Path

import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.cli import main
from hikari.initialization.elicitation import Elicitation, IntakeInput, IntakeLimits
from hikari.initialization.elicitation_models import IntakeResource, ProjectConventions, ScientistResponse


def report(*, questions=True):
    return {
        "understanding": "Compare versions while retaining stable keys.",
        "deliverables": ["harmonization_package"],
        "operations": ["boundary_release_comparison"],
        "requirements": [],
        "issues": [
            {
                "issue_id": "stable-keys", "dimension": "downstream_compatibility",
                "knowledge_type": "methodological", "requirement": "Identity across releases",
                "question": "How should a split affect stable keys?",
                "why": "Downstream tables use those keys.",
                "alternatives": [
                    {"interpretation": "One old key to many new keys", "consequence": "Keep all links."},
                    {"interpretation": "One key per current unit", "consequence": "Review historical joins."},
                ],
                "severity": "blocking", "impact": 95,
            }
        ] if questions else [],
        "resource_requests": [],
        "acceptance_checks": ["Keep unresolved joins visible."],
    }


def test_blocking_question_survives_model_omission_and_unknown_answer(tmp_path: Path):
    engine = Elicitation(tmp_path, MockReasoningBackend(report()))
    s = engine.start(IntakeInput(project_id="earth", workflow_id="releases", objective="Compare releases."))
    with pytest.raises(ValueError, match="authorize"):
        engine.advance(s.session_id, authorized=False)
    s = engine.advance(s.session_id, authorized=True)
    assert s.readiness == "awaiting_scientist"
    assert s.questions[0].issue_id == "stable-keys"
    s = engine.respond(s.session_id, ScientistResponse(issue_id="stable-keys", disposition="unknown"))
    reopened = Elicitation(tmp_path, MockReasoningBackend(report(questions=False)))
    s = reopened.advance(s.session_id, authorized=True)
    assert s.readiness == "awaiting_scientist"
    assert not s.questions
    assert s.unresolved[0].issue_id == "stable-keys"
    s = reopened.respond(s.session_id, ScientistResponse(
        issue_id="stable-keys", disposition="confirm", text="Preserve one old key to many new keys.",
    ))
    s = reopened.advance(s.session_id, authorized=True)
    assert s.readiness == "ready_for_candidate"
    assert len(reopened.history(s.session_id)) >= 8


def test_evaluation_resources_are_excluded_and_failed_calls_consume_budget(tmp_path: Path):
    seen = []

    def respond(request):
        seen.append(request)
        return {"malformed": True}

    engine = Elicitation(tmp_path, MockReasoningBackend(respond))
    s = engine.start(IntakeInput(
        project_id="earth", workflow_id="methods", objective="Assess approaches.",
        limits=IntakeLimits(max_reasoning_calls=1),
    ))
    s = engine.attach(s.session_id, IntakeResource(
        name="reference.txt", roles=("holdout_reference",), transfer_allowed=True,
    ), b"UNSEEN-EVALUATION-REFERENCE")
    with pytest.raises(ValueError, match="failed"):
        engine.advance(s.session_id, authorized=True)
    assert "UNSEEN-EVALUATION-REFERENCE" not in seen[0].model_dump_json()
    assert "reference.txt" not in seen[0].model_dump_json()
    assert not seen[0].available_tools
    with pytest.raises(ValueError, match="budget"):
        engine.advance(s.session_id, authorized=True)
    assert engine.load(s.session_id).reasoning_calls == 1
    sibling = engine.start(IntakeInput(project_id="earth", workflow_id="audit", objective="Audit input."))
    with pytest.raises(ValueError, match="access partition"):
        engine.attach(sibling.session_id, IntakeResource(
            name="renamed.txt", roles=("context",), transfer_allowed=True,
        ), b"UNSEEN-EVALUATION-REFERENCE")
    assert not list((tmp_path / "resources").glob("*.bin"))


def test_shared_scientific_conventions_are_versioned_and_explicitly_adopted(tmp_path):
    engine = Elicitation(tmp_path)
    older = engine.start(IntakeInput(project_id="earth", workflow_id="compare", objective="Compare shapes."))
    policy = engine.confirm_conventions("earth", ProjectConventions.model_validate({
        "version": 0, "confirmed_by": "reviewer", "rationale": "Preserve traceability.",
        "rules": [{"convention_id": "stable", "statement": "Preserve original identifiers."}],
    }))
    sibling = engine.start(IntakeInput(project_id="earth", workflow_id="audit", objective="Audit shape keys."))
    assert sibling.project_conventions == policy
    assert engine.load(older.session_id).project_conventions.version == 0
    assert engine.adopt_conventions(older.session_id).project_conventions.version == 1
    assert engine.load(older.session_id, 1).project_conventions.version == 0
    with pytest.raises(ValueError, match="latest"):
        engine.confirm_conventions("earth", policy.model_copy(update={"version": 0}))


def test_review_that_follows_a_draft_does_not_block_candidate_formulation(tmp_path):
    payload = report()
    payload["issues"][0]["stage"] = "after_result"
    engine = Elicitation(tmp_path, MockReasoningBackend(payload))
    session = engine.start(IntakeInput(project_id="earth", workflow_id="review", objective="Prepare a draft."))
    session = engine.advance(session.session_id, authorized=True)
    brief = engine.brief(session.session_id)
    assert brief.readiness == "ready_for_candidate"
    assert brief.unresolved[0].stage == "after_result"
    assert brief.review_required


def test_replay_exploration_archives_resources_without_implicit_reasoning_permission(tmp_path, capsys):
    engine = Elicitation(tmp_path / "workspace")
    session = engine.start(IntakeInput(project_id="earth", workflow_id="methods", objective="Assess sources."))
    source = "https://example.org/station"
    fixture = tmp_path / "replay.json"
    fixture.write_text(json.dumps({
        "searches": {"station report": [{"uri": source, "title": "Fictional station"}]},
        "documents": {source: {"content": "Synthetic station reference.", "media_type": "text/plain"}},
    }), encoding="utf-8")
    assert main(["intake", "--workspace", str(tmp_path / "workspace"), "explore", session.session_id,
                 "--query", "station report", "--replay-corpus", str(fixture)]) == 0
    report_payload = json.loads(capsys.readouterr().out)
    assert report_payload["acquisition_requests"] == 2
    assert report_payload["captured"][0]["source_uri"] == source
    resumed = engine.load(session.session_id)
    assert len(resumed.resources) == 2
    assert not engine.supporting_materials(resumed)
    assert main(["intake", "--workspace", str(tmp_path / "workspace"), "explore", session.session_id,
                 "--query", "station report", "--codex-web"]) == 1
    assert "Authorize live" in capsys.readouterr().err


def test_scientist_pins_deliverable_even_if_model_expands_scope(tmp_path):
    engine = Elicitation(tmp_path, MockReasoningBackend(report(questions=False)))
    session = engine.start(IntakeInput(
        project_id="earth", workflow_id="create", objective="Create observations.",
        desired_deliverables=("observations",),
    ))
    updated = engine.advance(session.session_id, authorized=True)
    assert updated.assessment.deliverables == ("observations",)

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
    assert not s.unresolved
    assert reopened.response_questions(s) == {"stable-keys": "How should a split affect stable keys?"}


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


def test_invalid_output_columns_do_not_discard_the_material_readback(tmp_path: Path):
    def respond(request):
        ref = request.context["resource_inventory"][0]["resource_id"]
        return {
            **report(questions=False),
            "deliverables": ["observations"],
            "material_readback": {
                "observed": [{"statement": "The notes record station readings.", "supporting_refs": [ref]}],
            },
            "output_design_proposal": {
                "entity_id_column": "reading",
                "fields": [{"name": "reading", "data_type": "number"}],
            },
        }

    engine = Elicitation(tmp_path, MockReasoningBackend(respond))
    session = engine.start(IntakeInput(project_id="earth", workflow_id="readings", objective="Record readings."))
    session = engine.attach(session.session_id, IntakeResource(
        name="notes.txt", roles=("context",), transfer_allowed=True,
    ), b"Record station readings.")

    session = engine.advance(session.session_id, authorized=True)
    assert session.assessment.material_readback.observed[0].supporting_refs == (session.resources[0].resource_id,)
    assert session.assessment.output_design_proposal is None
    assert session.needs_output_design
    assert session.last_error is None
    assert session.last_warnings
    assert engine.history(session.session_id)[-1]["event"] == "assessment_recorded"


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


def test_folder_intake_preserves_relative_paths_and_shared_content(tmp_path):
    engine = Elicitation(tmp_path)
    session = engine.start(IntakeInput(project_id="earth", workflow_id="records", objective="Collect records."))
    for index in range(98):
        resource = IntakeResource(
            name="review.json", source_path=f"bundle/example-{index}/review.json",
        )
        session = engine.attach(session.session_id, resource, b'{"review": "shared"}')
    assert len(session.resources) == 98
    assert session.resources[-1].resource.source_path == "bundle/example-97/review.json"
    assert len({item.sha256 for item in session.resources}) == 1
    with pytest.raises(ValueError, match="already attached"):
        engine.attach(session.session_id, resource, b'{"review": "shared"}')


def test_intake_reviews_eligible_unclassified_files_and_uses_scientific_selections(tmp_path):
    def respond(request):
        inventory = {item["name"]: item for item in request.context["resource_inventory"]}
        assert set(inventory) == {"review.json", "notes.txt", "trace.log"}
        assert "Missing supporting excerpt" in inventory["review.json"]["preview"]
        assert "[REDACTED]" in inventory["review.json"]["preview"]
        assert "DO-NOT-SEND" not in request.model_dump_json()
        assert "Last scientific note" in inventory["notes.txt"]["preview"]
        assert "worker startup" in inventory["trace.log"]["preview"]
        return {**report(questions=False), "resource_reviews": [
            {"resource_id": inventory["review.json"]["resource_id"], "suggested_role": "rejected_example",
             "usefulness": "supporting", "reason": "Shows why a candidate was rejected."},
            {"resource_id": inventory["notes.txt"]["resource_id"], "suggested_role": "context",
             "usefulness": "uncertain", "reason": "The scope is unclear."},
            {"resource_id": inventory["trace.log"]["resource_id"], "suggested_role": "operational_config",
             "usefulness": "skip", "reason": "Shows startup diagnostics."},
            {"resource_id": "resource-invented", "suggested_role": "context",
             "usefulness": "primary", "reason": "No attached file."},
        ]}

    engine = Elicitation(tmp_path, MockReasoningBackend(respond))
    session = engine.start(IntakeInput(project_id="earth", workflow_id="review", objective="Review observations."))
    for name, roles, allowed, content in (
        ("review.json", (), True, b'{"reason":"Missing supporting excerpt","password":"DO-NOT-SEND"}'),
        ("trace.log", (), True, b"worker startup"),
        ("holdout.json", ("holdout_reference",), True, b'{"private":"DO-NOT-SEND-HOLDOUT"}'),
        ("local.txt", (), False, b"DO-NOT-SEND-LOCAL"),
        ("notes.txt", (), True, b"Last scientific note"),
    ):
        session = engine.attach(session.session_id, IntakeResource(
            name=name, roles=roles, transfer_allowed=allowed,
        ), content)
    session = engine.advance(session.session_id, authorized=True)
    assert len(session.assessment.resource_reviews) == 3
    assert not session.resources[0].resource.roles
    material, = engine.supporting_materials(engine.load(session.session_id))
    assert material["name"] == "review.json"
    assert material["roles"] == ("rejected_example",)
    assert "Missing supporting excerpt" in material["excerpts"]
    assert "DO-NOT-SEND" not in material["excerpts"]
    engine.classify(session.session_id, session.resources[0].resource_id, (), transfer_allowed=False)
    assert not engine.supporting_materials(engine.load(session.session_id))


def test_revoked_file_quote_is_omitted_from_reassessment(tmp_path):
    excerpt = "Example contributor's distinctive quoted text."
    requests = []

    def respond(request):
        requests.append(request)
        files = request.context["resource_inventory"]
        if not files:
            return report()
        return {**report(), "proposed_resolutions": [{
            "issue_id": "stable-keys", "resource_id": files[0]["resource_id"],
            "proposed_answer": "Preserve stable keys.", "supporting_excerpt": excerpt,
        }]}

    engine = Elicitation(tmp_path, MockReasoningBackend(respond))
    session = engine.start(IntakeInput(project_id="earth", workflow_id="records", objective="Collect records."))
    session = engine.attach(session.session_id, IntakeResource(
        name="notes.txt", roles=("context",), transfer_allowed=True,
    ), excerpt.encode())
    session = engine.advance(session.session_id, authorized=True)
    assert session.assessment.proposed_resolutions[0].supporting_excerpt == excerpt
    engine.classify(session.session_id, session.resources[0].resource_id, ("context",), transfer_allowed=False)
    engine.advance(session.session_id, authorized=True)
    assert excerpt not in requests[1].model_dump_json()


def test_bulk_intake_approval_batches_previews_and_preserves_reviews(tmp_path):
    batches = []

    def respond(request):
        inventory = request.context["resource_inventory"]
        batches.append([item["name"] for item in inventory])
        assert "PRIVATE-HOLDOUT" not in request.model_dump_json()
        assert "UNAPPROVED-EXCEPTION" not in request.model_dump_json()
        return {**report(questions=False), "resource_reviews": [
            {"resource_id": item["resource_id"], "usefulness": "supporting", "reason": "Scientific material."}
            for item in inventory
        ]}

    engine = Elicitation(tmp_path, MockReasoningBackend(respond))
    session = engine.start(IntakeInput(project_id="earth", workflow_id="records", objective="Collect records."))
    for index in range(123):
        if index in {59, 60}:
            name, role = ("input.json", "historical_input") if index == 59 else ("output.csv", "historical_output")
            resource = IntakeResource(name=name, source_path=f"archive/task/{name}", roles=(role,), pair="task")
        else:
            resource = IntakeResource(name=f"file-{index}.txt")
        session = engine.attach(session.session_id, resource, str(index).encode())
    session = engine.attach(session.session_id, IntakeResource(name="exception.txt"), b"UNAPPROVED-EXCEPTION")
    session = engine.attach(session.session_id, IntakeResource(name="holdout.txt", roles=("holdout_reference",)), b"PRIVATE-HOLDOUT")
    approved_ids = tuple(record.resource_id for record in session.resources[:123])
    with pytest.raises(ValueError, match="isolated"):
        engine.set_transfer(session.session_id, (*approved_ids, session.resources[-1].resource_id),
                            transfer_allowed=True, revision=session.revision)
    assert engine.load(session.session_id) == session
    session = engine.set_transfer(session.session_id, approved_ids, transfer_allowed=True, revision=session.revision)
    assert not batches
    with pytest.raises(ValueError, match="latest revision"):
        engine.set_transfer(session.session_id, approved_ids, transfer_allowed=False, revision=session.revision - 1)
    for remaining in (64, 4, 0):
        session = engine.advance(session.session_id, authorized=True)
        assert len(session.pending_resource_ids) == remaining
    assert [len(batch) for batch in batches] == [59, 60, 4]
    assert batches[1][:2] == ["input.json", "output.csv"]
    assert len({name for batch in batches for name in batch}) == 123
    assert len(session.assessment.resource_reviews) == 123
    session = engine.set_transfer(session.session_id, approved_ids[:2], transfer_allowed=False, revision=session.revision)
    assert session.assessment is None
    assert set(session.pending_resource_ids) == set(approved_ids[2:])
    assert not any(record.eligible_for_reasoning for record in session.resources[:2])
    assert len(batches) == 3


def test_selected_unreadable_workbook_does_not_block_other_material(tmp_path):
    def respond(request):
        workbook = next(item for item in request.context["resource_inventory"] if item["name"] == "broken.xlsx")
        return {**report(questions=False), "resource_reviews": [{
            "resource_id": workbook["resource_id"], "suggested_role": "context",
            "usefulness": "supporting", "reason": "Could document the expected fields.",
        }]}

    engine = Elicitation(tmp_path, MockReasoningBackend(respond))
    session = engine.start(IntakeInput(project_id="earth", workflow_id="records", objective="Collect records."))
    session = engine.attach(session.session_id, IntakeResource(
        name="broken.xlsx", transfer_allowed=True,
    ), b"invalid workbook")
    session = engine.attach(session.session_id, IntakeResource(
        name="notes.txt", roles=("context",), transfer_allowed=True,
    ), b"Useful methodology note")
    session = engine.advance(session.session_id, authorized=True)
    workbook, notes = engine.supporting_materials(session)
    assert workbook["parsing"] == "not_parsed"
    assert notes["excerpts"] == "Useful methodology note"

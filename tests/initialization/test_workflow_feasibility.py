import sqlite3

import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.cli import main
from hikari.initialization.elicitation import Elicitation, IntakeInput
from hikari.initialization.elicitation_models import IntakeLimits, IntakeResource, ScientistResponse, WorkflowFeedbackTurn
from hikari.initialization.guided import build_guided_workflow
from hikari.initialization.workflow_feasibility import planning_context, verify_workflow_plan
from hikari.initialization.workflow_plan_models import ProposedWorkflow


def assessment(deliverable="observations"):
    return {
        "understanding": "Produce a reviewable scientific result.",
        "deliverables": [deliverable], "operations": [],
        "requirements": [], "issues": [], "resource_requests": [],
        "acceptance_checks": ["Preserve evidence."],
    }


def step(step_id, operation, *depends_on):
    return {"step_id": step_id, "capability_id": operation, "depends_on": list(depends_on),
            "purpose": "Perform the " + operation + " step."}


def plan(*steps, evidence_mode="local"):
    return {"summary": "A bounded pilot.", "evidence_mode": evidence_mode, "steps": list(steps)}


def collected(engine, deliverable="observations"):
    session = engine.start(IntakeInput(
        project_id="scientific-project", workflow_id="report", objective="Produce a reviewable result.",
        desired_deliverables=(deliverable,),
    ))
    return engine.advance(session.session_id, authorized=True)


def test_verified_operator_boundary_plan_lists_exact_handoff(tmp_path):
    engine = Elicitation(tmp_path, MockReasoningBackend(assessment("harmonization_package")))
    session = collected(engine, "harmonization_package")
    report = verify_workflow_plan(session, ProposedWorkflow.model_validate(plan(
        step("crosswalk", "boundary_release_comparison"),
    )))
    assert report.verdict == "operator_assisted"
    checked = report.steps[0]
    assert checked.operator_command == "hikari inventory boundaries"
    assert {"baseline_boundary", "candidate_boundary", "boundary_policy"} <= set(checked.inputs)
    assert checked.outputs == ("harmonization_package",)


@pytest.mark.parametrize(("steps", "issue_kind"), [
    ((step("parse", "document_parsing"), step("read", "imaginary_reader", "parse")), "missing_capability"),
    ((step("layout", "document_layout_extraction"),), "compiler_gap"),
    ((step("read", "evidence_extraction"),), "missing_input"),
    ((step("read", "evidence_extraction", "future"), step("future", "document_parsing")), "dependency"),
    ((step("parse", "document_parsing"), step("read", "evidence_extraction", "parse"),
      step("language", "language_identification", "parse")), "dependency"),
    ((step("parse", "document_parsing"), step("language", "language_identification", "parse"),
      step("translate", "evidence_translation", "parse", "language"),
      step("read", "evidence_extraction", "parse")), "dependency"),
])
def test_verifier_rejects_unavailable_or_uncomposable_plans(tmp_path, steps, issue_kind):
    engine = Elicitation(tmp_path, MockReasoningBackend(assessment()))
    checked = verify_workflow_plan(collected(engine), ProposedWorkflow.model_validate(plan(*steps)))
    assert checked.verdict == "blocked"
    assert any(item.kind == issue_kind for item in checked.findings)


@pytest.mark.parametrize("as_step", [False, True])
def test_distinguishes_artifact_only_outputs_from_unknown_capabilities(tmp_path, as_step):
    engine = Elicitation(tmp_path, MockReasoningBackend(assessment()))
    steps = (step("parse", "document_parsing"), step("read", "evidence_extraction", "parse"))
    if as_step:
        proposal = plan(*steps, step("publish", "geoparquet_export", "read"))
    else:
        proposal = plan(*steps)
        proposal["unavailable_requirements"] = [{"capability_id": "geoparquet_export",
                                                 "requirement": "Publish the geographic layer."}]
    checked = verify_workflow_plan(collected(engine), ProposedWorkflow.model_validate(proposal))
    assert checked.verdict == "blocked"
    finding, = [item for item in checked.findings if "artifact workflow" in item.message]
    assert finding.blocking and finding.kind == "compiler_gap"
    assert "geoparquet_dataset" in finding.message
    context = planning_context(for_reasoning=True)
    assert "geoparquet_export" not in context["selectable_step_ids"]
    assert context["artifact_workflow_only"]["geoparquet_export"] == {"dataset": "geoparquet_dataset"}


def test_live_route_respects_scope_and_never_creates_authorization(tmp_path):
    engine = Elicitation(tmp_path, MockReasoningBackend(assessment()))
    session = collected(engine)
    live = ProposedWorkflow.model_validate(plan(
        step("search", "information_discovery"), step("fetch", "information_acquisition", "search"),
        step("parse", "document_parsing", "fetch"), step("read", "evidence_extraction", "parse"),
        evidence_mode="live",
    ))
    assert any(item.kind == "authorization" and item.blocking for item in verify_workflow_plan(session, live).findings)
    allowed = session.model_copy(update={"intent": session.intent.model_copy(update={"allow_live_evidence": True})})
    checked = verify_workflow_plan(allowed, live)
    assert checked.verdict == "pilot_ready"
    assert any(item.kind == "authorization" and not item.blocking for item in checked.findings)


def test_scientist_declared_complete_rows_requires_a_discovery_route(tmp_path):
    engine = Elicitation(tmp_path, MockReasoningBackend(assessment()))
    session = collected(engine)
    session = session.model_copy(update={"intent": session.intent.model_copy(update={"require_complete_rows": True})})
    result = verify_workflow_plan(session, ProposedWorkflow.model_validate(plan(
        step("parse", "document_parsing"), step("read", "evidence_extraction", "parse"),
    )))
    assert result.verdict == "blocked"
    assert any("requires a discovery route" in item.message and item.blocking for item in result.findings)


@pytest.mark.parametrize(("severity", "stage"), [("pilot_compatible", "before_pilot"), ("blocking", "before_recurring")])
def test_provisional_pilot_requires_local_or_replay_evidence(tmp_path, severity, stage):
    understanding = assessment()
    understanding["issues"] = [{
        "issue_id": "measurement-meaning", "dimension": "scientific_semantics", "knowledge_type": "semantic",
        "requirement": "Measurement type", "question": "What kind of measurement counts?",
        "why": "The types are scientifically different.", "severity": severity, "stage": stage, "impact": 70,
        "alternatives": [{"interpretation": "Reported values", "consequence": "Extract them."},
                         {"interpretation": "Estimates", "consequence": "Review them separately."}],
        "provisional_assumption": "Use expressly reported values for the pilot.",
    }]
    session = collected(Elicitation(tmp_path, MockReasoningBackend(understanding)))
    session = session.model_copy(update={"intent": session.intent.model_copy(update={"allow_live_evidence": True})})
    steps = (step("search", "information_discovery"), step("fetch", "information_acquisition", "search"),
             step("parse", "document_parsing", "fetch"), step("read", "evidence_extraction", "parse"))
    for mode, expected in [("live", "blocked"), ("replay", "pilot_ready")]:
        report = verify_workflow_plan(session, ProposedWorkflow.model_validate(plan(*steps, evidence_mode=mode)))
        assert report.verdict == expected
        if mode == "live":
            assert any(item.blocking and "local or replay" in item.message for item in report.findings)


def test_feasibility_gate_persists_and_stales_after_changes(tmp_path):
    seen = []
    proposed = plan(step("parse", "document_parsing"), step("read", "evidence_extraction", "parse"))

    def model(request):
        seen.append(request)
        return proposed if request.request_id.find("-feasibility-") != -1 else assessment()

    backend = MockReasoningBackend(model)
    engine = Elicitation(tmp_path, backend)
    session = collected(engine)

    def build():
        return build_guided_workflow(
            engine, session.session_id, project_name="Synthetic", authorized=True,
            acknowledge_pilot_assumptions=False, output=tmp_path / "candidate", backend=backend,
        )

    with pytest.raises(ValueError, match="feasibility"):
        build()
    with pytest.raises(ValueError, match="authorize"):
        engine.assess_feasibility(session.session_id, authorized=False)
    updated = engine.assess_feasibility(session.session_id, authorized=True)
    report = engine.current_feasibility(updated)
    assert report.verdict == "pilot_ready"
    assert not seen[-1].available_tools
    assert Elicitation(tmp_path).current_feasibility(updated) == report
    engine.attach(session.session_id, IntakeResource(name="notes.txt", roles=("context",)), b"More constraints.")
    assert engine.current_feasibility(engine.load(session.session_id)) is None
    with pytest.raises(ValueError, match="feasibility|reassess"):
        build()
    assert len(seen) == 2


def test_cli_saves_operator_handoff_and_refuses_automatic_build(tmp_path, capsys):
    def model(request):
        if "-feasibility-" in request.request_id:
            return plan(step("compare", "boundary_release_comparison"))
        return assessment("harmonization_package")

    backend = MockReasoningBackend(model)
    session = collected(Elicitation(tmp_path, backend), "harmonization_package")
    arguments = ["intake", "--workspace", str(tmp_path)]
    assert main([*arguments, "feasibility", session.session_id, "--authorize-external-transfer"],
                reasoning_backend=backend) == 0
    assert "operator_assisted" in capsys.readouterr().out
    assert main([*arguments, "build", session.session_id, "--project-name", "Fictional",
                 "--output", str(tmp_path / "candidate"), "--authorize-external-transfer"],
                reasoning_backend=backend) == 1
    assert "feasibility" in capsys.readouterr().err
    assert not (tmp_path / "candidate").exists()


def test_invalid_planning_attempt_consumes_budget_without_clearing_intent(tmp_path):
    engine = Elicitation(tmp_path, MockReasoningBackend(assessment()))
    session = engine.start(IntakeInput(project_id="fixture", workflow_id="report", objective="Produce observations.",
                                      limits=IntakeLimits(max_feasibility_calls=1)))
    assessed = engine.advance(session.session_id, authorized=True)
    with pytest.raises(ValueError, match="planning failed"):
        engine.assess_feasibility(session.session_id, authorized=True)
    saved = engine.load(session.session_id)
    assert saved.pending_call is None and saved.feasibility_calls == 1
    assert saved.assessment == assessed.assessment and saved.reasoning_calls == 1
    with pytest.raises(ValueError, match="budget"):
        engine.assess_feasibility(session.session_id, authorized=True)


def test_evidence_route_revision_rechecks_the_graph_without_authorizing_execution(tmp_path):
    def model(request):
        if "-feasibility-" in request.request_id:
            return plan(step("parse", "document_parsing"), step("read", "evidence_extraction", "parse"))
        return assessment()

    engine = Elicitation(tmp_path, MockReasoningBackend(model))
    assessed = collected(engine)
    original = engine.assess_feasibility(assessed.session_id, authorized=True)
    revised = engine.set_evidence_route(original.session_id, "live", revision=original.revision)

    report = engine.current_feasibility(revised)
    assert report is not None and report.verdict == "pilot_ready"
    assert report.proposal.evidence_mode == "live"
    assert [item.step.capability_id for item in report.steps] == [
        "information_discovery", "information_acquisition", "document_parsing", "evidence_extraction",
    ]
    assert report.steps[2].step.depends_on == (report.steps[1].step.step_id,)
    assert report.steps[-1].step == original.feasibility.steps[-1].step
    assert revised.feasibility_calls == original.feasibility_calls
    assert revised.intent.allow_live_evidence is False
    assert any(item.kind == "authorization" and not item.blocking for item in report.findings)


def test_assessment_suggests_observations_when_optional_deliverables_are_blank(tmp_path):
    result = assessment()
    result.update(deliverables=[], operations=["evidence_extraction"])
    engine = Elicitation(tmp_path, MockReasoningBackend(result))
    started = engine.start(IntakeInput(project_id="scientific-project", workflow_id="report", objective="Read measurements."))
    assessed = engine.advance(started.session_id, authorized=True)
    assert assessed.assessment.deliverables == ("observations",)
    assert assessed.readiness == "ready_for_candidate"


def test_stage_feedback_is_reviewable_and_applies_against_its_own_revision(tmp_path):
    from hikari.initialization.workflow_feedback import WorkflowAssistant

    def model(request):
        if "-feedback-" in request.request_id:
            return {"message": "Add discovery and retrieval before parsing.",
                    "edit": {"kind": "evidence_route", "route": "live"}}
        if "-feasibility-" in request.request_id:
            return plan(step("parse", "document_parsing"), step("read", "evidence_extraction", "parse"))
        return assessment()

    engine = Elicitation(tmp_path, MockReasoningBackend(model))
    prior = engine.assess_feasibility(collected(engine).session_id, authorized=True)
    assistant = WorkflowAssistant(engine)
    with pytest.raises(ValueError, match="authorize"):
        assistant.discuss(prior.session_id, revision=prior.revision, stage="plan", step_id="parse",
                          message="I expected web calls to find sources.", authorized=False)
    reply = assistant.discuss(prior.session_id, revision=prior.revision, stage="plan", step_id="parse",
                              message="I expected web calls to find sources.", authorized=True)
    turn = reply.feedback_turns[-1]
    assert reply.intent.evidence_route is None
    assert engine.current_feasibility(reply) == prior.feasibility
    with pytest.raises(ValueError, match="latest"):
        assistant.apply(prior.session_id, revision=prior.revision, turn_id=turn.turn_id)
    applied = assistant.apply(prior.session_id, revision=reply.revision, turn_id=turn.turn_id)
    assert applied.feedback_turns[-1].applied
    assert applied.intent.evidence_route == "live"
    assert applied.intent.allow_live_evidence is False
    assert engine.current_feasibility(applied).proposal.evidence_mode == "live"


@pytest.mark.parametrize("back_edge", [False, True])
def test_workflow_chat_stages_a_verified_graph_revision(tmp_path, back_edge):
    from hikari.initialization.workflow_feedback import WorkflowAssistant

    original = plan(step("parse", "document_parsing"), step("read", "evidence_extraction", "parse"))
    revised = plan(
        step("parse", "document_parsing", *(("check",) if back_edge else ())),
        step("read", "evidence_extraction", "parse"),
        step("check", "scientific_validation", "read"),
    )

    def model(request):
        if "-feedback-" in request.request_id:
            assert request.context["current_plan"]["proposal"] == original
            return {"message": "Here is the revised plan.",
                    "edit": {"kind": "workflow_proposal", "proposal": revised}}
        if "-feasibility-" in request.request_id:
            return original
        return assessment()

    engine = Elicitation(tmp_path, MockReasoningBackend(model))
    before = engine.assess_feasibility(collected(engine).session_id, authorized=True)
    assistant = WorkflowAssistant(engine)
    discussed = assistant.discuss(before.session_id, revision=before.revision, stage="plan",
                                  message="Add validation and show the revised plan.", authorized=True)
    turn = discussed.feedback_turns[-1]
    assert engine.current_feasibility(discussed) == before.feasibility
    assert turn.plan_review.proposal == ProposedWorkflow.model_validate(revised)
    if back_edge:
        assert turn.plan_review.verdict == "blocked"
        assert turn.reply.edit is None
        with pytest.raises(ValueError, match="suggestion"):
            assistant.apply(before.session_id, revision=discussed.revision, turn_id=turn.turn_id)
        return

    assert turn.plan_review.verdict == "pilot_ready"
    saved = assistant.apply(before.session_id, revision=discussed.revision, turn_id=turn.turn_id)
    report = engine.current_feasibility(saved)
    assert report.proposal == turn.plan_review.proposal
    assert report.basis_sha256 != before.feasibility.basis_sha256
    assert saved.intent == before.intent
    assert saved.feasibility_calls == before.feasibility_calls
    assert saved.feedback_turns[-1].applied


def test_workflow_feedback_excludes_prior_turns_after_a_file_becomes_local(tmp_path):
    from hikari.initialization.workflow_feedback import WorkflowAssistant

    contexts = []

    def reply(request):
        contexts.append(request.context)
        return {"message": "Answer about the selected materials."}

    engine = Elicitation(tmp_path, MockReasoningBackend(reply))
    session = engine.start(IntakeInput(project_id="observations", workflow_id="report", objective="Review documents."))
    session = engine.attach(session.session_id, IntakeResource(
        name="previously-allowed.txt", transfer_allowed=True, roles=("context",),
    ), b"Context")
    assistant = WorkflowAssistant(engine)
    first = assistant.discuss(session.session_id, revision=session.revision, stage="materials",
                              message="Explain previously-allowed.txt.", authorized=True)
    restricted = engine.set_transfer(first.session_id, (first.resources[0].resource_id,),
                                     revision=first.revision, transfer_allowed=False)
    assistant.discuss(restricted.session_id, revision=restricted.revision, stage="materials",
                      message="What else is available?", authorized=True)
    assert contexts[0]["resources"][0]["path"] == "previously-allowed.txt"
    assert contexts[1]["resources"] == []
    assert contexts[1]["recent_discussion"] == []


def test_scope_reply_does_not_offer_an_unchanged_file_role(tmp_path):
    from hikari.initialization.workflow_feedback import WorkflowAssistant

    payload = assessment()
    payload["issues"] = [{
        "issue_id": "derived-result", "dimension": "scientific_methodology", "knowledge_type": "methodological",
        "requirement": "Apply a supplied rule.", "question": "Which rule determines readiness?",
        "why": "Readiness is a derived judgment.", "severity": "blocking", "stage": "before_pilot", "impact": 80,
        "alternatives": [{"interpretation": "Measure", "consequence": "Report a value."},
                         {"interpretation": "Derive", "consequence": "Apply the supplied rule."}],
    }]

    def model(request):
        if "-feedback-" not in request.request_id:
            return payload
        return {"message": "We can collect the measured values first.", "decision": "out_of_scope",
                "decision_text": "Leave the derived rule outside this pilot.",
                "edit": {"kind": "resource_role", "resource_id": request.context["resources"][0]["resource_id"],
                         "role": "context"}}

    engine = Elicitation(tmp_path, MockReasoningBackend(model))
    prior = engine.start(IntakeInput(project_id="measurements", workflow_id="report", objective="Report values."))
    prior = engine.attach(prior.session_id, IntakeResource(
        name="context.txt", roles=("context",), transfer_allowed=True,
    ), b"Record the measured values.")
    prior = engine.advance(prior.session_id, authorized=True)
    assistant = WorkflowAssistant(engine)
    proposed = assistant.discuss(prior.session_id, revision=prior.revision, stage="outputs",
                                  message="Leave the derived rule outside this pilot.",
                                  question_id="derived-result", authorized=True)
    assert proposed.responses == ()
    assert proposed.unresolved == prior.unresolved
    assert proposed.feedback_turns[-1].reply.edit is None
    assert engine.brief(prior.session_id).responses == ()
    updated = assistant.confirm(prior.session_id, revision=proposed.revision, turn_id=proposed.feedback_turns[-1].turn_id,
                                question_id="derived-result", text="Exclude the derived readiness rule from the pilot.")
    assert updated.responses[-1].disposition == "out_of_scope"
    assert updated.responses[-1].text == "Exclude the derived readiness rule from the pilot."
    assert engine.brief(prior.session_id).responses == updated.responses
    assert updated.assessed_resource_ids == prior.assessed_resource_ids


def test_reopening_legacy_chat_does_not_trust_automatic_scientific_decisions(tmp_path):
    issue = {
        "issue_id": "calibration", "dimension": "scientific_semantics", "knowledge_type": "semantic",
        "requirement": "Choose a calibration.", "question": "Which calibration should be used?",
        "why": "Calibration affects comparability.", "severity": "blocking", "stage": "before_candidate", "impact": 80,
        "alternatives": [{"interpretation": "Absolute", "consequence": "Use absolute readings."},
                         {"interpretation": "Relative", "consequence": "Use reference-adjusted readings."}],
    }
    engine = Elicitation(tmp_path, MockReasoningBackend({**assessment(), "issues": [issue, {
        **issue, "issue_id": "rounding", "question": "How should values be rounded?",
    }]}))
    current = collected(engine)
    explicit = ScientistResponse(issue_id="rounding", disposition="confirm", text="Keep the reported precision.")
    current = engine.respond(current.session_id, explicit)
    unsafe = ScientistResponse(issue_id="calibration", disposition="confirm", text="What calibration was previously used?")
    legacy_turn = WorkflowFeedbackTurn.model_validate({
        "turn_id": "feedback-legacy", "stage": "materials", "answered_issue_id": unsafe.issue_id,
        "message": unsafe.text, "reply": {"message": "I found two calibrations.", "decision": "confirm"},
        "review_revision": current.revision + 1, "transfer_scope_revision": 0,
    })
    automatic = current.model_copy(update={"revision": current.revision + 1,
                                           "responses": (*current.responses, unsafe), "feedback_turns": (legacy_turn,)})
    # Reassessment used the auto-saved response, and the discussion later rolled out of the visible Chat window.
    latest = automatic.model_copy(update={"revision": automatic.revision + 1, "unresolved": (),
                                         "feedback_turns": (), "input_changed": False})
    with sqlite3.connect(tmp_path / "intake.sqlite3") as connection:
        for event, saved in (("workflow_feedback_recorded", automatic), ("assessment_recorded", latest)):
            connection.execute("INSERT INTO intake_revision (session_id, revision, event, snapshot) VALUES (?, ?, ?, ?)",
                               (saved.session_id, saved.revision, event,
                                saved.model_dump_json(exclude={"feedback_decision_schema"})))

    reopened = engine.load(current.session_id)
    assert reopened.responses == (explicit,)
    assert reopened.input_changed
    assert [item.issue_id for item in reopened.unresolved] == ["calibration"]
    assert engine.brief(current.session_id).responses == (explicit,)
    history = engine.load(current.session_id, automatic.revision)
    assert history.feedback_turns[-1].answered_issue_id is None
    assert history.feedback_turns[-1].reply.message == "I found two calibrations."


def test_confirmed_output_design_parks_only_the_selected_issue(tmp_path):
    from hikari.projects.output_design import OutputDesign

    output = assessment()
    issue = {
        "issue_id": "derived-result", "dimension": "scientific_methodology", "knowledge_type": "methodological",
        "requirement": "Apply a supplied rule.", "question": "Which rule determines readiness?",
        "why": "Readiness is a derived judgment.", "severity": "blocking", "stage": "before_pilot", "impact": 80,
        "alternatives": [{"interpretation": "Measure", "consequence": "Report a value."},
                         {"interpretation": "Derive", "consequence": "Apply the supplied rule."}],
    }
    output["issues"] = [issue, {**issue, "issue_id": "different-question", "question": "Which population is measured?"}]
    output["resource_requests"] = [{
        "request_id": "rule-file", "roles": ["scientific_policy"], "description": "Provide the rule.",
        "reason": "Used to score readiness.", "minimum_scope": "One rule.", "related_issue_ids": ["derived-result"],
    }]
    engine = Elicitation(tmp_path, MockReasoningBackend(output))
    session = collected(engine)
    design = OutputDesign.model_validate({
        "entity_id_column": "station_id", "fields": [{"name": "reading", "data_type": "number"}],
        "scope_note": "Collect readings. Leave the derived decision outside scope.",
    })
    updated = engine.confirm_output_design(session.session_id, design, revision=session.revision,
                                           out_of_scope_issue_ids=("derived-result",))
    assert updated.intent.output_design == design and not updated.input_changed
    assert [i.issue_id for i in updated.unresolved] == ["different-question"]
    assert updated.responses[-1].disposition == "out_of_scope"
    assert not engine.resource_requests(updated)


def test_live_plan_accepts_builtin_binding_with_run_launch_parameters(tmp_path):
    engine = Elicitation(tmp_path, MockReasoningBackend(assessment()))
    session = collected(engine)
    session = engine.set_evidence_route(session.session_id, "live", revision=session.revision)
    proposal = ProposedWorkflow.model_validate(plan(
        step("bind", "task_binding"), step("search", "information_discovery", "bind"),
        step("retrieve", "information_acquisition", "search"), step("parse", "document_parsing", "retrieve"),
        step("extract", "evidence_extraction", "parse"), evidence_mode="live",
    ))
    report = verify_workflow_plan(session, proposal)
    assert report.verdict == "pilot_ready"
    assert report.steps[0].execution == "compiled"
    assert [
        (item.kind, item.blocking) for item in report.findings if item.step_id == "bind"
    ] == [("missing_input", False)]
    recorded = report.model_copy(update={"verdict": "blocked", "findings": ()})
    current = engine.current_feasibility(session.model_copy(update={"feasibility": recorded}))
    assert current == report

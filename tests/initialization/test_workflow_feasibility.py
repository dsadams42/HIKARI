import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.cli import main
from hikari.initialization.elicitation import Elicitation, IntakeInput
from hikari.initialization.elicitation_models import IntakeLimits, IntakeResource
from hikari.initialization.guided import build_guided_workflow
from hikari.initialization.workflow_feasibility import verify_workflow_plan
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

"""Capture bounded live intake traces from fictional portfolio material only."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from pydantic import TypeAdapter

from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.evaluation.elicitation import ElicitationTreatment, RuntimeInformation, treatment_context
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import IntakeInput, IntakeLimits, IntakeResource, Role, ScientistResponse


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--treatment", choices=("I0", "I4"), required=True)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--decision", action="append", default=[], metavar="ISSUE_ID=ANSWER_ID")
    parser.add_argument("--resource", action="append", default=[], metavar="ITEM_ID=RESOURCE_ROLE")
    parser.add_argument("--authorize-codex", action="store_true")
    args = parser.parse_args()
    if not args.authorize_codex:
        parser.error("Use --authorize-codex to send the selected fictional material to Codex.")
    if args.treatment == "I0" and (args.decision or args.resource):
        parser.error("I0 sends an objective only.")

    rows = TypeAdapter(tuple[RuntimeInformation, ...]).validate_json(
        Path(__file__).with_name("portfolio.json").read_bytes()
    )
    case = next((row for row in rows if row.scenario_id == args.scenario and row.synthetic), None)
    if case is None:
        parser.error("Select one fictional portfolio scenario.")
    treatment = ElicitationTreatment(args.treatment)
    decisions = dict(item.split("=", 1) for item in args.decision)
    resources = dict(item.split("=", 1) for item in args.resource)
    if len(decisions) > 3 or len(resources) > 3:
        parser.error("Disclose no more than three clarification answers and three resources.")
    root = args.workspace.resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[3]):
        parser.error("Place the live workspace outside the repository, away from held-out references.")
    store = Elicitation(root / "intake", CodexCliBackend(CodexCliConfig(
        scratch_root=root / "codex-scratch", external_transfer_authorized=True, timeout_seconds=90,
    )))
    neutral_project_id = "fictional-elicitation"
    sessions = store.sessions(neutral_project_id)
    existing = sessions[0] if sessions else None
    initial_capture = root / "round-1.json"
    if existing is not None:
        if not initial_capture.is_file():
            parser.error("Use a separate workspace for each treatment. This workspace has an interrupted initial capture.")
        first = json.loads(initial_capture.read_text(encoding="utf-8"))
        if first["treatment"] != args.treatment or first["scenario_id"] != case.scenario_id:
            parser.error("Use a separate workspace for each scenario and treatment.")
    if existing is not None and (existing.reasoning_calls != 1 or not (decisions or resources)):
        parser.error("Only one guided reassessment is allowed per workspace.")
    if existing is None and (decisions or resources):
        parser.error("Capture an initial assessment before disclosing answers or resources.")

    budget = 2
    view = treatment_context(treatment, case, max_reasoning_calls=budget, reveal=(*decisions.values(), *resources))
    if any(item.kind == "demonstration" for item in view.information):
        parser.error("This live capture runner supports objective-driven cases.")
    objective = next(item.content for item in view.information if item.kind == "objective")
    context = "\n".join(item.content for item in view.information if item.kind == "context")
    materials = {item.item_id: item for item in view.information}
    session = existing or store.start(IntakeInput(
        project_id=neutral_project_id, workflow_id="workflow-one", objective=objective, context=context,
        limits=IntakeLimits(max_reasoning_calls=budget),
    ))
    question_ids = [item.issue_id for item in session.questions]
    request_ids = [item.request_id for item in store.resource_requests(session)]
    if any(key not in question_ids for key in decisions):
        parser.error("Disclose answers only for currently displayed questions.")
    for issue, item_id in decisions.items():
        answer = materials[item_id]
        if answer.kind != "answer":
            parser.error("Clarification decisions must reveal a scientist answer.")
        session = store.respond(session.session_id, ScientistResponse(
            issue_id=issue, disposition="confirm", text=answer.content, actor="synthetic-reviewer",
        ))
    for item_id, role in resources.items():
        item = materials[item_id]
        if item.kind != "resource":
            parser.error("Resource attachments must reveal a resource.")
        selected_role = TypeAdapter(Role).validate_python(role)
        request = next((
            request for request in store.resource_requests(session) if selected_role in request.roles
        ), None)
        if request is None:
            parser.error("Disclose resources only for a matching displayed request.")
        session = store.attach(session.session_id, IntakeResource(
            name=f"{item_id}.txt", roles=(selected_role,), transfer_allowed=True, request_id=request.request_id,
        ), item.content.encode("utf-8"))
    start = time.monotonic()
    try:
        session = store.advance(session.session_id, authorized=True)
    except ValueError as exc:
        session = store.load(session.session_id)
        error = str(exc)
    else:
        error = None
    payload = {
        "scenario_id": case.scenario_id,
        "treatment": treatment.value,
        "synthetic": True,
        "runtime_seconds": time.monotonic() - start,
        "exposures": [item.model_dump(mode="json") for item in view.exposures],
        "prior_questions": question_ids,
        "prior_resource_requests": request_ids,
        "scripted_clarifications": decisions,
        "scripted_resources": resources,
        "session": session.model_dump(mode="json"),
        "failure": error,
        "history": store.history(session.session_id),
    }
    destination = root / f"round-{session.reasoning_calls}.json"
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(destination)
    if error:
        parser.exit(1, f"{error}\n")
    for question in session.questions:
        print(f"{question.issue_id} [{question.severity}]: {question.question}")
    for request in store.resource_requests(session):
        print(f"{request.request_id} [{', '.join(request.roles)}]: {request.description}")


if __name__ == "__main__":
    main()

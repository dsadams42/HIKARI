import sqlite3

import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import IntakeInput, IntakeResource, ScientistResponse


def _start(engine, workflow="methods"):
    return engine.start(IntakeInput(
        project_id="sample", workflow_id=workflow, objective="Compare methods.",
    ))


def _issue(issue_id, text):
    return {
        "issue_id": issue_id, "dimension": "scientific_methodology",
        "knowledge_type": "methodological", "requirement": text, "question": text,
        "why": "The method affects comparisons.", "severity": "blocking", "impact": 90,
        "alternatives": [
            {"interpretation": "Use individual records.", "consequence": "Show record-level differences."},
            {"interpretation": "Use groups.", "consequence": "Show group-level differences."},
        ],
    }


@pytest.mark.parametrize("bulk", [False, True])
def test_revoke_clears_source_derived_assessment_and_later_responses(tmp_path, bulk):
    quote = "Distinctive scientific phrase from selected source."
    requests = []

    def reason(request):
        requests.append(request)
        inventory = request.context["resource_inventory"]
        return {
            "understanding": quote if inventory else "Compare methods.",
            "deliverables": ["observations"], "operations": [],
            "requirements": [{
                "requirement_id": "selected-method", "dimension": "scientific_methodology",
                "statement": quote, "origin": "model_proposal", "knowledge_type": "methodological",
                "scope": "workflow", "supporting_refs": [inventory[0]["resource_id"]],
            }] if inventory else [],
            "issues": [_issue("source-choice", quote)] if inventory else [_issue(
                "independent-choice", "Which comparison unit should we use?"
            )],
            "resource_requests": [], "acceptance_checks": [quote] if inventory else [],
        }

    engine = Elicitation(tmp_path, MockReasoningBackend(reason))
    session = _start(engine)
    session = engine.advance(session.session_id, authorized=True)
    session = engine.respond(session.session_id, ScientistResponse(
        issue_id="independent-choice", disposition="confirm", text="Compare one record at a time.",
    ))
    session = engine.attach(session.session_id, IntakeResource(
        name="source.txt", roles=("context",), transfer_allowed=True,
    ), quote.encode())
    session = engine.advance(session.session_id, authorized=True)
    source, = session.resources
    assessed_revision = session.revision
    session = engine.respond(session.session_id, ScientistResponse(
        issue_id="source-choice", disposition="confirm", text=quote,
    ))
    # The source has already influenced the assessment even after it is queued for a new review.
    session = engine.classify(session.session_id, source.resource_id, ("data_dictionary",), transfer_allowed=True)
    assert source.resource_id in session.pending_resource_ids
    if bulk:
        session = engine.set_transfer(
            session.session_id, (source.resource_id,), transfer_allowed=False, revision=session.revision,
        )
    else:
        session = engine.classify(
            session.session_id, source.resource_id, ("context",), transfer_allowed=False,
        )
    session = engine.advance(session.session_id, authorized=True)
    assert quote not in requests[-1].model_dump_json()
    assert "Compare one record at a time." in requests[-1].model_dump_json()
    assert requests[-1].context["previous_assessment"] is None
    assert [response.issue_id for response in session.responses] == ["independent-choice"]
    assert session.transfer_scope_revision < session.revision
    assert engine.load(session.session_id, assessed_revision).assessment.understanding == quote
    with pytest.raises(ValueError):
        engine.approved_content(source)


def test_revoke_unreviewed_file_preserves_current_understanding(tmp_path):
    def reason(request):
        return {
            "understanding": "Compare methods.", "deliverables": ["observations"], "operations": [],
            "requirements": [], "issues": [], "resource_requests": [], "acceptance_checks": [],
        }

    engine = Elicitation(tmp_path, MockReasoningBackend(reason))
    session = _start(engine)
    session = engine.advance(session.session_id, authorized=True)
    original = session.assessment
    session = engine.attach(session.session_id, IntakeResource(
        name="new.txt", roles=("context",), transfer_allowed=True,
    ), b"New resource has not been shared.")
    source, = session.resources
    session = engine.set_transfer(
        session.session_id, (source.resource_id,), transfer_allowed=False, revision=session.revision,
    )
    assert session.assessment == original


def test_withdrawing_a_file_linked_in_a_response_invalidates_earlier_batch_context(tmp_path):
    quote = "Distinct scientist note from a file outside the first batch."
    requests = []

    def reason(request):
        requests.append(request)
        return {
            "understanding": quote if quote in request.model_dump_json() else "Compare methods.",
            "deliverables": ["observations"], "operations": [], "requirements": [],
            "issues": [_issue("unit", "Which unit should we compare?")],
            "resource_requests": [], "acceptance_checks": [],
        }

    engine = Elicitation(tmp_path, MockReasoningBackend(reason))
    session = engine.advance(_start(engine).session_id, authorized=True)
    for index in range(61):
        session = engine.attach(session.session_id, IntakeResource(
            name=f"reference-{index}.txt", roles=("context",), transfer_allowed=True,
        ), str(index).encode())
    outside_batch = session.resources[-1].resource_id
    session = engine.respond(session.session_id, ScientistResponse(
        issue_id="unit", disposition="resource", text=quote, resource_id=outside_batch,
    ))
    session = engine.advance(session.session_id, authorized=True)
    assert session.pending_resource_ids == (outside_batch,) and session.assessment.understanding == quote
    session = engine.set_transfer(session.session_id, (outside_batch,), transfer_allowed=False, revision=session.revision)
    assert session.assessment is None
    engine.advance(session.session_id, authorized=True)
    assert quote not in requests[-1].model_dump_json()


def test_opening_legacy_withdrawal_clears_its_retained_assessment(tmp_path):
    quote = "Source language inherited from an earlier intake revision."
    payloads = []

    def reason(request):
        payloads.append(request)
        return {
            "understanding": quote if len(payloads) == 1 else "Compare methods.",
            "deliverables": ["observations"], "operations": [], "requirements": [], "issues": [],
            "resource_requests": [], "acceptance_checks": [],
        }

    engine = Elicitation(tmp_path, MockReasoningBackend(reason))
    session = _start(engine)
    session = engine.attach(session.session_id, IntakeResource(
        name="source.txt", roles=("context",), transfer_allowed=True,
    ), quote.encode())
    session = engine.advance(session.session_id, authorized=True)
    source, = session.resources
    withdrawn = source.model_copy(update={"resource": source.resource.model_copy(update={"transfer_allowed": False})})
    old_revision = session.model_copy(update={
        "revision": session.revision + 1, "resources": (withdrawn,), "input_changed": True, "assessed_resource_ids": (),
    })
    # Earlier releases saved the file as local while keeping the source-derived understanding.
    with sqlite3.connect(tmp_path / "intake.sqlite3") as connection:
        connection.execute("PRAGMA user_version = 0")
        connection.execute("""
            INSERT INTO intake_revision (session_id, revision, event, snapshot) VALUES (?, ?, ?, ?)
        """, (session.session_id, old_revision.revision, "resource_eligibility_changed",
              old_revision.model_dump_json(exclude={"transfer_scope_revision"})))
    reopened = Elicitation(tmp_path, MockReasoningBackend(reason))
    assert reopened.load(session.session_id, old_revision.revision).assessment.understanding == quote
    assert reopened.load(session.session_id).assessment is None
    reopened.advance(session.session_id, authorized=True)
    assert quote not in payloads[-1].model_dump_json()


def test_confirming_unclassified_preview_requires_matching_source_proposal(tmp_path):
    quote = "Compare one record at a time."

    def reason(request):
        first, second = request.context["resource_inventory"]
        return {
            "understanding": "Compare methods.", "deliverables": ["observations"], "operations": [],
            "requirements": [], "issues": [_issue("unit", "Which unit should we compare?")],
            "resource_requests": [], "acceptance_checks": [],
            "proposed_resolutions": [{
                "issue_id": "unit", "resource_id": first["resource_id"], "proposed_answer": quote,
                "supporting_excerpt": quote,
            }],
        }

    engine = Elicitation(tmp_path, MockReasoningBackend(reason))
    session = _start(engine)
    session = engine.attach(session.session_id, IntakeResource(name="statement.txt", transfer_allowed=True), quote.encode())
    session = engine.attach(session.session_id, IntakeResource(name="alternative.txt", transfer_allowed=True), b"Compare groups.")
    session = engine.advance(session.session_id, authorized=True)
    source, unrelated = session.resources
    reaction = ScientistResponse(issue_id="unit", disposition="confirm", text=quote, resource_id=unrelated.resource_id)
    with pytest.raises(ValueError):
        engine.respond(session.session_id, reaction)
    session = engine.respond(session.session_id, reaction.model_copy(update={"resource_id": source.resource_id}))
    assert session.responses[-1].resource_id == source.resource_id


def test_partition_correction_moves_all_identical_records_to_isolated_storage(tmp_path):
    engine = Elicitation(tmp_path)
    session = _start(engine)
    content = b"Unshared synthetic reference."
    for folder in ("first", "second"):
        session = engine.attach(session.session_id, IntakeResource(
            name="reference.txt", source_path=f"{folder}/reference.txt", transfer_allowed=True,
        ), content)
    ids = tuple(record.resource_id for record in session.resources)
    with pytest.raises(ValueError, match="copies"):
        engine.correct_resource_partition(
            session.session_id, ids[:1], role="holdout_reference", revision=session.revision,
        )
    correction = engine.correct_resource_partition(
        session.session_id, ids, role="holdout_reference", revision=session.revision,
    )
    assert all(record.resource.roles == ("holdout_reference",) for record in correction.resources)
    assert all(not record.resource.transfer_allowed for record in correction.resources)
    assert list((tmp_path / "resources").glob("*.bin")) == []
    stored, = (tmp_path / "isolated-references").glob("*.bin")
    assert stored.read_bytes() == content
    history = engine.load(session.session_id, session.revision)
    assert history.resources[0].resource.transfer_allowed
    with pytest.raises(ValueError):
        engine.approved_content(history.resources[0])
    sibling = _start(engine, "different")
    with pytest.raises(ValueError, match="access partition"):
        engine.attach(sibling.session_id, IntakeResource(name="renamed.txt"), content)
    with pytest.raises(ValueError, match="evaluation"):
        engine.correct_resource_partition(
            session.session_id, ids, role=None, revision=correction.revision,
        )
    isolated = engine.correct_resource_partition(
        session.session_id, ids, role="operational_config", revision=correction.revision,
    )
    with pytest.raises(ValueError, match="evaluation"):
        engine.correct_resource_partition(
            session.session_id, ids, role=None, revision=isolated.revision,
        )


def test_operational_only_content_can_be_corrected_to_local_unclassified(tmp_path):
    engine = Elicitation(tmp_path)
    session = _start(engine)
    session = engine.attach(session.session_id, IntakeResource(
        name="notes.txt", roles=("operational_config",), transfer_allowed=True,
    ), b"Unshared synthetic observations.")
    original, = session.resources
    corrected = engine.correct_resource_partition(
        session.session_id, (original.resource_id,), role=None, revision=session.revision,
    )
    record, = corrected.resources
    assert not record.resource.roles
    assert not record.eligible_for_reasoning
    assert record.sha256 == original.sha256
    assert list((tmp_path / "isolated-references").glob("*.bin")) == []
    classified = engine.classify(session.session_id, record.resource_id, ("context",), transfer_allowed=True)
    assert engine.approved_content(classified.resources[0]) == b"Unshared synthetic observations."


def test_partition_correction_checks_prior_exposure_and_cross_intake_history(tmp_path):
    engine = Elicitation(tmp_path, MockReasoningBackend({
        "understanding": "Compare methods.", "deliverables": ["observations"], "operations": [],
        "requirements": [], "issues": [], "resource_requests": [], "acceptance_checks": [],
    }))
    session = _start(engine)
    shared = engine.attach(session.session_id, IntakeResource(
        name="shared.txt", roles=("context",), transfer_allowed=True,
    ), b"Already available to the provider.")
    shared = engine.advance(session.session_id, authorized=True)
    shared_record, = shared.resources
    shared = engine.set_transfer(
        session.session_id, (shared_record.resource_id,), transfer_allowed=False, revision=shared.revision,
    )
    with pytest.raises(ValueError, match="reasoning"):
        engine.correct_resource_partition(
            shared.session_id, (shared_record.resource_id,), role="holdout_reference", revision=shared.revision,
        )

    duplicate_content = b"Local material registered in two intakes."
    sibling = _start(engine, "different")
    sibling = engine.attach(sibling.session_id, IntakeResource(name="sibling.txt"), duplicate_content)
    prior_record, = sibling.resources
    engine.replace_resource(sibling.session_id, prior_record.resource_id, b"Fresh local material.", revision=sibling.revision)
    session = engine.attach(session.session_id, IntakeResource(name="local.txt"), duplicate_content)
    with pytest.raises(ValueError, match="another intake"):
        engine.correct_resource_partition(
            session.session_id, (session.resources[-1].resource_id,), role="operational_config",
            revision=session.revision,
        )


def test_replace_resource_preserves_path_for_recovery_without_reusing_transfer(tmp_path):
    engine = Elicitation(tmp_path)
    session = _start(engine)
    original = IntakeResource(name="books.xlsx", source_path="archive/books.xlsx",
                              roles=("data_dictionary",), transfer_allowed=True)
    session = engine.attach(session.session_id, original, b"broken bytes")
    source, = session.resources
    with pytest.raises(ValueError, match="latest revision"):
        engine.replace_resource(session.session_id, source.resource_id, b"updated bytes", revision=session.revision - 1)
    replacement = engine.replace_resource(
        session.session_id, source.resource_id, b"updated bytes", revision=session.revision,
    )
    record, = replacement.resources
    assert record.resource.source_path == original.source_path
    assert record.resource.roles == original.roles
    assert not record.eligible_for_reasoning
    assert record.resource_id != source.resource_id
    assert record.sha256 != source.sha256
    assert engine.load(session.session_id, session.revision).resources == (source,)
    with pytest.raises(ValueError):
        engine.approved_content(source)
    replacement = engine.set_transfer(
        session.session_id, (record.resource_id,), transfer_allowed=True, revision=replacement.revision,
    )
    assert engine.approved_content(replacement.resources[0]) == b"updated bytes"

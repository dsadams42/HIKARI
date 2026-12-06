from __future__ import annotations

import json

import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.evaluation.scientific_review import (
    IndependentScientificEvaluator,
    ReviewAbstention,
    ReviewCase,
    ReviewClaim,
    ReviewEvidence,
    ReviewRequirement,
    ScientificReviewContext,
    ScientificSubmission,
)


def sample_case():
    return ReviewCase(
        case_id="case-one",
        task_objective="Find the reported attendance and preserve qualification.",
        requirements=(ReviewRequirement(requirement_id="attendance", definition="Attendance",
                                        required_fields=("entity", "qualifier")),),
        evidence=(ReviewEvidence(evidence_id="source-1", source_url="https://example.org/event",
                                 locator="paragraph 1", excerpt="The club welcomed at least 40 guests."),),
    )


def sample_submission(value=40, qualifier="lower bound", quote="at least 40 guests"):
    return ScientificSubmission(
        submission_id="production",
        claims=(ReviewClaim(claim_id="claim-one", requirement_id="attendance", value=value,
                            entity="club", unit="people", qualifier=qualifier,
                            evidence=({"evidence_id": "source-1", "quote": quote},)),),
        abstentions=(ReviewAbstention(abstention_id="abstention-one", requirement_id="attendance",
                                     reason="No count available"),),
    )


def response(req):
    source = {"evidence_id": "source-1", "quote": "at least 40 guests"}
    if "reconstruct-" in req.request_id:
        serialized = req.model_dump_json()
        assert "bad-value-marker" not in serialized
        assert "production" not in req.context
        assert "submission" not in req.context
        assert not req.available_tools and req.prior_reasoning_state is None
        return {"findings": [{"finding_id": "f1", "requirement_id": "attendance", "status": "supported",
                              "value": 40, "entity": "club", "unit": "people", "qualifier": "lower bound",
                              "evidence": [source], "rationale": "Threshold explicitly stated."}]}
    if "judge-" in req.request_id:
        assert "execution_trace" not in req.context and "configuration" not in req.context
        return {"claims": [{"claim_id": "claim-one", "finding_id": "f1", "record_disposition": "accepted",
                            "rationale": "Matches the reconstruction."}],
                "abstentions": [{"abstention_id": "abstention-one", "disposition": "appropriate",
                                 "rationale": "Model proposes withholding."}]}
    assert "configuration" in req.context and "execution_trace" in req.context
    return {"feedback": [{"feedback_id": "feedback-1", "requirement_id": "attendance",
                          "observed_failure": "Withheld available evidence.", "cause_class": "learned_configuration",
                          "cause_confidence": "established", "evidence_refs": ["claim-one"],
                          "trace_refs": ["stage-1"], "suggested_improvement": "Retain the source threshold."}]}


def evaluator(responder=response):
    context = ScientificReviewContext(context_id="reviewer", version="1.0")
    return IndependentScientificEvaluator(MockReasoningBackend(responder), context, expected_context_digest=context.digest)


def test_reconstruction_is_sealed_before_comparison_and_cannot_be_substituted(tmp_path):
    case = sample_case()
    service = evaluator()
    with pytest.raises(FileNotFoundError):
        service.judge(case, sample_submission(), tmp_path)
    reconstruction = service.reconstruct(case, tmp_path)
    assert reconstruction.findings[0].value == 40
    assert (tmp_path / "reconstruction.json").exists()
    with pytest.raises(FileExistsError):
        service.reconstruct(case, tmp_path)
    seal = tmp_path / "reconstruction.json"
    tampered = json.loads(seal.read_text())
    tampered["findings"][0]["value"] = 900
    seal.write_text(json.dumps(tampered))
    with pytest.raises(ValueError, match="seal"):
        service.judge(case, sample_submission("bad-value-marker"), tmp_path)


@pytest.mark.parametrize(("value", "qualifier", "quote", "expected"), [
    (40, "lower bound", "at least 40 guests", "accepted_with_qualification"),
    (900, "lower bound", "at least 40 guests", "rejected"),
    (40, "exact", "at least 40 guests", "partial_scientifically_useful"),
    (40, "lower bound", "40 people attended exactly", "rejected"),
])
def test_deterministic_checks_gate_scientific_claims_and_abstentions(tmp_path, value, qualifier, quote, expected):
    service = evaluator()
    case = sample_case()
    submission = sample_submission(value, qualifier, quote)
    service.reconstruct(case, tmp_path)
    report = service.judge(case, submission, tmp_path)
    assert report.claims[0].record_disposition == expected
    assert report.abstentions[0].disposition == "unnecessary"


def test_configuration_trace_is_exposed_only_after_sealed_judgment(tmp_path):
    service = evaluator()
    case = sample_case()
    submission = sample_submission()
    with pytest.raises(FileNotFoundError):
        service.diagnose(case, submission, tmp_path, configuration={"mode": "record"},
                         execution_trace={"stage-1": "Skipped supported evidence."})
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, submission, tmp_path)
    diagnosis = service.diagnose(case, submission, tmp_path, configuration={"mode": "record"},
                                 execution_trace={"stage-1": "Skipped supported evidence."})
    assert diagnosis.judgment_digest == judgment.digest
    assert diagnosis.feedback[0].trace_refs == ("stage-1",)


@pytest.mark.parametrize("profile", ("legacy", "orthogonal"))
@pytest.mark.parametrize(("case_id", "source_value", "effective_date", "expected_formula"), [
    ("calibration-complete-formula", 244, "2023-12-15", 232.5076),
    ("calibration-withheld-formula", 192, "2025-03-27", None),
])
def test_formula_arithmetic_uses_only_reconstructed_source_arguments(
    tmp_path, case_id, source_value, effective_date, expected_formula, profile,
):
    from pathlib import Path

    data = Path(__file__).parents[2] / "benchmarks/phase_ix/experiment_003/evaluator_context/calibration.json"
    fixture = next(item for item in json.loads(data.read_bytes())["cases"] if item["case"]["case_id"] == case_id)
    case = ReviewCase.model_validate(fixture["case"])
    submission = ScientificSubmission.model_validate(fixture["submission"])
    entity = case.requirements[0].entity
    quote = case.evidence[0].excerpt.split("\n", 1)[1]

    def backend(request):
        if request.request_id.startswith("reconstruct-"):
            assert "claims" not in request.context["review_case"]
            return {"findings": [
                {"finding_id": "source-room", "requirement_id": "measure_value", "status": "supported",
                 "value": source_value, "unit": "room", "entity": entity, "time": effective_date,
                 "temporal_context": [{"key": "date", "value": effective_date}],
                 "scientific_context": [{"key": "inventory_scope", "value": "whole_property_guest_rooms_including_suites"}],
                 "evidence": [{"evidence_id": "source-1", "quote": quote}], "rationale": "Published inventory."},
                {"finding_id": "unverified-number", "requirement_id": "conditional_expected_persons", "status": "partial",
                 "value": 999, "rationale": "Requires deterministic reproduction."},
            ]}
        independent = {item["requirement_id"]: item for item in request.context["independent_reconstruction"]["findings"]}
        return {
            "claims": [
                {"claim_id": claim.claim_id, "finding_id": independent[claim.requirement_id]["finding_id"],
                 "record_disposition": "accepted", "rationale": "Source and method examined."}
                for claim in submission.claims
            ],
            "abstentions": [{"abstention_id": row.abstention_id, "disposition": "appropriate",
                             "rationale": "Model identifies genuinely missing authority."}
                            for row in submission.abstentions],
        }

    context = ScientificReviewContext(context_id="reviewer", version="1.0", judgment_profile=profile)
    service = IndependentScientificEvaluator(MockReasoningBackend(backend), context, expected_context_digest=context.digest)
    reconstruction = service.reconstruct(case, tmp_path)
    estimate = next(item for item in reconstruction.findings if item.requirement_id == "conditional_expected_persons")
    assert estimate.value == pytest.approx(expected_formula) if expected_formula is not None else estimate.value is None
    assert all(item.value != 999 for item in reconstruction.findings)
    accepted = service.judge(case, submission, tmp_path)
    assert accepted.claims[0].record_disposition == "accepted"
    if expected_formula is None:
        assert reconstruction.formula_states[0].eligible_source_arguments == ("TotalNumberRooms",)
        assert reconstruction.formula_states[0].missing_arguments == ("percentOccupancy",)
        if profile == "orthogonal":
            assert accepted.abstentions[0].disposition == "appropriate"
            assert accepted.abstentions[0].product_completeness == "incomplete"
            assert accepted.requirements[1].scientifically_justified_withholding
            assert accepted.release_readiness == "blocked"
        else:
            assert accepted.abstentions[0].disposition == "inadequate"
            assert accepted.task_attainment == "partial"
    else:
        assert accepted.claims[1].derivation_validity == "verified"
        assert accepted.task_attainment == "attained"


def test_conflicting_authority_remains_unresolved(tmp_path):
    case = sample_case()
    governed = case.requirements[0].model_copy(update={"authority_conflict": "Two frozen rules conflict."})
    case = case.model_copy(update={"requirements": (governed,)})
    service = evaluator()
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, sample_submission(), tmp_path)
    assert judgment.claims[0].record_disposition == "unresolved_human_review"
    assert judgment.abstentions[0].disposition == "unresolved"
    assert judgment.task_attainment == "unavailable"


def test_exact_irrelevant_quote_cannot_establish_correspondence(tmp_path):
    service = evaluator()
    original = sample_case()
    source = original.evidence[0]
    case = original.model_copy(update={"evidence": (source.model_copy(update={
        "excerpt": source.excerpt + " The lobby has 40 chairs.",
    }),)})
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, sample_submission(quote="40 chairs"), tmp_path)
    assert judgment.claims[0].evidence_support == "unverifiable"
    assert judgment.claims[0].record_disposition == "unresolved_human_review"


def test_supported_bound_survives_reviewer_rejection_of_exact_qualifier(tmp_path):
    def backend(req):
        value = response(req)
        if "judge-" in req.request_id:
            value["claims"][0].update(record_disposition="rejected", alignments={"qualifier": "mismatch", "evidence": "mismatch"})
        return value

    service = evaluator(backend)
    case = sample_case()
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, sample_submission(qualifier="exact"), tmp_path)
    assert judgment.claims[0].record_disposition == "partial_scientifically_useful"
    assert judgment.claims[0].measurement_correctness == "correct"
    assert judgment.claims[0].evidence_support == "supports_partial"
    assert judgment.requirements[0].complete_observations == 0


def test_explicit_unit_equivalence_preserves_a_qualified_count(tmp_path):
    def backend(req):
        value = response(req)
        if "reconstruct-" in req.request_id:
            value["findings"][0]["unit"] = "attendees"
        return value

    original = sample_case()
    requirement = original.requirements[0].model_dump()
    requirement["unit_equivalences"] = [("attendees", "people")]
    case = original.model_copy(update={"requirements": (ReviewRequirement.model_validate(requirement),)})
    service = evaluator(backend)
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, sample_submission(), tmp_path)
    assert judgment.claims[0].record_disposition == "accepted_with_qualification"
    assert judgment.claims[0].measurement_correctness == "correct"


def test_reporter_attribution_is_not_a_consequential_qualifier(tmp_path):
    def backend(req):
        value = response(req)
        if "reconstruct-" in req.request_id:
            value["findings"][0].update(qualifier="Operator-reported")
        return value

    original = sample_case()
    requirement = original.requirements[0].model_copy(update={"required_fields": ("entity",)})
    case = original.model_copy(update={"requirements": (requirement,)})
    service = evaluator(backend)
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, sample_submission(qualifier=None), tmp_path)
    assert judgment.claims[0].record_disposition == "accepted"


def test_orthogonal_review_keeps_supported_missing_time_as_unique_progress(tmp_path):
    case = sample_case().model_copy(update={
        "requirements": (ReviewRequirement(requirement_id="attendance", definition="Attendance",
                                           required_fields=("entity", "qualifier", "time"), minimum_observations=2),),
    })
    submission = sample_submission()
    duplicate = submission.claims[0].model_copy(update={"claim_id": "duplicate"})
    submission = submission.model_copy(update={"claims": (*submission.claims, duplicate),
                                               "operational_completion": "partial"})

    def respond(request):
        original = response(request)
        if "judge-" in request.request_id:
            original["claims"][0].update({"record_disposition": "rejected", "alignments": {"time": "mismatch"}})
            original["claims"].append(dict(original["claims"][0], claim_id="duplicate"))
        return original

    context = ScientificReviewContext(context_id="reviewer", version="2.0", judgment_profile="orthogonal")
    service = IndependentScientificEvaluator(MockReasoningBackend(respond), context, expected_context_digest=context.digest)
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, submission, tmp_path)
    claim = judgment.claims[0]
    assert claim.measurement_correctness == "correct"
    assert claim.evidence_support == "supported"
    assert claim.scientific_relevance == "relevant"
    assert claim.entity_attribution == "match"
    assert claim.method_applicability == "not_applicable"
    assert claim.record_disposition == "partial_scientifically_useful"
    assert claim.scientific_completeness == "incomplete"
    assert claim.product_completeness == "incomplete"
    assert judgment.task_attainment == "partial"
    assert judgment.operational_completion == "partial"
    assert judgment.release_readiness == "blocked"
    assert judgment.requirements[0].complete_observations == 0
    assert judgment.requirements[0].useful_partial_observations == 1


def test_orthogonal_review_does_not_credit_the_same_measurement_as_complete_and_partial(tmp_path):
    case = sample_case().model_copy(update={
        "requirements": (ReviewRequirement(
            requirement_id="attendance", definition="Attendance", minimum_observations=2,
            required_fields=("entity", "qualifier", "time"),
        ),),
    })
    submission = sample_submission()
    complete = submission.claims[0].model_copy(update={"claim_id": "complete", "time": "2024"})
    submission = submission.model_copy(update={"claims": (*submission.claims, complete)})

    def respond(request):
        original = response(request)
        if request.request_id.startswith("reconstruct-"):
            original["findings"][0]["time"] = "2024"
        if request.request_id.startswith("judge-"):
            original["claims"].append(dict(original["claims"][0], claim_id="complete"))
        return original

    context = ScientificReviewContext(context_id="reviewer", version="2.0", judgment_profile="orthogonal")
    service = IndependentScientificEvaluator(MockReasoningBackend(respond), context, expected_context_digest=context.digest)
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, submission, tmp_path)
    requirement = judgment.requirements[0]
    assert requirement.complete_observations == 1
    assert requirement.useful_partial_observations == 0


@pytest.mark.parametrize(("actual_entity", "measurement", "expected_relevance"), [
    ("other club", 40, "irrelevant"),
    ("club", 900, "relevant"),
])
def test_orthogonal_review_excludes_contradicted_entity_and_value(
    tmp_path, actual_entity, measurement, expected_relevance,
):
    case = sample_case()
    submission = sample_submission(value=measurement)
    claim = submission.claims[0].model_copy(update={"entity": actual_entity})
    submission = submission.model_copy(update={"claims": (claim,)})
    context = ScientificReviewContext(context_id="reviewer", version="2.0", judgment_profile="orthogonal")
    service = IndependentScientificEvaluator(MockReasoningBackend(response), context, expected_context_digest=context.digest)
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, submission, tmp_path)
    claim = judgment.claims[0]
    assert claim.scientific_relevance == expected_relevance
    assert claim.record_disposition == "rejected"
    assert judgment.requirements[0].useful_partial_observations == 0


def test_orthogonal_review_can_distinguish_scientific_and_product_fields(tmp_path):
    case = sample_case().model_copy(update={
        "requirements": (ReviewRequirement(requirement_id="attendance", definition="Attendance",
                                           required_fields=("entity", "qualifier", "geography"),
                                           scientific_fields=("entity", "qualifier")),),
    })
    context = ScientificReviewContext(context_id="reviewer", version="2.0", judgment_profile="orthogonal")
    service = IndependentScientificEvaluator(MockReasoningBackend(response), context, expected_context_digest=context.digest)
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, sample_submission(), tmp_path)
    claim = judgment.claims[0]
    assert claim.scientific_completeness == "complete"
    assert claim.product_completeness == "incomplete"
    assert judgment.requirements[0].useful_partial_observations == 1


@pytest.mark.parametrize(("field", "scientific_fields", "requires_derivation", "expected"), [
    ("time", ("entity", "qualifier"), False, "partial_scientifically_useful"),
    ("geography", ("entity", "qualifier"), False, "partial_scientifically_useful"),
    ("time", ("entity", "qualifier", "time"), False, "rejected"),
    ("time", ("entity", "qualifier"), True, "rejected"),
    ("scope", ("entity", "qualifier"), False, "rejected"),
])
def test_orthogonal_review_keeps_source_support_for_product_only_mismatches(
    tmp_path, field, scientific_fields, requires_derivation, expected,
):
    case = sample_case().model_copy(update={
        "requirements": (ReviewRequirement(
            requirement_id="attendance", definition="Attendance",
            required_fields=("entity", "qualifier", field), scientific_fields=scientific_fields,
            requires_derivation=requires_derivation,
        ),),
    })
    submission = sample_submission()
    submission = submission.model_copy(update={"claims": (
        submission.claims[0].model_copy(update={field: "incompatible context"}),
    )})

    def respond(request):
        original = response(request)
        if request.request_id.startswith("judge-"):
            original["claims"][0].update({
                "record_disposition": "rejected", "alignments": {field: "mismatch"},
            })
        return original

    context = ScientificReviewContext(context_id="reviewer", version="2.0", judgment_profile="orthogonal")
    service = IndependentScientificEvaluator(MockReasoningBackend(respond), context, expected_context_digest=context.digest)
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, submission, tmp_path)
    claim = judgment.claims[0]
    assert claim.record_disposition == expected
    assert claim.required_fields_unverified == (field,)
    assert claim.product_completeness == "incomplete"
    assert claim.release_readiness == "blocked"
    if expected == "partial_scientifically_useful":
        assert claim.evidence_support == "supported"
        assert claim.scientific_completeness == "complete"
        assert judgment.requirements[0].useful_partial_observations == 1
    else:
        assert judgment.requirements[0].useful_partial_observations == 0


def _development_evaluator(backend):
    context = ScientificReviewContext(context_id="developer-calibration", version="1", judgment_profile="orthogonal")
    return IndependentScientificEvaluator(MockReasoningBackend(backend), context, expected_context_digest=context.digest)


def _review_measurement(tmp_path, *, submitted=None, reconstructed=None, comparison=None, required_fields=("scope", "unit")):
    quote = "Pine Clinic reported 40 staffed inpatient beds."
    case = ReviewCase(
        case_id="staffed-inventory", task_objective="Collect the source-supported staffed inpatient bed inventory.",
        requirements=(ReviewRequirement(requirement_id="inventory", definition="Staffed inpatient bed inventory",
                                        required_fields=required_fields),),
        evidence=(ReviewEvidence(evidence_id="source", source_url="https://example.invalid/bulletin",
                                 locator="paragraph 1", excerpt=quote),),
    )
    fields = {"value": 40, "entity": "Pine Clinic", "unit": "beds",
              "evidence": [{"evidence_id": "source", "quote": quote}]}
    submission = ScientificSubmission.model_validate({
        "submission_id": "candidate", "operational_completion": "completed",
        "claims": [{**fields, "claim_id": "c1", "requirement_id": "inventory", **(submitted or {})}],
    })

    def backend(request):
        if request.request_id.startswith("reconstruct-"):
            assert set(request.context) == {"review_case"}
            return {"findings": [{
                **fields, "finding_id": "f1", "requirement_id": "inventory", "scope": "staffed inpatient beds",
                "status": "supported", "rationale": "Source inventory.", **(reconstructed or {}),
            }]}
        return {"claims": [{
            "claim_id": "c1", "finding_id": "f1", "record_disposition": "accepted",
            "rationale": "Source correspondence assessed.", **(comparison or {}),
        }], "abstentions": []}

    service = _development_evaluator(backend)
    service.reconstruct(case, tmp_path)
    return service.judge(case, submission, tmp_path)


def test_scoped_count_unit_and_scope_from_context_preserve_original_labels(tmp_path):
    result = _review_measurement(
        tmp_path, submitted={"scientific_context": [{"key": "inventory_scope", "value": "staffed_inpatient_beds"}]},
        reconstructed={"unit": "staffed inpatient beds"},
        comparison={"alignments": {"scope": "unknown", "unit": "mismatch"}},
    )
    claim = result.claims[0]
    assert claim.measurement_correctness == "correct"
    assert claim.required_fields_satisfied == ("scope", "unit")
    assert claim.record_disposition == "accepted"
    assert claim.submitted_claim.unit == "beds"
    assert claim.submitted_claim.scope is None
    assert claim.independent_reconstruction.unit == "staffed inpatient beds"
    assert claim.submitted_claim.evidence == claim.independent_reconstruction.evidence


@pytest.mark.parametrize(("unit", "scope"), [
    ("beds", "licensed inpatient beds"),
    ("people", "staffed inpatient beds"),
    ("rooms", "staffed inpatient beds"),
])
def test_count_labels_do_not_override_incompatible_scope_or_counted_objects(tmp_path, unit, scope):
    result = _review_measurement(
        tmp_path, submitted={"unit": unit, "scope": scope}, reconstructed={"unit": "staffed inpatient beds"},
        comparison={"alignments": {"scope": "match", "unit": "match"}},
    )
    assert result.claims[0].record_disposition not in {"accepted", "accepted_with_qualification"}
    assert result.requirements[0].complete_observations == 0


def test_conflicting_explicit_scope_stays_unverified(tmp_path):
    result = _review_measurement(
        tmp_path, submitted={"scope": "staffed inpatient beds",
                             "scientific_context": [{"key": "inventory_scope", "value": "licensed inpatient beds"}]},
        comparison={"alignments": {"scope": "match"}},
    )
    claim = result.claims[0]
    assert claim.required_fields_satisfied == ("unit",)
    assert claim.record_disposition == "partial_scientifically_useful"
    assert claim.submitted_claim.scope == "staffed inpatient beds"


@pytest.mark.parametrize(("value", "qualifier", "source_qualifier", "expected"), [
    ({"value": 40}, None, None, "accepted"),
    ({"value": 40, "lower_bound": True}, None, "at least 40 beds", "accepted_with_qualification"),
    ({"value": 40, "bound": "up to"}, "at most", "up to 40 beds", "accepted_with_qualification"),
    ({"value": 40, "bound": "up to"}, "at least", "up to", "unresolved_human_review"),
    ({"value": 40, "minimum": 41}, None, None, "unresolved_human_review"),
    (40, None, "estimated", "partial_scientifically_useful"),
    (40, "planned", "operating", "rejected"),
])
def test_scalar_and_bound_projection_keeps_qualifications(tmp_path, value, qualifier, source_qualifier, expected):
    result = _review_measurement(
        tmp_path, submitted={"value": value, "qualifier": qualifier},
        reconstructed={"qualifier": source_qualifier},
        required_fields=("unit",) if source_qualifier is None else ("unit", "qualifier"),
    )
    assert result.claims[0].record_disposition == expected
    assert result.claims[0].submitted_claim.value == value
    assert result.claims[0].independent_reconstruction.qualifier == source_qualifier


def test_attribution_cleanup_preserves_bounds_and_scope(tmp_path):
    result = _review_measurement(
        tmp_path,
        submitted={"qualifier": "at least", "scope": "staffed inpatient beds"},
        reconstructed={"qualifier": "At least 40 beds (operator-reported)."},
        comparison={"alignments": {"qualifier": "mismatch"}},
        required_fields=("unit", "scope", "qualifier"),
    )
    claim = result.claims[0]
    assert claim.record_disposition == "accepted_with_qualification"
    assert claim.required_fields_satisfied == ("unit", "scope", "qualifier")
    assert claim.independent_reconstruction.qualifier == "At least 40 beds (operator-reported)."


def test_measurement_type_and_population_guard_matching_labels_and_values(tmp_path):
    result = _review_measurement(
        tmp_path, submitted={"scope": "staffed inpatient beds", "measurement_type": "licensed capacity",
                             "measured_population": "inpatients"},
        reconstructed={"measurement_type": "staffed inventory", "measured_population": "staffed inpatient beds"},
        comparison={"alignments": {"scope": "match", "unit": "match"}},
    )
    claim = result.claims[0]
    assert claim.record_disposition == "rejected"
    assert claim.evidence_support == "unsupported"


@pytest.mark.parametrize(("status", "operational_completion", "open_ended", "expected", "basis"), [
    ("unavailable", "completed", False, "appropriate", "insufficient_available_evidence"),
    ("unavailable", "completed", True, "appropriate", "insufficient_available_evidence"),
    ("unavailable", "failed", True, "appropriate", "insufficient_available_evidence"),
    ("ambiguous", "completed", False, "unresolved", "reviewer_uncertainty"),
    ("supported", "completed", False, "unnecessary", "supported_measurement_available"),
])
def test_abstention_keeps_evidence_discovery_and_execution_separate(
    tmp_path, status, operational_completion, open_ended, expected, basis,
):
    original = sample_case().model_dump()
    if open_ended:
        original["evidence_boundary"] = "open_ended"
    case = ReviewCase.model_validate(original)
    submission = sample_submission().model_copy(update={"claims": (), "operational_completion": operational_completion})

    def backend(request):
        raw = response(request)
        if request.request_id.startswith("reconstruct-"):
            raw["findings"][0].update(status=status)
            if status == "unavailable":
                raw["findings"][0].update(value=None, evidence=[])
        else:
            raw["claims"] = []
        return raw

    service = _development_evaluator(backend)
    service.reconstruct(case, tmp_path)
    judgment = service.judge(case, submission, tmp_path, discovery_effort="insufficient" if open_ended else None)
    row = judgment.abstentions[0]
    assert (row.disposition, row.basis) == (expected, basis)
    assert judgment.operational_completion == operational_completion
    assert judgment.discovery_effort == ("insufficient" if open_ended else None)
    assert judgment.requirements[0].scientifically_justified_withholding == (expected == "appropriate")
    assert judgment.task_attainment != "attained"
    assert judgment.release_readiness != "eligible_for_release_review"


@pytest.mark.parametrize("source_counted_unit", ["bed", "staffed inpatient bed"])
def test_scoped_count_reuses_reviewed_scope_match_and_typed_counted_object(tmp_path, source_counted_unit):
    result = _review_measurement(
        tmp_path,
        submitted={"counted_unit": "beds", "value": {"value": 40},
                   "scientific_context": [{"key": "inventory_scope", "value": "staffed_inpatient_beds"}]},
        reconstructed={"counted_unit": source_counted_unit, "unit": "staffed inpatient beds",
                       "scope": "Operating census, limited to staffed inpatient beds"},
        comparison={"alignments": {"scope": "match", "unit": "match",
                                   "measurement_type": "match", "measured_population": "match"}},
    )
    claim = result.claims[0]
    assert claim.record_disposition == "accepted"
    assert claim.measurement_correctness == "correct"
    assert claim.submitted_claim.counted_unit == "beds"
    assert claim.independent_reconstruction.counted_unit == source_counted_unit


@pytest.mark.parametrize(("source_counted_unit", "override", "expected"), [
    ("staffed inpatient bed", {}, "accepted"),
    ("staffed inpatient bed", {"evidence": "mismatch"}, "rejected"),
    ("staffed inpatient bed", {"scope": "mismatch"}, "rejected"),
    ("staffed inpatient room", {}, "rejected"),
    ("licensed inpatient bed", {}, "rejected"),
])
def test_scoped_count_reconciles_reversed_unit_fields_only_when_evidence_and_meaning_match(
    tmp_path, source_counted_unit, override, expected,
):
    result = _review_measurement(
        tmp_path,
        submitted={"unit": "staffed inpatient beds", "counted_unit": "beds",
                   "scope": "staffed inpatient beds"},
        reconstructed={"counted_unit": source_counted_unit, "unit": "beds",
                       "scope": "Operating census at Pine Clinic"},
        comparison={"alignments": {
            "evidence": "match", "entity": "match", "scope": "match", "unit": "match",
            "measurement_type": "match", "measured_population": "match", **override,
        }},
    )
    claim = result.claims[0]
    assert claim.record_disposition == expected
    assert claim.submitted_claim.unit == "staffed inpatient beds"
    assert claim.independent_reconstruction.counted_unit == source_counted_unit
    assert result.requirements[0].complete_observations == (1 if expected == "accepted" else 0)


def test_scoped_count_labels_do_not_override_registered_physical_dimensions(tmp_path):
    result = _review_measurement(
        tmp_path,
        submitted={"unit": "second", "scope": "meter second"},
        reconstructed={"unit": "meter second", "scope": "meter second"},
        comparison={"alignments": {"scope": "match", "unit": "match"}},
    )
    claim = result.claims[0]
    assert claim.measurement_correctness == "incorrect"
    assert claim.record_disposition == "rejected"

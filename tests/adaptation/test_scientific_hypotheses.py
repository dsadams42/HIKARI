from __future__ import annotations

import json
from hashlib import sha256

import pytest

from hikari.adaptation.scientific_hypotheses import (
    ScientificHypothesisTarget,
    ScientificTraceArtifact,
    ScientificTraceReference,
    archive_scientific_trace,
    verify_scientific_hypotheses,
)
from hikari.evaluation.scientific_review import (
    AbstentionJudgment,
    ClaimJudgment,
    RequirementJudgment,
    ReviewClaim,
    ScientificFeedback,
    SealedDiagnosis,
    SealedJudgment,
    _save_seal,
)
from hikari.evaluation.study import canonical_digest

CONTEXT = "1" * 64
CASE = "2" * 64
SUBMISSION = "3" * 64
CONFIG = "4" * 64


@pytest.fixture
def assessment(tmp_path):
    def check(
        *,
        cause_class="learned_configuration",
        confidence="established",
        refs=("observed-1",),
        trace_refs=("operation:evidence-extraction",),
        target_components=("add_extraction_guidance",),
        with_claim=True,
        abstention_disposition="appropriate",
        scheme="development",
        proof=False,
        approve_proof=False,
        corrupt=None,
        overlay=False,
        operation_output=None,
        transformation_output=None,
    ):
        claim = ClaimJudgment(
            claim_id="observed-1",
            requirement_id="measure-date",
            submitted_claim=ReviewClaim(claim_id="observed-1", requirement_id="measure-date", value=5),
            record_disposition="partial_scientifically_useful",
            scientific_correspondence="partial",
            measurement_correctness="correct",
            evidence_support="supports_partial",
            required_fields_missing=("time",),
            rationale="The dated observation omitted its time.",
        )
        judgment = _save_seal(
            SealedJudgment, tmp_path, "judgment.json", context_digest=CONTEXT, case_digest=CASE,
            evaluation_id="review-1", task_id="task-1", submission_digest=SUBMISSION,
            reconstruction_digest="5" * 64, claims=(claim,) if with_claim else (),
            abstentions=() if with_claim else (
                AbstentionJudgment(abstention_id="abstention-1", requirement_id="measure-date",
                                   disposition=abstention_disposition, rationale="The dated measure was withheld."),
            ),
            requirements=(
                RequirementJudgment(requirement_id="measure-date", complete_observations=0,
                                    required_observations=1, state="partial" if with_claim else "unattained"),
                RequirementJudgment(requirement_id="unrelated", complete_observations=0,
                                    required_observations=1, state="unattained"),
            ),
            task_attainment="partial",
        )
        feedback = ScientificFeedback(
            feedback_id="feedback-raw-1",
            requirement_id="measure-date",
            observed_failure="The extracted 5 has no structured observation date.",
            suspected_cause="Evidence extraction may omit dates when parsing complete prose measurements.",
            cause_class=cause_class,
            cause_confidence=confidence,
            evidence_refs=refs,
            trace_refs=trace_refs + (("check-1",) if proof else ()),
            suggested_improvement="Capture the dated observation in the output time field.",
        )
        diagnosis = _save_seal(
            SealedDiagnosis, tmp_path, "diagnosis.json", context_digest=CONTEXT, case_digest=CASE,
            submission_digest=SUBMISSION, judgment_digest=judgment.digest, feedback=(feedback,),
        )
        capture = tmp_path / "capture.json"
        runtime_config = "6" * 64 if overlay else CONFIG
        capture.write_text(json.dumps({
            "identity": {"task_id": "task-1", "package_digest": runtime_config},
            "partition": scheme, "state": "complete", "failures": [],
        }), encoding="utf-8")
        workflow = tmp_path / "workflow.json"
        operations = {"evidence-extraction": {
            "operation_id": "evidence-extraction",
            "state": "completed",
            "output": {"observation_ids": ["observed-1"]} if operation_output is None else operation_output,
        }}
        if transformation_output is not None:
            operations["deterministic-transformation"] = {
                "operation_id": "deterministic-transformation",
                "state": "completed",
                "output": transformation_output,
            }
        workflow.write_text(json.dumps({
            "fixed_evidence": {"package_digest": runtime_config, "task": {"task_id": "task-1"}},
            "workflow": {"operations": operations},
        }), encoding="utf-8")
        envelope = None
        if overlay:
            envelope = tmp_path / "execution-envelope.json"
            envelope.write_text(json.dumps({
                "scientific_partition": scheme, "learned_package_digest": CONFIG,
                "runtime_package_digest": runtime_config,
            }), encoding="utf-8")
        manifest = archive_scientific_trace(
            archive_root=tmp_path, capture_path=capture, workflow_path=workflow, judgment=judgment,
            requirement_ids=("measure-date",), envelope_path=envelope,
        )
        check_digests = ()
        if proof:
            finding = {
                "task_id": "task-1", "package_digest": CONFIG, "requirement_id": "measure-date",
                "component": "add_extraction_guidance", "target_id": "extract-agent",
                "observed_behavior": "Observation contains a number but its date is empty.",
                "expected_behavior": "Preserve the cited date on the extracted measurement.",
                "verification_method": "deterministic_check",
            }
            checked = tmp_path / "checked.json"
            checked.write_text(json.dumps(finding), encoding="utf-8")
            ref = ScientificTraceReference(
                trace_id="check-1", kind="configuration_check", requirement_ids=("measure-date",),
                artifact=ScientificTraceArtifact(path=checked.name, sha256=sha256(checked.read_bytes()).hexdigest()),
            )
            manifest = manifest.model_copy(update={"references": manifest.references + (ref,)})
            if approve_proof:
                check_digests = (canonical_digest(finding),)
        if corrupt == "archive":
            workflow.write_text("{}", encoding="utf-8")
        if corrupt == "symlink":
            outside = tmp_path / "renamed.json"
            workflow.rename(outside)
            workflow.symlink_to(outside)
        if corrupt == "envelope":
            assert envelope is not None
            envelope.write_text("{}", encoding="utf-8")
        if corrupt == "diagnosis":
            diagnosis = diagnosis.model_copy(update={"submission_digest": "0" * 64})
        targets = tuple(ScientificHypothesisTarget(
            feedback_id=feedback.feedback_id, component=kind,
            target_id=None if kind == "add_provisional_knowledge" else "extract-agent",
            expected_behavior="Preserve the cited date on the extracted measurement.",
        ) for kind in target_components)
        return verify_scientific_hypotheses(
            judgment=tmp_path / "judgment.json", diagnosis=diagnosis, trace=manifest, archive_root=tmp_path,
            expected_trace_digest="9" * 64 if corrupt == "manifest" else manifest.digest,
            expected_context_digest=CONTEXT, expected_package_digest=CONFIG,
            expected_task_id="other-task" if corrupt == "task" else "task-1", targets=targets,
            expected_confirmation_digests=check_digests,
        )

    return check


def test_model_confidence_alone_authorizes_only_a_bounded_hypothesis(assessment):
    result = assessment()
    assert len(result.eligible) == 1
    decision = result.eligible[0]
    assert decision.feedback_id == "feedback-" + canonical_digest(("task-1", "feedback-raw-1"))[:24]
    assert decision.status == "plausible_configuration_hypothesis"
    assert decision.allowed_components == ("add_extraction_guidance",)
    assert decision.authorized_targets[0].target_id == "extract-agent"
    assert decision.evidence_refs == ("observed-1",)
    assert decision.trace_refs == ("operation:evidence-extraction",)


@pytest.mark.parametrize(("independently_pinned", "expected"), [
    (False, "plausible_configuration_hypothesis"),
    (True, "established_configuration_deficiency"),
])
def test_only_an_independently_pinned_check_can_establish_a_deficiency(
    assessment, independently_pinned, expected,
):
    result = assessment(proof=True, approve_proof=independently_pinned)
    assert result.eligible[0].status == expected


@pytest.mark.parametrize("cause", [
    "software_defect", "evaluation_projection_error", "conflicting_scientific_requirements",
    "missing_scientific_authority", "unavailable_evidence",
])
def test_nonscientific_or_authority_blocked_causes_are_routed_out(assessment, cause):
    result = assessment(cause_class=cause)
    assert not result.eligible
    assert result.decisions[0].reason == cause


@pytest.mark.parametrize(("kwargs", "reason"), [
    ({"refs": ("abstention-1",), "with_claim": False}, "no_observed_deficiency"),
    ({"refs": ("unrelated",)}, "unrelated_evidence"),
    ({"trace_refs": ("operation:invented",)}, "unverifiable_trace"),
    ({"refs": (), "trace_refs": ("runtime_status",)}, "no_relevant_support"),
    ({"refs": (), "trace_refs": ("runtime_status",), "cause_class": "resource_exhaustion"}, "no_relevant_support"),
    ({"cause_class": "resource_exhaustion"}, "no_relevant_support"),
    ({"refs": (), "operation_output": {"observation_ids": [], "run_id": "ran"}}, "no_relevant_support"),
    ({"corrupt": "archive"}, "unverifiable_trace"),
    ({"corrupt": "symlink"}, "unverifiable_trace"),
    ({"target_components": ()}, "no_authorized_target"),
])
def test_unsubstantiated_hypotheses_remain_ineligible(assessment, kwargs, reason):
    result = assessment(**kwargs)
    assert not result.eligible
    assert result.decisions[0].reason == reason


def test_scientific_evidence_can_support_a_tentative_target(assessment):
    assert assessment(trace_refs=(), confidence="suspected").eligible[0].status == "plausible_configuration_hypothesis"


def test_trace_only_support_must_match_the_specific_component(assessment):
    result = assessment(refs=(), target_components=("add_extraction_guidance", "revise_provisional_task_argument"))
    assert result.eligible[0].allowed_components == ("add_extraction_guidance",)


@pytest.mark.parametrize(("attribute", "state", "observation_ids", "eligible"), [
    ("measure-date", "extracted_not_assembled", ["input-1"], True),
    ("unrelated", "extracted_not_assembled", ["input-1"], False),
    ("measure-date", "extracted_not_assembled", [], False),
    ("measure-date", "available_unbound", ["input-1"], False),
])
def test_transformation_trace_can_ground_extraction_only_with_a_scoped_unassembled_observation(
    assessment, attribute, state, observation_ids, eligible,
):
    result = assessment(
        with_claim=False,
        abstention_disposition="unnecessary",
        refs=(),
        trace_refs=("operation:deterministic-transformation",),
        transformation_output={"rule_diagnostics": [{
            "attribute_id": attribute,
            "requirements": [{"state": state, "argument_id": "argument-1", "observation_ids": observation_ids}],
        }]},
    )
    assert bool(result.eligible) == eligible


def test_execution_overlay_is_bound_to_the_learned_parent(assessment):
    result = assessment(overlay=True)
    assert result.package_digest == CONFIG
    assert result.eligible[0].authorized_targets[0].target_id == "extract-agent"


@pytest.mark.parametrize("kwargs", [
    {"scheme": "holdout"}, {"corrupt": "manifest"}, {"corrupt": "task"},
    {"corrupt": "diagnosis"}, {"overlay": True, "corrupt": "envelope"},
])
def test_reject_mismatched_or_non_development_inputs(assessment, kwargs):
    with pytest.raises(ValueError):
        assessment(**kwargs)

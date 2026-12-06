from __future__ import annotations

from hikari.adaptation.scientific_refinement import (
    ScientificAssessmentCoverage,
    ScientificOutcomeVector,
    ScientificRefinementContract,
)


def _contract():
    return ScientificRefinementContract(
        evaluator_digest="a" * 64, authority_digest="b" * 64, development_digest="c" * 64,
        task_ids=("a", "b"), target_slots=2, comparison_policy="coverage_matched",
    )


def _score(**changes):
    fields = {
        "scheduled_tasks": 2, "target_slots": 2, "evaluated_tasks": 2, "scientifically_attained_tasks": 0,
        "accepted_unique_observations": 0, "correct_assertions": 0, "unsupported_assertions": 0, "consequential_errors": 0,
        "appropriate_abstentions": 0, "unnecessary_abstentions": 0, "technical_failures": 0, "model_calls": 2,
        "useful_partial_observations": 0, "release_blocked_tasks": 2,
        "assessment_coverage": ScientificAssessmentCoverage(
            task_states={"a": "assessed", "b": "assessed"},
            assessed_requirements={"a": ("example-1",), "b": ("example-2",)},
        ),
    }
    return ScientificOutcomeVector.model_validate(fields | changes)


def test_supported_partial_progress_is_positive_and_does_not_make_completion_a_tradeoff():
    contract = _contract()
    baseline = _score()
    partial = _score(useful_partial_observations=1, correct_assertions=1)
    completed = _score(accepted_unique_observations=1, correct_assertions=1)
    assert contract.assess(baseline, partial)[0] == "accepted"
    assert contract.assess(partial, completed)[0] == "accepted"


def test_incomplete_experimental_review_does_not_establish_superiority_or_release():
    contract = _contract()
    incomplete = _score(accepted_unique_observations=1, unassessed_assertions=1)
    assert contract.admissible(incomplete)
    assert not contract.release_eligible(incomplete)
    assert contract.assess(_score(), incomplete)[0] == "alternative"
    assert contract.assess(incomplete, _score())[0] == "alternative"
    assert not contract.admissible(_score(unsupported_assertions=1))
    assert not contract.release_eligible(_score())
    assert not contract.release_eligible(_score(release_blocked_tasks=0))
    assert contract.release_eligible(_score(
        release_blocked_tasks=0, scientifically_attained_tasks=2, accepted_unique_observations=2, correct_assertions=2,
    ))


def test_comparison_requires_same_covered_requirements():
    contract = _contract()
    withheld_review = _score(
        accepted_unique_observations=1,
        assessment_coverage=ScientificAssessmentCoverage(
            task_states={"a": "assessed", "b": "assessed"},
            assessed_requirements={"a": ("other-1",), "b": ("example-2",)},
        ),
    )
    decision, reason = contract.assess(_score(), withheld_review)
    assert decision == "alternative"
    assert "coverage" in reason

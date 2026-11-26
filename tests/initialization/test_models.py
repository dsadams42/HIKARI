from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.initialization.models import (
    ClarificationQuestion,
    OnboardingMode,
    ProjectInitializationRequest,
)


def test_each_onboarding_mode_requires_its_scientific_inputs() -> None:
    demonstration = ProjectInitializationRequest(
        project_id="established-project",
        project_name="Established project",
        mode=OnboardingMode.DEMONSTRATION_DRIVEN,
        demonstration_collection_id="collection-history",
    )
    objective = ProjectInitializationRequest(
        project_id="greenfield-project",
        project_name="Greenfield project",
        mode=OnboardingMode.OBJECTIVE_DRIVEN,
        objective="Acquire regional material prevalence estimates.",
        intended_downstream_use="Support scenario construction.",
    )
    hybrid = ProjectInitializationRequest(
        project_id="hybrid-project",
        project_name="Hybrid project",
        mode=OnboardingMode.HYBRID,
        objective="Characterize restoration outcomes.",
        supporting_artifact_ids=("artifact-method-note",),
    )

    assert demonstration.objective is None
    assert objective.demonstration_collection_id is None
    assert hybrid.supporting_artifact_ids == ("artifact-method-note",)

    with pytest.raises(ValidationError, match="demonstration collection"):
        ProjectInitializationRequest(
            project_id="missing-history",
            project_name="Missing history",
            mode=OnboardingMode.DEMONSTRATION_DRIVEN,
        )
    with pytest.raises(ValidationError, match="scientific objective"):
        ProjectInitializationRequest(
            project_id="missing-objective",
            project_name="Missing objective",
            mode=OnboardingMode.OBJECTIVE_DRIVEN,
        )
    with pytest.raises(ValidationError, match="another source of project knowledge"):
        ProjectInitializationRequest(
            project_id="empty-hybrid",
            project_name="Empty hybrid",
            mode=OnboardingMode.HYBRID,
            objective="Acquire observations.",
        )


def test_clarification_question_preserves_impact_alternatives_and_safe_default() -> None:
    question = ClarificationQuestion(
        question_id="clarify-prevalence-unit",
        unresolved_requirement="The denominator for material prevalence is undefined.",
        question="Should prevalence describe buildings, floor area, or material mass?",
        why_it_matters="Each denominator supports a different downstream interpretation.",
        candidate_interpretations=(
            "share of buildings",
            "share of total floor area",
            "share of material mass",
        ),
        downstream_consequences=(
            "building counts emphasize small structures",
            "floor area emphasizes larger structures",
            "material mass requires additional quantity evidence",
        ),
        required_before_safe_execution=True,
        conservative_provisional_policy="Collect numerator and denominator fields but abstain from prevalence.",
        priority=95,
    )

    assert question.required_before_safe_execution is True
    assert len(question.candidate_interpretations) == 3
    assert question.priority == 95

    with pytest.raises(ValidationError, match="at least 2"):
        ClarificationQuestion(
            question_id="clarify-ambiguous",
            unresolved_requirement="Ambiguous quantity.",
            question="Which interpretation applies?",
            why_it_matters="The output meaning changes.",
            candidate_interpretations=("only one",),
            downstream_consequences=("one consequence",),
            required_before_safe_execution=False,
            priority=50,
        )

from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.adaptation.ledger import (
    KnowledgeAssertion,
    KnowledgeLedger,
    KnowledgeOrigin,
    KnowledgeRevision,
)
from hikari.projects.models import KnowledgeStatus


def test_ledger_preserves_origin_support_alternatives_and_revision_history() -> None:
    assertion = KnowledgeAssertion(
        assertion_id="temperature-unit",
        description="Temperature is represented in degrees Celsius.",
        category="semantic",
        scope={"attribute": "temperature"},
        supporting_demonstration_ids=["demo-a", "demo-b"],
        supporting_input_paths=["constraints.units"],
        supporting_output_references=["demo-a:column:unit"],
        alternative_interpretations=["Unit varies by task configuration."],
        origin=KnowledgeOrigin.CROSS_DEMONSTRATION_ABSTRACTION,
        status=KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
        revision_history=[
            KnowledgeRevision(
                revision=1,
                description="Initial abstraction from two demonstrations.",
                status=KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
            )
        ],
    )
    ledger = KnowledgeLedger(project_id="environmental-monitoring", assertions=[assertion])

    assert ledger.assertions[0].origin is KnowledgeOrigin.CROSS_DEMONSTRATION_ABSTRACTION
    assert ledger.assertions[0].revision_history[0].revision == 1
    assert ledger.assertions[0].confirmation_required is True


def test_tentative_model_hypothesis_cannot_be_authoritative() -> None:
    with pytest.raises(ValidationError, match="tentative knowledge cannot be authoritative"):
        KnowledgeAssertion(
            assertion_id="prefer-source",
            description="Prefer government sources.",
            category="validation",
            origin=KnowledgeOrigin.MODEL_GENERATED_HYPOTHESIS,
            status=KnowledgeStatus.TENTATIVELY_INFERRED,
            supporting_demonstration_ids=["demo-a"],
            authoritative=True,
        )


def test_demonstration_supported_assertion_requires_demonstration_reference() -> None:
    with pytest.raises(ValidationError, match="requires demonstration support"):
        KnowledgeAssertion(
            assertion_id="unsupported",
            description="A claimed rule.",
            category="semantic",
            origin=KnowledgeOrigin.EVIDENCE_OUTPUT_INDUCTION,
            status=KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
        )


def test_phase_iv_origins_remain_distinguishable_and_model_prior_needs_confirmation() -> None:
    assertion = KnowledgeAssertion(
        assertion_id="objective-regional-prevalence",
        description="Estimate regional construction material prevalence.",
        category="objective",
        origin=KnowledgeOrigin.EXPLICIT_SCIENTIFIC_OBJECTIVE,
        status=KnowledgeStatus.EXPLICITLY_PROVIDED,
        authoritative=True,
    )
    assert assertion.origin is KnowledgeOrigin.EXPLICIT_SCIENTIFIC_OBJECTIVE

    with pytest.raises(ValidationError, match="human confirmation"):
        KnowledgeAssertion(
            assertion_id="method-building-count",
            description="Use building count as the prevalence denominator.",
            category="methodology",
            origin=KnowledgeOrigin.MODEL_PRIOR_HYPOTHESIS,
            status=KnowledgeStatus.EXPERIMENTALLY_SUPPORTED,
            authoritative=True,
        )

    tentative = KnowledgeAssertion(
        assertion_id="method-unconfirmed",
        description="A provisional method proposed without historical demonstrations.",
        category="methodology",
        origin=KnowledgeOrigin.MODEL_PRIOR_HYPOTHESIS,
        status=KnowledgeStatus.TENTATIVELY_INFERRED,
        authoritative=False,
    )
    assert tentative.confirmation_required is True


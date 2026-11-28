from hikari.evidence.models import EvidenceFragment, Observation
from hikari.validation.models import QuoteRequirement, ScientificValidationPolicy
from hikari.validation.service import ScientificValidationService


def fragment(fragment_id: str, content: str) -> EvidenceFragment:
    return EvidenceFragment(
        fragment_id=fragment_id, artifact_id="artifact", content=content,
        extraction_method="text",
    )


def test_literal_value_must_appear_in_the_exact_cited_quote() -> None:
    policy = ScientificValidationPolicy(
        policy_id="readings", version="1.0.0", semantic_validation_required=False,
        quote_requirements=(
            QuoteRequirement(attribute_id="level", require_literal_value=True),
        ),
    )
    observation = Observation(
        observation_id="reading", entity_id="site", attribute_id="level", value=12,
        evidence_fragment_ids=("cited",),
        extensions={"supporting_quote": "The level was 12.5 m."},
    )
    fragments = (fragment("cited", "Report. The level was 12.5 m."),)
    result = ScientificValidationService().validate(observation, policy, fragments)
    assert not result.technical.valid
    assert result.technical.quote_check.quote_fragment_ids == ("cited",)
    assert not result.technical.quote_check.literal_value_found


def test_exact_quote_must_appear_in_a_cited_fragment() -> None:
    policy = ScientificValidationPolicy(
        policy_id="readings", version="1.0.0", semantic_validation_required=False,
        quote_requirements=(QuoteRequirement(attribute_id="date"),),
    )
    observation = Observation(
        observation_id="reading", entity_id="site", attribute_id="date",
        value="2025-01-01",
        extensions={"supporting_quote": "Released January 1, 2025."},
        evidence_fragment_ids=("cited",),
    )
    archived = fragment("actual", "Released January 1, 2025.")
    result = ScientificValidationService().validate(
        observation, policy, (fragment("cited", "Date unknown."), archived)
    )
    assert not result.technical.valid
    assert result.technical.quote_check.quote_fragment_ids == ()
    verified = ScientificValidationService().validate(
        observation.model_copy(update={"evidence_fragment_ids": ("actual",)}),
        policy, (archived,),
    )
    assert verified.technical.valid
    assert verified.scientific.supported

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


def test_literal_grouped_count_requires_an_explicit_english_source():
    from hikari.evidence.models import ArtifactType, SourceArtifact

    source = SourceArtifact(
        artifact_id="artifact", source_uri="https://public.example/report", artifact_type=ArtifactType.DOCUMENT,
        content_hash="a" * 64, local_path="report.txt", language="en",
    )
    quote = "The passage reports 18,055 people."
    observation = Observation(
        observation_id="count", entity_id="group", attribute_id="population", value=18055,
        evidence_fragment_ids=("cited",), extensions={"supporting_quote": quote},
    )
    policy = ScientificValidationPolicy(
        policy_id="reported-count", version="1.0.0", semantic_validation_required=False,
        quote_requirements=(QuoteRequirement(attribute_id="population", require_literal_value=True),),
    )
    fragments = (fragment("cited", quote),)
    validator = ScientificValidationService()
    assert validator.validate(observation, policy, fragments, source_artifacts={"artifact": source}).technical.valid
    assert not validator.validate(observation, policy, fragments).technical.valid
    assert not validator.validate(
        observation, policy, fragments, source_artifacts={"artifact": source.model_copy(update={"language": "de"})},
    ).technical.valid
    assert not validator.validate(
        observation.model_copy(update={"value": 18}), policy, fragments, source_artifacts={"artifact": source},
    ).technical.valid


def test_provisional_provider_text_cannot_verify_an_exact_source_quote() -> None:
    from hikari.evidence.models import ArtifactType, SourceArtifact

    passage = "Table 2 reported 251 measurements."
    source = SourceArtifact(
        artifact_id="artifact", source_uri="https://public.example/report", artifact_type=ArtifactType.WEBPAGE,
        content_hash="a" * 64, local_path="report.txt",
        metadata={"provider_metadata": {"snapshot_fidelity": "model_mediated_provisional"}},
    )
    policy = ScientificValidationPolicy(
        policy_id="readings", version="1.0.0", semantic_validation_required=False,
        quote_requirements=(QuoteRequirement(attribute_id="n", require_literal_value=True),),
    )
    observation = Observation(
        observation_id="n", entity_id="series", attribute_id="n", value=251,
        evidence_fragment_ids=("cited",), extensions={"supporting_quote": passage},
    )
    fragments = (fragment("cited", passage),)
    validator = ScientificValidationService()

    result = validator.validate(observation, policy, fragments, source_artifacts={"artifact": source})

    assert not result.technical.valid
    assert not result.technical.quote_check.matched
    exact = source.model_copy(update={"metadata": {"byte_preserving": True}})
    assert validator.validate(observation, policy, fragments, source_artifacts={"artifact": exact}).technical.valid

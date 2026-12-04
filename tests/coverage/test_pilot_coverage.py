from hashlib import sha256

from hikari.coverage.models import CoverageGapKind, CoverageObjective
from hikari.evidence.models import ArtifactType, EvidenceFragment, Observation, SourceArtifact


def _source(identifier, host, *, content=None, family=None):
    return SourceArtifact(
        artifact_id=identifier,
        source_uri=f"https://{host}/{identifier}",
        artifact_type=ArtifactType.WEBPAGE,
        content_hash=sha256((content or identifier).encode()).hexdigest(),
        local_path=f"{identifier}.html",
        metadata={"source_family_id": family} if family else {},
    )


def _fragment(identifier, artifact_id, *, content=None):
    return EvidenceFragment(
        fragment_id=identifier, artifact_id=artifact_id,
        content=content or identifier, extraction_method="synthetic",
    )


def _observation(identifier, fragment_id="f1", **overrides):
    return Observation.model_validate({
        "observation_id": identifier, "entity_id": "facility-a", "attribute_id": "count",
        "value": 5, "evidence_fragment_ids": (fragment_id,), **overrides,
    })


def _assess(observations, *, objective=None, observations_mode=False, target=1,
            fragments=None, artifacts=None, **coverage_metadata):
    from hikari.coverage.pilot import PilotCountingUnit, assess_pilot_coverage

    return assess_pilot_coverage(
        objective, observations, target=target,
        counting_unit=PilotCountingUnit.OBSERVATION if observations_mode else PilotCountingUnit.ENTITY,
        fragments=fragments if fragments is not None else {"f1": _fragment("f1", "s1")},
        artifacts=artifacts if artifacts is not None else {"s1": _source("s1", "first.test")},
        **coverage_metadata,
    )


def test_distinct_event_claims_at_one_entity_are_two_cited_observations():
    observations = [
        _observation("a", temporal_context={"event": "opening"}),
        _observation("b", temporal_context={"event": "closing"}, value=6),
    ]
    assessment = _assess(observations, observations_mode=True, target=2)

    assert assessment.count == 2
    assert assessment.satisfied
    assert set(assessment.observation_ids) == {"a", "b"}


def test_complete_rows_count_each_entity_once_even_with_multiple_cited_fields():
    observations = [_observation("a"), _observation("b", attribute_id="category", value="A")]
    objective = CoverageObjective(required_attributes=("count", "category"))

    assert _assess(observations, objective=objective).count == 1


def test_repeated_citation_and_equivalent_period_keys_do_not_inflate_observation_quota():
    observations = [
        _observation("a", temporal_context={"period": "2026"}),
        _observation("b", temporal_context={"temporal_period": "2026"}),
    ]

    assessment = _assess(observations, observations_mode=True, target=2)

    assert assessment.count == 1
    assert len(assessment.observation_ids) == 1
    assert not assessment.satisfied
    assert assessment.policy_satisfied
    assert [gap.kind for gap in assessment.gaps] == [CoverageGapKind.INSUFFICIENT_SUPPORTED_OBSERVATIONS]


def test_competing_values_abstain_for_the_same_scope_only():
    observations = [
        _observation("a", temporal_context={"period": "2026"}),
        _observation("b", temporal_context={"period": "2026"}, value=7),
        _observation("c", temporal_context={"period": "2027"}),
    ]

    assessment = _assess(observations, observations_mode=True, target=2)

    assert assessment.count == 1
    assert assessment.observation_ids == ("c",)
    assert CoverageGapKind.CONFLICTING_EVIDENCE in {gap.kind for gap in assessment.gaps}


def test_a_scientist_can_accept_a_claim_after_resolving_the_recorded_conflict():
    observation = _observation("a", conflict_group="reviewed-conflict")

    assert _assess([observation], observations_mode=True).count == 0
    assessment = _assess([observation], observations_mode=True, reviewed_observation_ids={"a"})

    assert assessment.count == 1
    assert assessment.satisfied


def test_required_fields_cannot_be_completed_using_different_observation_scopes():
    observations = [
        _observation("a", temporal_context={"year": 2025}),
        _observation("b", attribute_id="category", temporal_context={"year": 2026}),
    ]
    objective = CoverageObjective(required_attributes=("count", "category"))

    assessment = _assess(observations, objective=objective, observations_mode=True)

    assert assessment.count == 0
    assert not assessment.satisfied


def test_reviewed_completion_counts_only_same_scope_entity_rows():
    observations = [
        _observation("a", temporal_context={"year": 2025}),
        _observation("b", attribute_id="category", temporal_context={"year": 2026}),
        _observation("c", attribute_id="certificate", temporal_context={"year": 2025}),
    ]
    objective = CoverageObjective(required_attributes=("count",),
                                 entity_evidence_alternatives=(("category",), ("certificate",)))
    partial = _assess(observations[:2], objective=objective, require_compatible_scope=True)
    complete = _assess(observations, objective=objective, require_compatible_scope=True)
    assert partial.count == 0
    assert complete.count == 1
    assert complete.observation_ids == ("c", "a")


def test_reviewed_completion_preserves_global_scope_and_derivation_evidence():
    observations = [
        _observation("a", temporal_context={"year": 2025}),
        _observation("b", attribute_id="category", temporal_context={"year": 2026}),
        _observation("c", attribute_id="operand", temporal_context={"year": 2025}),
    ]
    objective = CoverageObjective(required_entities=("facility-a",), required_temporal_periods=("2025", "2026"),
                                 entity_evidence_alternatives=(("count",), ("category",)),
                                 derivation_components={"count": ("operand",)})
    result = _assess(observations, objective=objective, require_compatible_scope=True,
                     derivation_input_attributes={"a": ("operand",)})
    assert result.count == 1 and result.satisfied
    assert "c" not in result.observation_ids


def test_required_entities_and_scopes_gate_observation_quota():
    objective = CoverageObjective(
        required_entities=("facility-a", "facility-b"), required_attributes=("count",),
        required_geographic_units=("north", "south"), required_temporal_periods=("2025", "2026"),
    )
    observations = [
        _observation("a", geographic_context={"region": "north"}, temporal_context={"year": 2025}),
        _observation("b", entity_id="facility-c", geographic_context={"region": "south"},
                     temporal_context={"period": "2026"}),
        _observation("c", geographic_context={"region": "south"}, temporal_context={"period": "2027"}),
    ]

    assessment = _assess(observations, objective=objective, observations_mode=True)

    assert assessment.count == 1
    assert not assessment.satisfied
    assert not assessment.policy_satisfied
    assert {gap.kind for gap in assessment.gaps} == {
        CoverageGapKind.MISSING_ENTITY_ATTRIBUTE, CoverageGapKind.MISSING_GEOGRAPHY,
        CoverageGapKind.MISSING_TIME_PERIOD,
    }


def test_incomplete_alternative_and_unrelated_attributes_do_not_count():
    objective = CoverageObjective(
        required_attributes=("count",), entity_evidence_alternatives=(("duration",), ("source_type",)),
    )
    observations = [_observation("a"), _observation("b", attribute_id="notes")]

    assessment = _assess(observations, objective=objective)

    assert assessment.count == 0
    assert CoverageGapKind.MISSING_ENTITY_EVIDENCE in {gap.kind for gap in assessment.gaps}


def test_source_families_can_corroborate_the_same_claim_across_observations():
    objective = CoverageObjective(
        required_attributes=("count",), minimum_evidence_fragments=2,
        minimum_source_families_per_attribute=2,
    )
    observations = [_observation("a"), _observation("b", "f2")]
    assessment = _assess(
        observations, objective=objective, observations_mode=True,
        fragments={"f1": _fragment("f1", "s1"), "f2": _fragment("f2", "s2")},
        artifacts={"s1": _source("s1", "first.test"), "s2": _source("s2", "second.test")},
    )

    assert assessment.count == 1
    assert assessment.satisfied


def test_multiple_pages_from_one_declared_source_family_do_not_establish_independence():
    objective = CoverageObjective(required_attributes=("count",), minimum_source_families_per_attribute=2)
    assessment = _assess(
        [_observation("a"), _observation("b", "f2")], objective=objective, observations_mode=True,
        fragments={"f1": _fragment("f1", "s1"), "f2": _fragment("f2", "s2")},
        artifacts={"s1": _source("s1", "first.test", family="agency"),
                   "s2": _source("s2", "second.test", family="agency")},
    )

    assert assessment.count == 0
    assert CoverageGapKind.INSUFFICIENT_SOURCE_DIVERSITY in {gap.kind for gap in assessment.gaps}


def test_identical_source_copies_cannot_be_independent_or_duplicate_fragments():
    objective = CoverageObjective(
        required_attributes=("count",), minimum_evidence_fragments=2,
        minimum_source_families_per_attribute=2,
    )
    assessment = _assess(
        [_observation("a"), _observation("b", "f2")], objective=objective, observations_mode=True,
        fragments={"f1": _fragment("f1", "s1", content="5 seen"),
                   "f2": _fragment("f2", "s2", content="5 seen")},
        artifacts={"s1": _source("s1", "first.test", content="same source"),
                   "s2": _source("s2", "second.test", content="same source")},
    )

    assert assessment.count == 0
    assert {CoverageGapKind.INSUFFICIENT_EVIDENCE, CoverageGapKind.INSUFFICIENT_SOURCE_DIVERSITY} <= {
        gap.kind for gap in assessment.gaps
    }


def test_unresolved_citations_cannot_create_a_cited_observation():
    assessment = _assess([_observation("a", "missing-fragment")], observations_mode=True)

    assert assessment.count == 0
    assert not assessment.satisfied

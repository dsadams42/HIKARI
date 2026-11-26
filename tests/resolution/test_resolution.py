from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.evidence.models import Entity
from hikari.resolution.entities import EntityResolver
from hikari.resolution.models import (
    Coordinate,
    EntityCandidate,
    EntityQuery,
    Polygon,
    ResolutionMethod,
    ResolutionStatus,
    SpatialStatus,
)
from hikari.resolution.spatial import associate_point, haversine_distance_m, point_in_polygon


def _candidate(
    identifier: str,
    label: str,
    *,
    aliases: tuple[str, ...] = (),
    registry_id: str | None = None,
    coordinate: Coordinate | None = None,
    attributes: dict[str, object] | None = None,
) -> EntityCandidate:
    return EntityCandidate(
        entity=Entity(
            entity_id=identifier,
            semantic_type="synthetic_station",
            labels=(label,),
            attributes=attributes or {},
        ),
        aliases=aliases,
        identifiers={"registry": registry_id} if registry_id else {},
        coordinate=coordinate,
        evidence_fragment_ids=(f"fragment-{identifier}",),
    )


def test_exact_identifier_match_has_inspectable_method_and_evidence() -> None:
    candidates = (
        _candidate("entity-a", "Station Alpha", registry_id="A-001"),
        _candidate("entity-b", "Station Beta", registry_id="B-001"),
    )
    query = EntityQuery(
        label="A differently written name",
        semantic_type="synthetic_station",
        identifiers={"registry": "A-001"},
    )

    decision = EntityResolver().resolve(query, candidates)

    assert decision.status is ResolutionStatus.MATCHED
    assert decision.chosen_entity_id == "entity-a"
    assert decision.method is ResolutionMethod.EXACT_IDENTIFIER
    assert decision.requires_human_review is False
    assert decision.supporting_evidence_fragment_ids == ("fragment-entity-a",)


def test_normalized_alias_match_is_deterministic() -> None:
    candidate = _candidate(
        "entity-a", "North Monitoring Station", aliases=("Station North-1",)
    )

    decision = EntityResolver().resolve(
        EntityQuery(label=" station  north 1 ", semantic_type="synthetic_station"),
        (candidate,),
    )

    assert decision.status is ResolutionStatus.MATCHED
    assert decision.method is ResolutionMethod.NORMALIZED_LABEL
    assert decision.chosen_entity_id == "entity-a"


def test_similarity_is_a_reviewable_candidate_not_an_unsupported_auto_merge() -> None:
    candidate = _candidate("entity-a", "Riverside Monitoring Station")

    decision = EntityResolver(similarity_threshold=0.8).resolve(
        EntityQuery(label="Riverside Monitor Station", semantic_type="synthetic_station"),
        (candidate,),
    )

    assert decision.status is ResolutionStatus.MATCHED
    assert decision.method is ResolutionMethod.SIMILARITY
    assert decision.chosen_entity_id == "entity-a"
    assert decision.requires_human_review is True
    assert decision.candidates[0].score >= 0.8


def test_same_normalized_name_for_two_entities_abstains_from_merge() -> None:
    candidates = (
        _candidate("entity-a", "Station Alpha"),
        _candidate("entity-b", "Station-Alpha"),
    )

    decision = EntityResolver().resolve(
        EntityQuery(label="Station Alpha", semantic_type="synthetic_station"),
        candidates,
    )

    assert decision.status is ResolutionStatus.AMBIGUOUS
    assert decision.chosen_entity_id is None
    assert decision.requires_human_review is True
    assert {item.entity_id for item in decision.candidates} == {"entity-a", "entity-b"}


def test_conflicting_context_is_preserved_and_prevents_conflation() -> None:
    candidate = _candidate(
        "entity-a",
        "Station Alpha",
        coordinate=Coordinate(latitude=40.0, longitude=-75.0),
        attributes={"category": "air"},
    )
    query = EntityQuery(
        label="Station Alpha",
        semantic_type="synthetic_station",
        coordinate=Coordinate(latitude=41.0, longitude=-75.0),
        attributes={"category": "water"},
    )

    decision = EntityResolver(max_context_distance_m=5_000).resolve(query, (candidate,))

    assert decision.status is ResolutionStatus.CONFLICT
    assert decision.chosen_entity_id is None
    assert "category" in decision.conflicts
    assert "coordinate_distance" in decision.conflicts


def test_coordinate_validation_and_haversine_distance() -> None:
    with pytest.raises(ValidationError):
        Coordinate(latitude=91, longitude=0)
    with pytest.raises(ValidationError):
        Coordinate(latitude=0, longitude=181)

    equator_a = Coordinate(latitude=0, longitude=0)
    equator_b = Coordinate(latitude=0, longitude=1)
    assert haversine_distance_m(equator_a, equator_b) == pytest.approx(
        111_195, rel=0.002
    )


def test_point_in_polygon_distinguishes_inside_outside_and_boundary() -> None:
    polygon = Polygon(
        polygon_id="region-a",
        vertices=(
            Coordinate(latitude=0, longitude=0),
            Coordinate(latitude=0, longitude=2),
            Coordinate(latitude=2, longitude=2),
            Coordinate(latitude=2, longitude=0),
        ),
    )

    assert point_in_polygon(Coordinate(latitude=1, longitude=1), polygon) is SpatialStatus.INSIDE
    assert point_in_polygon(Coordinate(latitude=3, longitude=1), polygon) is SpatialStatus.OUTSIDE
    assert point_in_polygon(Coordinate(latitude=0, longitude=1), polygon) is SpatialStatus.BOUNDARY


def test_spatial_association_requires_review_on_boundary_or_overlap() -> None:
    region_a = Polygon(
        polygon_id="region-a",
        vertices=(
            Coordinate(latitude=0, longitude=0),
            Coordinate(latitude=0, longitude=2),
            Coordinate(latitude=2, longitude=2),
            Coordinate(latitude=2, longitude=0),
        ),
    )
    region_b = Polygon(
        polygon_id="region-b",
        vertices=(
            Coordinate(latitude=0, longitude=1),
            Coordinate(latitude=0, longitude=3),
            Coordinate(latitude=2, longitude=3),
            Coordinate(latitude=2, longitude=1),
        ),
    )

    overlap = associate_point(Coordinate(latitude=1, longitude=1.5), (region_a, region_b))
    boundary = associate_point(Coordinate(latitude=0, longitude=0.5), (region_a,))
    unmatched = associate_point(Coordinate(latitude=5, longitude=5), (region_a, region_b))

    assert overlap.status is SpatialStatus.AMBIGUOUS
    assert overlap.region_ids == ("region-a", "region-b")
    assert overlap.requires_human_review is True
    assert boundary.status is SpatialStatus.BOUNDARY
    assert boundary.requires_human_review is True
    assert unmatched.status is SpatialStatus.OUTSIDE
    assert unmatched.region_ids == ()

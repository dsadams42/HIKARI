from hikari.coverage.models import CoverageObjective, CoverageRecord
from hikari.coverage.service import CoverageService


def record(attribute: str, **changes) -> CoverageRecord:
    values = {
        "observation_id": "obs-" + attribute, "entity_id": "station",
        "attribute_id": attribute, "evidence_fragment_ids": ("fragment",),
        "source_family_ids": ("publisher",), "review_status": "accepted",
    }
    return CoverageRecord(**(values | changes))


def test_selects_missing_attributes_from_the_closest_supported_combination() -> None:
    objective = CoverageObjective(
        required_entities=("station",),
        entity_evidence_alternatives=(("flow", "duration"), ("volume", "density", "period")),
    )
    result = CoverageService().assess(
        objective, (record("flow"), record("duration", supported=False), record("volume")),
    )
    assert not result.satisfied
    assert [(gap.entity_id, gap.attribute_id) for gap in result.gaps] == [
        ("station", "duration"),
    ]
    completed = CoverageService().assess(objective, (record("flow"), record("duration")))
    assert completed.satisfied


def test_rejected_or_conflicting_evidence_does_not_complete_an_entity() -> None:
    objective = CoverageObjective(
        entity_evidence_alternatives=(("flow",),),
    )
    result = CoverageService().assess(
        objective,
        (record("flow", review_status="rejected"), record("flow", conflicting=True)),
    )
    assert not result.satisfied
    assert any(gap.attribute_id == "flow" for gap in result.gaps)

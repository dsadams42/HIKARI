from hikari.collection.search_table import build_search_table, identify_search_row
from hikari.coverage.models import CoverageObjective, CoverageRecord
from hikari.discovery.service import EntityDiscoveryTarget
from hikari.evidence.models import Observation
from hikari.projects.output_design import OutputDesign


def test_quoted_public_entity_label_may_contain_typographic_dashes():
    label = "Lakeside Station – Northern Network"
    match = identify_search_row(
        collection_id="monitoring", label=label, proposed_id="lakeside", geography={},
        fragments={"release": f"The {label} reported a new measurement."},
        target=None, approved_identities={}, required_ids=(),
    )
    assert match is not None
    assert match.label == label
    assert match.evidence_fragment_ids == ("release",)


def test_only_compatible_observations_satisfy_per_entity_corroboration():
    requirement = CoverageObjective(required_attributes=("measurement",), minimum_source_families_per_attribute=2)
    records = tuple(
        CoverageRecord(observation_id=f"observation-{i}", entity_id="site", attribute_id="measurement",
                       evidence_fragment_ids=(f"fragment-{i}",), source_family_ids=(f"source-{i}",))
        for i in (1, 2)
    )
    observations = {record.observation_id: Observation(
        observation_id=record.observation_id, entity_id=record.entity_id,
        attribute_id=record.attribute_id, value=12, unit="m",
        temporal_context={"period": "2024"}, evidence_fragment_ids=record.evidence_fragment_ids,
    ) for record in records}

    single = build_search_table(requirement, ("measurement",), records[:1], observations)
    assert single.rows[0].cells[0].status == "insufficient"
    combined = build_search_table(requirement, ("measurement",), records, observations)
    assert combined.rows[0].cells[0].status == "supported"
    assert combined.rows[0].cells[0].value == 12
    assert combined.rows[0].cells[0].unit == "m"
    assert combined.advanced(single, requirement)
    assert not combined.advanced(combined, requirement)

    observations["observation-2"] = observations["observation-2"].model_copy(update={
        "temporal_context": {"period": "2025"},
    })
    incompatible = build_search_table(requirement, ("measurement",), records, observations)
    assert incompatible.rows[0].cells[0].status == "conflicting"
    assert incompatible.rows[0].cells[0].value is None
    assert incompatible.rows[0].cells[0].observation_ids == ("observation-1", "observation-2")
    assert not incompatible.advanced(single, requirement)


def test_complete_row_never_combines_out_of_scope_periods():
    columns = ("temperature", "conductance")
    records = tuple(CoverageRecord(observation_id=attribute, entity_id="site", attribute_id=attribute,
        temporal_period=period, evidence_fragment_ids=(f"fragment-{attribute}",), source_family_ids=("source",))
        for attribute, period in zip(columns, ("2024", "2025"), strict=True))
    observations = {record.observation_id: Observation(observation_id=record.observation_id,
        entity_id="site", attribute_id=record.attribute_id, value=12, temporal_context={"period": record.temporal_period})
        for record in records}
    exact = CoverageObjective(required_attributes=columns, required_temporal_periods=("2025",))
    table = build_search_table(exact, columns, records, observations)
    assert table.complete_rows == 0
    assert [(gap.entity_id, gap.attribute_id) for gap in table.gaps()] == [("site", "temperature")]
    unconstrained = build_search_table(CoverageObjective(required_attributes=columns), columns, records, observations)
    assert unconstrained.complete_rows == 0
    assert all(cell.status == "conflicting" for cell in unconstrained.rows[0].cells)


def test_alternative_uses_a_complete_compatible_evidence_set():
    fields = ("width", "capacity", "certificate")
    requirement = CoverageObjective(required_attributes=("width",),
                                    entity_evidence_alternatives=(("capacity",), ("certificate",)))
    records = tuple(CoverageRecord(observation_id=field, entity_id="product", attribute_id=field,
        temporal_period=period, evidence_fragment_ids=(field,), source_family_ids=(field,))
        for field, period in zip(fields, ("2024", "2025", "2024"), strict=True))
    observations = {row.observation_id: Observation(observation_id=row.observation_id, entity_id=row.entity_id,
        attribute_id=row.attribute_id, value=1) for row in records}
    table = build_search_table(requirement, fields, records, observations)
    assert table.complete_rows == 1
    assert not table.gaps()
    assert {cell.attribute_id for cell in table.rows[0].cells if cell.required} == {"width", "certificate"}


def test_identity_requires_literal_attestation_and_rejects_a_contradictory_location():
    target = EntityDiscoveryTarget(entity_id="site", label="North Park", identity_context={"city": "Marshport"})
    parameters = {
        "collection_id": "run", "proposed_id": "different-model-id", "label": "North Park",
        "target": target, "approved_identities": {}, "required_ids": (),
    }
    assert identify_search_row(**parameters, geography={"city": "Lakeside"},
                               fragments={"fragment": "North Park in Lakeside."}) is None
    assert identify_search_row(**parameters, geography={}, fragments={"fragment": "This report has no name."}) is None
    match = identify_search_row(**parameters, geography={"city": "Marshport"},
                                fragments={"fragment": "North Park in Marshport."})
    assert match is not None and match.entity_id == target.entity_id
    assert match.evidence_fragment_ids == ("fragment",)


def test_explicit_output_roles_override_legacy_coverage_without_requiring_entire_extractions():
    design = OutputDesign.model_validate({"fields": [
        {"name": "title", "data_type": "string", "required": True},
        {"name": "license", "data_type": "string", "required": False},
        {"name": "release", "data_type": "string"},
    ]})
    assert design.required_measurements(("license", "release")) == ("title", "release")
    assert design.measurement_schema()["required"] == []
    assert design.model_dump(mode="json")["fields"][1]["required"] is False
    assert "required" not in design.model_dump(mode="json")["fields"][2]


def test_identically_named_entities_need_a_discriminator_when_both_are_known():
    west = EntityDiscoveryTarget(entity_id="west", label="North Park", identity_context={"city": "Marshport"})
    east = EntityDiscoveryTarget(entity_id="east", label="North Park", identity_context={"city": "Lakeside"})
    options = dict(collection_id="run", label="North Park", proposed_id="model-name", approved_identities={},
                   required_ids=(), known_identities=(west, east))
    assert identify_search_row(**options, target=None, geography={}, fragments={"f": "North Park."}) is None
    assert identify_search_row(**options, target=west, geography={}, fragments={"f": "North Park."}) is None
    match = identify_search_row(**options, target=west, geography={"city": "Marshport"},
                                fragments={"f": "North Park is in Marshport."})
    assert match is not None and match.entity_id == west.entity_id

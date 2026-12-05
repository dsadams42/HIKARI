"""Execute the six controlled Phase VI geographic probes. All places are fictional."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from pyarrow import BufferReader, parquet

from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.backends.mock import MockReasoningBackend
from hikari.discovery.service import DiscoveryObjective, ScientificDiscoveryService
from hikari.evidence.models import Entity, EvidenceFragment, Observation
from hikari.resolution.entities import EntityResolver
from hikari.resolution.models import EntityCandidate, EntityQuery
from hikari.validation.models import ScientificValidationPolicy
from hikari.validation.service import ScientificValidationService
from hikari.workflow.artifact_catalog import ARTIFACT_OPERATORS


def stage(root, filename, value):
    path = root / filename
    path.write_bytes(value if isinstance(value, bytes) else json.dumps(value, sort_keys=True).encode())
    return path


def run(root, capability, inputs, config=None, *, reasoner=None):
    operator = ARTIFACT_OPERATORS[capability]
    return operator.execute(
        operator.config_model.model_validate(config or {}), inputs,
        workspace=root, provider=None, reasoner=reasoner,
    )


def candidate(identifier, parent):
    return EntityCandidate(
        entity=Entity(entity_id=identifier, semantic_type="municipality", labels=("Springfield",),
                      attributes={"parent": parent}),
        identifiers={"register-v1": identifier},
        evidence_fragment_ids=(f"ref-{identifier}",),
    )


def layer_feature(identifier, name, parent, west):
    ring = [[west, 39], [west + 0.2, 39], [west + 0.2, 39.2], [west, 39.2], [west, 39]]
    return {"type": "Feature", "id": identifier,
            "properties": {"gid": identifier, "name": name, "parent": parent},
            "geometry": {"type": "Polygon", "coordinates": [ring]}}


def geo_layer(*features):
    return {"type": "FeatureCollection", "features": list(features)}


def observed(identifier, entity, value, field, *, grain, date, correspondence=None):
    return {"observation_id": identifier, "entity_id": entity, "attribute_id": field,
            "value_json": json.dumps(value), "unit": "people" if field == "people" else None,
            "evidence_json": json.dumps([{"artifact_id": "publisher-table", "fragment_id": identifier}]),
            "review_status": "draft", "validation_status": "supported_draft",
            "reference_date": date, "grain": grain, "correspondence_id": correspondence}


def exact_identifier(root, boundaries):
    current = candidate("A", "North")
    decision = EntityResolver().resolve(
        EntityQuery(label="Alternate spelling", semantic_type="municipality", identifiers={"register-v1": "A"}),
        (current,),
    )
    quote = "The 2025-01-01 report lists 19 people for municipality register ID A."
    fragment = EvidenceFragment(fragment_id="o-1", artifact_id="publisher-table", content=quote,
                                extraction_method="controlled table transcription")
    evidence = Observation(observation_id="o-1", entity_id="report-a", attribute_id="people", value=19, unit="people",
                           evidence_fragment_ids=(fragment.fragment_id,), geographic_context={"area_id": "A"},
                           extensions={"supporting_quote": quote})
    policy = ScientificValidationPolicy.model_validate({
        "policy_id": "fixture-geographic-scope", "version": "1.0.0", "semantic_validation_required": False,
        "quote_requirements": [{"attribute_id": "people", "require_literal_value": True}],
        "applicability_requirements": [{"attribute_id": "people", "context_from_task": {"geographic_context.area_id": "area"}}],
    })
    validator = ScientificValidationService()
    validated = validator.validate(evidence, policy, (fragment,), task_parameters={"area": "A"})
    wrong_area = validator.validate(evidence, policy, (fragment,), task_parameters={"area": "B"})
    assert validated.scientific.disposition.value == "supported_draft" and not validated.authoritative
    assert wrong_area.scientific.disposition.value == "rejected_technical"
    document = stage(root, "identifier-observations.json",
                     [observed("o-1", "report-a", 19, "people", grain="municipality",
                               date="2025-01-01", correspondence=decision.chosen_entity_id)])
    assemble = run(root, "scientific_record_assembly", {"observations": document}, {
        "entity_key": "correspondence_id", "group_keys": ["grain"],
        "fields": {"count": {"attributes": ["people"], "unit": "people"}},
    })
    records = json.loads(assemble["dataset"])
    assert records[0]["correspondence_id"] == "A" and records[0]["count"] == 19
    integration = {"operation": "left_join", "left_keys": ["correspondence_id"], "right_keys": ["gid"],
                   "cardinality": "many_to_one", "compatibility_basis": "Shared register-v1 identifier in fixture."}
    table = stage(root, "assembled-table.json", assemble["dataset"])
    try:
        run(root, "dataset_integration", {"left": table, "right": boundaries}, integration)
    except ValueError as exc:
        assert "geometry-preserving operator" in str(exc)
        direct_join = str(exc)
    else:
        raise AssertionError("Phase VI direct geographic join unexpectedly accepted the GeoJSON layer")
    # Deliberate Phase VI workaround. Manually project the independently supplied reference as tabular WKT.
    flat = stage(root, "manual-reference-table.json", [{"gid": "A",
        "wkt": "POLYGON ((-104 39,-103.8 39,-103.8 39.2,-104 39.2,-104 39))"}])
    integrated = run(root, "dataset_integration", {"left": table, "right": flat}, integration)
    converted = run(root, "geographic_dataset_construction",
                    {"dataset": stage(root, "joined.json", integrated["dataset"])},
                    {"crs": "OGC:CRS84", "feature_id_field": "correspondence_id", "geometry_field": "wkt",
                     "geometry_types": ["Polygon"]})
    export = run(root, "geoparquet_export", {"dataset": stage(root, "reconstructed.geojson", converted["dataset"])})
    result = parquet.read_table(BufferReader(export["dataset"].content), use_threads=False)
    assert result.num_rows == 1 and result["feature_id"].to_pylist() == ["A"]
    assert result["count"].to_pylist() == [19] and b"geo" in result.schema.metadata
    readback = json.loads(run(root, "artifact_readback",
        {"dataset": stage(root, "identifier-geography.parquet", export["dataset"].content)}, {
            "products": {"dataset": {"format": "geoparquet", "primary_key": ["feature_id"], "crs": "OGC:CRS84"}},
        })["report"])
    assert readback["valid"] and readback["verification_scope"] == "structural"
    return {"decision": decision.model_dump(mode="json"), "direct_join_refusal": direct_join,
            "validation": {"exact_scope": validated.scientific.disposition.value,
                           "different_scope": wrong_area.scientific.disposition.value},
            "structural_readback": readback,
            "manual_wkt_workaround": {"rows": result.num_rows, "count": result["count"].to_pylist()[0],
                                      "feature_id": result["feature_id"].to_pylist()[0],
                                      "structural_report": json.loads(converted["report"])},
            "assembly": json.loads(assemble["report"]), "integration": json.loads(integrated["report"])}


def names_without_geometry(root, boundaries):
    doc = "The municipality field contains place names. Use the register for the municipality boundaries."
    source = stage(root, "reported-names.csv", b"municipality\nSpringfield\n")
    profile = run(root, "dataset_profiling", {"dataset": source}, {"mode": "full"})
    profile_path = stage(root, "named-profile.json", profile["profile"])
    profile_result = json.loads(profile["profile"])
    assert profile_result["metadata"]["field_names"] == ["municipality"]
    semantic = run(root, "dataset_semantic_assessment", {
        "profile": profile_path, "documentation": stage(root, "dictionary.txt", doc.encode()),
    }, {"intended_use": "Identify exact municipality geography and reference requirements."},
        reasoner=MockReasoningBackend({
            "unit_of_analysis": "municipality", "fields": [{"field": "municipality", "interpretation": "place name",
                "unit": "", "status": "documented", "documentation_excerpt": doc}],
            "limitations": ["No geometry, date, or parent region in the reported table."],
            "resource_requests": ["Municipality boundary register and geography vintage"],
        }))
    result = json.loads(semantic["assessment"])
    assert result["status"] == "proposed"
    uri = "https://reference.example/official-municipality-boundaries"
    fixture = stage(root, "approved-replay.json", {
        "searches": {"municipality boundaries Fictional Republic official report":
                     [{"uri": uri, "title": "Fictional Republic municipality boundaries"}]},
        "documents": {uri: {"media_type": "application/geo+json", "content": boundaries.read_text()}},
    })
    provider = ReplayAcquisitionProvider(fixture, cache_root=root / "replay-cache",
                                         budget=AcquisitionBudget(max_requests=4, max_results=20, max_bytes=100_000))
    service = ScientificDiscoveryService(provider)
    discovery = service.discover(DiscoveryObjective(
        scientific_need="Find an authoritative municipality reference", terminology=("municipality boundaries",),
        geographic_constraints=("Fictional Republic",), preferred_domains=("reference.example",), max_queries=1,
    ))
    acquired, = service.acquire_selected(discovery)
    assert acquired.content == boundaries.read_bytes()
    return {"metadata": profile_result["metadata"], "semantic_assessment": result,
            "query": list(discovery.queries), "selected_uri": acquired.uri, "source_sha256": acquired.content_hash,
            "interpretation_backend": "fixed mock response", "discovery_provider": "synthetic replay fixture"}


def geographic_hierarchy():
    resolver = EntityResolver()
    north = candidate("A", "North")
    south = candidate("B", "South")
    uses_parent = EntityQuery(label="Springfield", semantic_type="municipality", attributes={"parent": "North"})
    unrestricted = resolver.resolve(uses_parent, (north, south))
    manually_scoped = resolver.resolve(uses_parent, (north,))
    invalid_identifier = resolver.resolve(
        EntityQuery(label="Springfield", semantic_type="municipality", identifiers={"register-v1": "wrong"}),
        (north,),
    )
    assert unrestricted.status.value == "ambiguous" and manually_scoped.chosen_entity_id == "A"
    assert invalid_identifier.method.value == "exact_label"
    return {"parent_supplied": unrestricted.model_dump(mode="json"),
            "manual_prefilter": manually_scoped.model_dump(mode="json"),
            "wrong_identifier_falls_back_to_name": invalid_identifier.model_dump(mode="json")}


def spatial(root, boundaries):
    inputs = stage(root, "public-fixture-positions.json",
                   [{"sample_id": "pt-a", "lon": -103.9, "lat": 39.1},
                    {"sample_id": "pt-out", "lon": -103.4, "lat": 39.1}])
    points = run(root, "geographic_dataset_construction", {"dataset": inputs}, {
        "crs": "OGC:CRS84", "feature_id_field": "sample_id", "latitude_field": "lat", "longitude_field": "lon",
    })
    result = json.loads(run(root, "vector_spatial_analysis", {
        "left": stage(root, "constructed-points.geojson", points["dataset"]), "right": boundaries,
    }, {"operation": "point_in_polygon", "analysis_crs": "EPSG:32613"})["report"])
    assert result["matches"] == [{"left_feature": 1, "right_feature": 1, "relation": "interior"}]
    assert result["unmatched_left_features"] == [2]
    assert ARTIFACT_OPERATORS["vector_spatial_analysis"].outputs == {"report": "vector_spatial_report"}
    return result


def cross_source(root):
    def claim(identifier, artifact, **updates):
        return {"claim_id": identifier, "value": "17", "origin_id": "source-support",
                "quantity": "group-size", "unit": "people", "area_ids": ["report-group"],
                "observed_from": "2025-01-01", "observed_through": "2025-01-19", "published_on": "2025-02-01",
                "citation": {"artifact_id": artifact, "artifact_sha256": hashlib.sha256(artifact.encode()).hexdigest(),
                             "fragment_id": f"fragment-{identifier}"}, **updates}

    assertions = [claim("reference", "site-description"), claim("demographic", "survey", origin_id="demographic-origin")]
    report = json.loads(run(root, "source_relationship_assessment",
                           {"evidence": stage(root, "independent-claims.json", {"claims": assertions})})["report"])
    assert report["relationships"][0]["kind"] == "independence_unestablished"
    conflicting_scope = [assertions[0], claim("wrong-scope", "survey", reports_claim_id="reference", area_ids=["different"])]
    try:
        run(root, "source_relationship_assessment",
            {"evidence": stage(root, "conflicting-claims.json", {"claims": conflicting_scope})})
    except ValueError as exc:
        assert "same quantity, unit, geography" in str(exc)
    else:
        raise AssertionError("Phase VI accepted a contradictory declared cross-source repeat")
    compatible_documentation = [assertions[0], claim("reprint", "survey", reports_claim_id="reference")]
    repeat = json.loads(run(root, "source_relationship_assessment",
                           {"evidence": stage(root, "published-repeat.json", {"claims": compatible_documentation})})["report"])
    assert repeat["relationships"][0]["kind"] == "declared_repeat"
    return {"coincident_scope": report["relationships"], "explicit_documentary_relationship": repeat["relationships"],
            "scope_conflict_refused": True, "geometry_to_measurement_membership": "unestablished"}


def aggregate(root):
    rows = [observed("o-2", "reported-group", 17, "people", grain="group", date="2025-01-19"),
            observed("o-3", "reported-group", 2, "site_count", grain="group", date="2025-01-19"),
            observed("o-4", "reported-group", 18, "people", grain="group", date="2025-02-19")]
    table = stage(root, "group-assertions.json", rows)
    result = run(root, "scientific_record_assembly", {"observations": table}, {
        "group_keys": ["grain"], "include_partial": True,
        "fields": {"reported_people": {"attributes": ["people"], "unit": "people"},
                   "reported_sites": {"attributes": ["site_count"], "required": False}},
    })
    records = json.loads(result["dataset"])
    assert len(records) == 2
    by_date = {item["reference_date"]: item for item in records}
    assert by_date["2025-01-19"]["reported_people"] == 17 and by_date["2025-01-19"]["reported_sites"] == 2
    assert by_date["2025-02-19"]["reported_people"] == 18 and by_date["2025-02-19"]["reported_sites"] is None
    assert {row["entity_id"] for row in records} == {"reported-group"}
    return {"records": records, "aggregate_scope": "group", "membership": "unknown", "allocated_rows": 0}


def execute(root):
    boundaries = stage(root, "reference.geojson",
                       geo_layer(layer_feature("A", "Springfield", "North", -104),
                                 layer_feature("B", "Springfield", "South", -103.6)))
    return {"fixture": "Synthetic controlled methods, no learned or independent assessment",
            "head": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "explicit_identifier_linkage": exact_identifier(root, boundaries),
            "geographic_names_without_geometry": names_without_geometry(root, boundaries),
            "geographic_hierarchy": geographic_hierarchy(),
            "spatial_containment": spatial(root, boundaries),
            "cross_source_correspondence": cross_source(root),
            "unresolved_aggregate_scope": aggregate(root)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as temporary:
        args.output.write_text(json.dumps(execute(Path(temporary)), indent=2, sort_keys=True) + "\n", encoding="utf-8")

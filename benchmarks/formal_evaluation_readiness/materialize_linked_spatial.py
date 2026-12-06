"""Read a published draft's exact link keys and stage a review-only spatial view."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from pyarrow import BufferReader, parquet
from shapely import from_wkb
from shapely.geometry import mapping

from hikari.inventory.workflow_adapters import ArtifactPayload
from hikari.workflow.artifact_catalog import ARTIFACT_OPERATORS


def unique_index(table, key: str) -> dict:
    rows = table.to_pylist()
    by_id = {row[key]: row for row in rows}
    if None in by_id or len(by_id) != len(rows):
        raise ValueError(f"Expected distinct populated {key} values.")
    return by_id


def stage(draft_run: Path, output: Path) -> None:
    summary = json.loads((draft_run / "summary.json").read_bytes())
    input_digests, tables = {}, {}
    for name in ("population", "relationships", "geography"):
        raw = (draft_run / "drafts" / f"{name}.parquet").read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if summary["deliverables"][name]["reference"]["content_hash"] != digest:
            raise ValueError(f"The {name} draft differs from its recorded artifact.")
        input_digests[name] = digest
        tables[name] = parquet.read_table(BufferReader(raw))
    population = unique_index(tables["population"], "record_id")
    geography = unique_index(tables["geography"], "reference_id")
    relationships = unique_index(tables["relationships"], "observation_id")
    rows = []
    for record_id, relation in relationships.items():
        reference_id = relation["reference_id"]
        if record_id not in population:
            raise ValueError("The relationship does not reference a valid population record.")
        if relation["status"] != "matched":
            if reference_id is not None:
                raise ValueError("An unresolved relationship has a populated geographic key.")
            continue
        if reference_id not in geography or relation["temporal_status"] != "compatible":
            raise ValueError("The resolved relationship has no compatible feature.")
        feature = geography[reference_id]
        rows.append({
            **population[record_id],
            "reference_id": reference_id,
            "geographic_relationship": relation["relationship"],
            "measurement_attribution": relation["measurement_attribution"],
            "reference_vintage": relation["reference_vintage"],
            "geographic_grain": feature["geographic_grain"],
            "geometry_json": mapping(from_wkb(feature["geometry"])),
        })
    if not rows:
        raise ValueError("No linked scientific draft is available.")
    output.mkdir(parents=True)
    source = output / "linked-input.json"
    source.write_text(json.dumps(rows, sort_keys=True, allow_nan=False), encoding="utf-8")

    def operate(capability: str, path: Path, configuration: dict):
        operator = ARTIFACT_OPERATORS[capability]
        return operator.execute(operator.config_model.model_validate(configuration),
                                {"dataset": path}, workspace=output, provider=None)

    layer = operate("geographic_dataset_construction", source, {
        "crs": "OGC:CRS84", "geometry_field": "geometry_json", "geometry_encoding": "geojson",
        "feature_id_field": "record_id", "geometry_types": ["Point", "Polygon", "MultiPolygon"],
    })
    geographic = output / "linked.geojson"
    geographic.write_bytes(layer["dataset"])
    (output / "construction.json").write_bytes(layer["report"])
    exported = operate("geoparquet_export", geographic, {})["dataset"]
    destination = output / "linked.geoparquet"
    destination.write_bytes(exported.content if isinstance(exported, ArtifactPayload) else exported)
    report = operate("artifact_readback", destination, {
        "products": {"dataset": {"format": "geoparquet", "primary_key": ["record_id"], "crs": "OGC:CRS84"}},
    })["report"]
    (output / "readback.json").write_bytes(report)
    receipt = {
        "rows": len(rows), "input_sha256": input_digests,
        "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "structural_readback": json.loads(report)["valid"], "crs": "OGC:CRS84",
        "scientific_review": "pending", "release": "draft_only",
    }
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    if not receipt["structural_readback"]:
        raise ValueError("The linked spatial view failed structural readback.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft_run", type=Path)
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    stage(arguments.draft_run, arguments.output)

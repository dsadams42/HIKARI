"""Prepare public historical shelter development episodes using the existing grouped intake."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from shapely.geometry import Polygon

ROOT = Path(__file__).parent / "historical"
ASTRODOME = "nps-nris:13001099"
CDC_NOTE = "https://stacks.cdc.gov/view/cdc/27905/cdc_27905_DS1.pdf#page=5"
CDC_GROUP = "https://www.cdc.gov/mmwr/preview/mmwrhtml/mm5440a3.htm"
NPS = "https://npgallery.nps.gov/GetAsset/ca38731b-5adf-424f-8b2f-f545df623d71#page=23"
RING = [
    (-95.409323, 29.686339), (-95.407024, 29.686326), (-95.406350, 29.685675),
    (-95.406091, 29.684863), (-95.406531, 29.683874), (-95.407770, 29.683394),
    (-95.409197, 29.683234), (-95.409323, 29.686339),
]


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_row(path: Path, value: dict) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(value), lineterminator="\n")
        writer.writeheader()
        writer.writerow(value)


def episode(output: Path, name: str, place: str, row: dict, geography: dict | None = None) -> None:
    folder = output / "episodes" / name
    write_json(folder / "input.json", {
        "task": "Collect a historical emergency shelter people count at the reporting grain in the source.",
        "event": "Hurricane Katrina", "place": place, "country": "US", "locality": "Houston, Texas",
    })
    write_row(folder / "population.csv", {"record_id": name, "shelter_name": place, "unit": "person", **row})
    write_row(folder / "scope.csv", {
        "record_id": name, "reporting_scope": row["reporting_scope"], "link_status": row["link_status"],
        "coverage_note": (
            "The later listed-property geometry gives a historical public venue reference. "
            "The shelter operating area and date-specific occupancy perimeter are unknown."
            if geography else "Retain one aggregate and abstain on individual site counts and service footprints."
        ),
    })
    products = [
        {"name": "population", "kind": "table", "path": "population.csv", "primary_key": ["record_id"]},
        {"name": "scope", "kind": "table", "path": "scope.csv", "primary_key": ["record_id"]},
    ]
    relationships = [{
        "kind": "shared_entity", "source": "population", "target": "scope",
        "source_keys": ["record_id"], "target_keys": ["record_id"], "cardinality": "one_to_one",
    }]
    if geography:
        write_json(folder / "geography.geojson", {"type": "FeatureCollection", "features": [geography]})
        products.append({
            "name": "geography", "kind": "geographic_vector", "path": "geography.geojson",
            "primary_key": ["entity_id"],
        })
        relationships.append({
            "kind": "foreign_key", "source": "population", "target": "geography",
            "source_keys": ["geometry_entity_id"], "target_keys": ["entity_id"], "cardinality": "one_to_one",
        })
    write_json(folder / "products.json", {"schema_version": 1, "products": products, "relationships": relationships})


def prepare(output: Path) -> None:
    shape = Polygon(RING)
    if shape.is_empty or not shape.is_valid:
        raise ValueError("The transcribed NPS registration boundary is invalid.")
    episode(output, "katrina-astrodome", "Houston Astrodome", {
        "population_count": 23000, "measure_kind": "retrospective_reported_capacity_reached",
        "population_definition": "displaced Hurricane Katrina evacuees sheltered at Houston Astrodome",
        "reporting_scope": "individual_shelter", "reference_start": "", "reference_end": "",
        "source_url": CDC_NOTE, "source_locator": "Page 5, first paragraph",
        "geometry_entity_id": ASTRODOME, "link_status": "public_venue_reference_for_review",
    }, {
        "type": "Feature", "id": ASTRODOME, "geometry": {"type": "Polygon", "coordinates": [RING]},
        "properties": {
            "entity_id": ASTRODOME, "shelter_name": "Houston Astrodome",
            "geometry_status": "later_listed_property_boundary", "source_uri": NPS,
            "source_locator": "Page 23, National Register boundary coordinates",
        },
    })
    episode(output, "katrina-reliant-group", "Reliant Park shelter group", {
        "population_count": 24000, "measure_kind": "reported_operational_estimate",
        "population_definition": "Katrina evacuees temporarily sheltered across Reliant Park facilities",
        "reporting_scope": "shelter_group", "reference_start": "2005-08-31", "reference_end": "2005-08-31",
        "source_url": CDC_GROUP, "source_locator": "Lead paragraph",
        "geometry_entity_id": "", "link_status": "unresolved_group_geometry",
    })


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "training")
    prepare(parser.parse_args().output)


if __name__ == "__main__":
    main()

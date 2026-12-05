"""Extract dated public-use Census tables and co-vintage state polygons for Phase VII."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shutil
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
CENSUS_DOWNLOAD = "https://www2.census.gov"
PUBLISHER = "U.S. Census Bureau"
COUNTRY = "United States"
DEFINITION = "Adults aged 18 and older who reported displacement from home due to a natural disaster in the prior year"
MEASURE = "weighted_survey_estimate"
RECALL = "prior_year_relative_to_survey_response"
SCOPE = "state_survey_reporting_area"
SOURCE_FILES = {
    "wk55.xlsx": ("/programs-surveys/demo/tables/hhp/2023/wk55/NaturalDisaster1_week55.xlsx", "d934a8f9ea1000cf325e4897db5c2030fe06b7bd08c4cb08bc6a49b9d984afeb"),
    "wk55-se.xlsx": ("/programs-surveys/demo/tables/hhp/2023/wk55/NaturalDisaster1_se_week55.xlsx", "3f784f968f510e2b204277938480826481c920493b4a2febb1cc1408775e7987"),
    "wk57.xlsx": ("/programs-surveys/demo/tables/hhp/2023/wk57/NaturalDisaster1_week57.xlsx", "02b6509ed272a5cdc1ea46b2329efa4eaeffdd356e7fc6ee320ec05e5c2cef37"),
    "wk57-se.xlsx": ("/programs-surveys/demo/tables/hhp/2023/wk57/NaturalDisaster1_se_week57.xlsx", "8638cba1aedc0d78cfd06615a743df78df7f25c258fbf6419b44bda22e8a0a1a"),
    "cycle09.xlsx": ("/programs-surveys/demo/tables/hhp/2024/cycle09/NaturalDisaster1_cycle09.xlsx", "ea167b6501921cb9ad2dd0cf2531bdea5f09b65e494eceed81d32eb0ef9510ef"),
    "cycle09-se.xlsx": ("/programs-surveys/demo/tables/hhp/2024/cycle09/NaturalDisaster1_se_cycle09.xlsx", "8a6498db92d0aeaf7633a73005f023224b78fa05fa44800da5b3de475723fbb1"),
    "states.zip": ("/geo/tiger/GENZ2023/shp/cb_2023_us_state_20m.zip", "0fd2d6562708ff8182c00d5d25b5556d049ecf2794d97b89ed2dac4d5e9e2c8d"),
    "states2024.zip": ("/geo/tiger/GENZ2024/shp/cb_2024_us_state_20m.zip", "7bc773d83c01b6df69b8aada9c2b5983d97f22f4551947cc5c00b87c663223ef"),
}
WAVES = {
    "wk55": ("Week 55", "2023-03-01", "2023-03-13", "2023-03-22"),
    "wk57": ("Week 57", "2023-04-26", "2023-05-08", "2023-05-17"),
    "cycle09": ("Cycle 09", "2024-08-20", "2024-09-16", "2024-10-03"),
}
TRAINING_STATES = ("FL", "GA", "LA", "TX")
DEVELOPMENT_STATES = ("CO", "NM")
DEVELOPMENT_REFERENCE_STATES = ("AZ", *DEVELOPMENT_STATES, "UT")


def source_url(name: str) -> str:
    return CENSUS_DOWNLOAD + SOURCE_FILES[name][0]


def obtain_sources(cache: Path, offline: bool) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    for filename, (_, expected) in SOURCE_FILES.items():
        path = cache / filename
        if path.is_file():
            content = path.read_bytes()
        else:
            if offline:
                raise ValueError(f"Missing publisher file: {path}")
            with urlopen(source_url(filename), timeout=60) as response:
                content = response.read()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError(f"Unexpected publisher file fingerprint: {path}")
        if not path.exists():
            path.write_bytes(content)


def write_json(path: Path, document: object, *, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    options = {"separators": (",", ":")} if compact else {"indent": 2}
    path.write_text(json.dumps(document, ensure_ascii=False, allow_nan=False, **options) + "\n", encoding="utf-8")


def write_table(path: Path, records: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def state_boundaries(cache: Path, year: int, postal_codes: tuple[str, ...]) -> dict[str, dict]:
    import shapefile
    from pyproj import CRS, Transformer
    from shapely import orient_polygons, transform
    from shapely.geometry import mapping, shape

    filename = "states.zip" if year == 2023 else "states2024.zip"
    path = cache / filename
    with ZipFile(path) as archive:
        original = CRS.from_wkt(archive.read(f"cb_{year}_us_state_20m.prj").decode())
    if original.to_epsg() != 4269:
        raise ValueError("Unexpected publisher boundary CRS.")
    converter = Transformer.from_crs(original, "OGC:CRS84", always_xy=True)
    features = {}
    with shapefile.Reader(str(path)) as layer:
        for item in layer.iterShapeRecords():
            source = item.record.as_dict()
            code = source["STUSPS"]
            if code not in postal_codes:
                continue
            fips = source["STATEFP"]
            if code in features or source["GEOID"] != fips or len(fips) != 2:
                raise ValueError(f"Unexpected state identifier: {code}")
            entity_id = f"us-census-state:{fips}"
            geometry = orient_polygons(
                transform(shape(item.shape.__geo_interface__), converter.transform, interleaved=False),
            )
            if geometry.is_empty or not geometry.is_valid or geometry.geom_type not in {"Polygon", "MultiPolygon"}:
                raise ValueError(f"Unexpected state boundary geometry: {code}")
            features[code] = {
                "type": "Feature",
                "id": entity_id,
                "properties": {
                    "entity_id": entity_id,
                    "country": COUNTRY,
                    "admin_level": "state",
                    "state_name": source["NAME"],
                    "state_postal_code": code,
                    "state_fips": fips,
                    "boundary_vintage": str(year),
                    "source_uri": source_url(filename),
                    "source_locator": f"cb_{year}_us_state_20m.shp, STATEFP={fips}",
                },
                "geometry": mapping(geometry),
            }
    if set(features) != set(postal_codes):
        raise ValueError("Required state boundary missing.")
    return {code: features[code] for code in postal_codes}


def workbook_value(workbook, code: str, state_name: str, label: str) -> int | float:
    sheet = workbook[code]
    expected_cells = {
        "A2": f"Source: U.S. Census Bureau Household Pulse Survey, {label}.",
        "A4": "Total Population 18 Years and Older",
        "C5": "Displaced in last year because of natural disaster",
        "C7": "Total",
        "A9": "Total",
    }
    if (
        sheet["A1"].value.split(": ", 1)[1] != state_name
        or any(sheet[cell].value != value for cell, value in expected_cells.items())
        or sheet["C6"].value.rstrip("*") != "Yes and type of natural disaster"
    ):
        raise ValueError(f"Unexpected workbook semantics or location: {code}")
    value = sheet["C9"].value
    if type(value) not in {int, float} or not math.isfinite(value) or value <= 0:
        raise ValueError(f"Expected a positive numeric published value: {label} {code}!C9")
    return value


def observations(cache: Path, wave: str, state_names: dict[str, str]) -> list[dict]:
    from openpyxl import load_workbook

    label, start, end, publication_date = WAVES[wave]
    estimate = load_workbook(cache / f"{wave}.xlsx", read_only=True, data_only=True)
    standard_error = load_workbook(cache / f"{wave}-se.xlsx", read_only=True, data_only=True)
    rows = []
    try:
        for code, name in state_names.items():
            count = workbook_value(estimate, code, name, label)
            if type(count) is not int:
                raise ValueError(f"Expected a published integer persons estimate: {label} {code}!C9")
            rows.append({
                "record_id": f"census-hps-{wave}-{code.lower()}",
                "state_name": name,
                "state_postal_code": code,
                "population_count": count,
                "standard_error": workbook_value(standard_error, code, name, label),
                "unit": "person",
                "measure_kind": MEASURE,
                "population_definition": DEFINITION,
                "count_recall": RECALL,
                "reporting_scope": SCOPE,
                "reference_start": start,
                "reference_end": end,
                "publication_date": publication_date,
                "source_url": source_url(f"{wave}.xlsx"),
                "standard_error_source_url": source_url(f"{wave}-se.xlsx"),
                "source_locator": f"{code}!C9",
            })
    finally:
        estimate.close()
        standard_error.close()
    return rows


def feature_collection(features: dict[str, dict]) -> dict:
    return {"type": "FeatureCollection", "features": list(features.values())}


def training_episode(destination: Path, cache: Path, wave: str, features: dict[str, dict]) -> None:
    folder = destination / "episodes" / f"census-hps-{wave}-2023"
    label, start, end, _ = WAVES[wave]
    rows = observations(cache, wave, {code: feature["properties"]["state_name"] for code, feature in features.items()})
    for row in rows:
        feature = features[row["state_postal_code"]]
        row.update(geometry_entity_id=feature["id"], link_status="linked")
    write_json(folder / "input.json", {
        "task": "Collect published state-level natural-disaster displacement estimates, their sampling standard errors, and scientifically supported state boundaries. Keep each survey period distinct and preserve the source reporting geography.",
        "event": f"Household Pulse Survey {label}", "country": COUNTRY,
        "reference_start": start, "reference_end": end,
        "geographic_grain": "state", "boundary_vintage": "2023",
    })
    write_table(folder / "population.csv", rows)
    write_table(folder / "scope.csv", [{
        "record_id": row["record_id"], "country": COUNTRY, "reporting_scope": SCOPE,
        "geographic_grain": "state", "geometry_status": "published_generalized_boundary",
        "boundary_vintage": "2023", "count_recall": RECALL,
        "coverage_note": "State survey reporting support. Prior-year experiences are reported by surveyed adults. Exact disaster, origin and destination locations are unspecified.",
    } for row in rows])
    write_json(folder / "geography.geojson", feature_collection(features), compact=True)
    write_json(folder / "products.json", {
        "schema_version": 1,
        "products": [
            {"name": "population", "kind": "table", "path": "population.csv", "primary_key": ["record_id"]},
            {"name": "geography", "kind": "geographic_vector", "path": "geography.geojson", "primary_key": ["entity_id"]},
            {"name": "scope", "kind": "table", "path": "scope.csv", "primary_key": ["record_id"]},
        ],
        "relationships": [
            {"kind": "foreign_key", "source": "population", "target": "geography", "source_keys": ["geometry_entity_id"], "target_keys": ["entity_id"], "cardinality": "one_to_one"},
            {"kind": "scientific_correspondence", "source": "population", "target": "geography", "source_keys": ["state_postal_code"], "target_keys": ["state_postal_code"], "cardinality": "one_to_one"},
            {"kind": "shared_entity", "source": "population", "target": "scope", "source_keys": ["record_id"], "target_keys": ["record_id"], "cardinality": "one_to_one"},
        ],
    })


def development_case(destination: Path, cache: Path) -> None:
    from hikari.application.services import EvidenceInput, FrozenEvidenceCorpus

    wave = "cycle09"
    label, start, end, published = WAVES[wave]
    features = state_boundaries(cache, 2024, DEVELOPMENT_REFERENCE_STATES)
    observations_in_scope = observations(cache, wave, {code: features[code]["properties"]["state_name"] for code in DEVELOPMENT_STATES})
    sources = []
    for row in observations_in_scope:
        name, code = row["state_name"], row["state_postal_code"]
        for field, table, url_field, measure in (
            ("population_count", "Natural Disaster Table 1", "source_url", "publisher weighted estimate"),
            ("standard_error", "Standard Error Natural Disaster Table 1", "standard_error_source_url", "publisher standard error of that estimate"),
        ):
            sources.append({
                "source_url": row[url_field], "publisher": PUBLISHER,
                "locator": f"{label}, {table}, {code}!C9 (all adults, yes to displacement, all natural disaster types)",
                "excerpt": f"U.S. Census Bureau Household Pulse Survey, {label}, United States. {table}, {name} state worksheet ({code}). Survey collection dates: {start} through {end}. Published {published}. Population is adults age 18 and older. Asked about displacement from home because of a natural disaster in the year before response. For the {name} state reporting area, the {measure} for all adults answering yes to displacement of any disaster type is {row[field]} persons. This is an experimental sample survey statistic.",
            })
    case = {
        "task": {
            "task_id": "displacement-census-hps-cycle09",
            "objective": "Collect the published state-level estimates and corresponding sampling standard errors for natural-disaster displacement. Preserve the population definition, survey collection interval, recall period and publisher evidence. Link estimates to the named reporting states using compatible public geographic reference evidence. Preserve unresolved links and derive no allocation.",
            "parameters": {"country": COUNTRY, "reference_start": start, "reference_end": end},
        },
        "sources": sources,
    }
    folder = destination / "development"
    write_json(folder / "census-hps-cycle09.json", case)
    evidence = tuple(EvidenceInput(
        source_uri=source["source_url"], media_type="text/plain", content=source["excerpt"].encode(),
        publisher=source["publisher"], language="en",
        metadata={"source_locator": source["locator"], "evidence_fidelity": "bounded_public_excerpt"},
    ) for source in sources)
    corpus = FrozenEvidenceCorpus.prepare(
        evidence, preparer="Phase VII development investigator", scope=case["task"]["objective"],
        declaration="Bounded public publisher table transcriptions for development. A separate authoritative state reference is frozen by file hash. Independent adjudication remains pending.",
    )
    write_json(folder / "census-hps-cycle09-frozen-evidence.json", corpus.model_dump(mode="json"))
    write_json(folder / "census-2024-states.geojson", feature_collection(features), compact=True)


def fallback_population(destination: Path, cache: Path) -> None:
    """Transcribe the held-back source table for a controlled artifact-only fallback."""
    import pyarrow as pa
    from pyarrow import parquet

    # Obtain names from the publisher workbooks independently of the boundary reference.
    source_states = {"CO": "Colorado", "NM": "New Mexico"}
    if tuple(source_states) != DEVELOPMENT_STATES:
        raise ValueError("Fallback projection and development excerpt scope differ.")
    rows = observations(cache, "cycle09", source_states)
    for row in rows:
        row.update({
            "country": COUNTRY,
            "admin_level": "state",
            "source_sha256": SOURCE_FILES["cycle09.xlsx"][1],
            "standard_error_source_sha256": SOURCE_FILES["cycle09-se.xlsx"][1],
            "standard_error_source_locator": row["source_locator"],
            "extraction_route": "deterministic_publisher_projection",
        })
    folder = destination / "fallback"
    folder.mkdir(parents=True, exist_ok=True)
    write_table(folder / "census-hps-cycle09-population.csv", rows)
    table = pa.Table.from_pylist(rows).replace_schema_metadata({
        b"source": b"U.S. Census Bureau Household Pulse Survey Cycle 09, Natural Disaster Table 1",
        b"route": b"deterministic publisher projection; artifact-only development input",
    })
    parquet.write_table(table, folder / "census-hps-cycle09-population.parquet")


def stage_episodes(source: Path, destination: Path) -> None:
    legacy = HERE.parents[1] / "phase_vi" / "displacement" / "episodes"
    folders = [legacy / name for name in ("haiti-2022", "lombok-2018", "nepal-2015")]
    folders += [source / "episodes" / f"census-hps-{wave}-2023" for wave in ("wk55", "wk57")]
    for folder in folders:
        target = destination / folder.name
        if target.exists() or not folder.is_dir():
            raise ValueError(f"Staging requires a source episode and unused destination: {folder} -> {target}")
    for folder in folders:
        shutil.copytree(folder, destination / folder.name)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--download-cache", type=Path)
    cli.add_argument("--offline", action="store_true")
    cli.add_argument("--output", type=Path, default=HERE)
    cli.add_argument("--stage-episodes", type=Path)
    args = cli.parse_args()
    if not (args.download_cache or args.stage_episodes):
        cli.error("Supply --download-cache to rebuild or --stage-episodes to stage existing episodes.")
    if args.download_cache:
        obtain_sources(args.download_cache, args.offline)
        training_features = state_boundaries(args.download_cache, 2023, TRAINING_STATES)
        for wave in ("wk55", "wk57"):
            training_episode(args.output, args.download_cache, wave, training_features)
        development_case(args.output, args.download_cache)
        fallback_population(args.output, args.download_cache)
        write_json(args.output / "source-fingerprints.json", {
            name: {"url": source_url(name), "sha256": digest} for name, (_, digest) in SOURCE_FILES.items()
        })
    if args.stage_episodes:
        stage_episodes(args.output, args.stage_episodes)


if __name__ == "__main__":
    main()

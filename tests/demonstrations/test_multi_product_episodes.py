import hashlib
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from hikari.adaptation.single_pass import AdaptationError, _context
from hikari.demonstrations.episode_selection import TrainingSelection, select_training_episodes
from hikari.demonstrations.episodes import EpisodeManifest, prepare_episodes
from hikari.demonstrations.ingestion import ingest_collection
from hikari.demonstrations.models import DatasetPartition, DemonstrationCollection
from hikari.evidence.store import ArtifactStore


def _bundle(folder):
    folder.mkdir(parents=True)
    (folder / "input.json").write_text('{"region":"north"}', encoding="utf-8")
    (folder / "entities.geojson").write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature", "properties": {"entity_id": "region-a", "secret_note": "site-private",
                                               "excerpt_text": "private quotation"},
            "geometry": {"type": "Point", "coordinates": [48.919263, 33.899481]},
        }],
    }), encoding="utf-8")
    pq.write_table(pa.table({"entity_id": ["region-a", "region-a"], "count": [4, 5],
                             "longitude": [48.919263, 49.91128],
                             "citation_uri": ["https://example.org/science", "https://example.org/update"]}),
                   folder / "counts.parquet")
    (folder / "methods.md").write_text("Full contents of private report", encoding="utf-8")
    (folder / "products.json").write_text(json.dumps({
        "schema_version": 1,
        "products": [
            {"name": "entities", "kind": "geographic_vector", "path": "entities.geojson", "primary_key": ["entity_id"]},
            {"name": "counts", "kind": "table", "path": "counts.parquet"},
            {"name": "report", "kind": "report", "path": "methods.md"},
        ],
        "relationships": [
            {"kind": "foreign_key", "source": "counts", "target": "entities",
             "source_keys": ["entity_id"], "target_keys": ["entity_id"], "cardinality": "many_to_one"},
            {"kind": "unresolved", "source": "report", "target": "entities"},
        ],
    }), encoding="utf-8")


def test_named_products_preserve_originals_and_all_overlap_fingerprints(tmp_path):
    root = tmp_path / "examples"
    _bundle(root / "episode")
    workspace = tmp_path / "archive"

    collection = ingest_collection(root, workspace, project_id="example", strict_paths=True)
    manifest = prepare_episodes(collection)
    demo, = collection.demonstrations
    episode, = manifest.episodes
    assert manifest.schema_version == 3
    assert episode.record_count == 3
    assert set(episode.model_dump(mode="json")) >= {"products", "relationships"}
    assert "product" not in episode.model_dump(mode="json")
    assert collection == DemonstrationCollection.model_validate_json(collection.model_dump_json())
    assert manifest == EpisodeManifest.model_validate_json(manifest.model_dump_json())
    fingerprints = {episode.task.sha256}
    store = ArtifactStore(workspace / "artifacts")
    for item in demo.products:
        expected = (root / "episode" / item.relative_path).read_bytes()
        assert store.read_bytes(item.artifact_id) == expected
        fingerprints.add(hashlib.sha256(expected).hexdigest())
    experimental_item, = manifest.experimental_items()
    assert set(experimental_item.artifact_hashes) == fingerprints
    repeat = prepare_episodes(ingest_collection(root, tmp_path / "second", project_id="example"))
    assert repeat.digest == manifest.digest


def test_bundle_projection_receipts_match_model_context(tmp_path):
    root = tmp_path / "examples"
    _bundle(root / "episode")
    workspace = tmp_path / "archive"
    collection = ingest_collection(root, workspace, project_id="example")
    manifest = prepare_episodes(collection)
    view, receipt = select_training_episodes(collection, manifest, TrainingSelection(supervision="products"),
                                             ArtifactStore(workspace / "artifacts"))
    assert view is not None
    row, = _context(view)["demonstrations"]
    profiles = {item["name"]: item for item in row["products"]}
    assert profiles["entities"]["profile"]["geometry_types"] == ["Point"]
    assert profiles["entities"]["profile"]["crs"] == "OGC:CRS84"
    assert [column["name"] for column in profiles["entities"]["profile"]["columns"]] == ["entity_id"]
    assert {record["values"]["count"] for record in profiles["counts"]["profile"]["representative_records"]} == {"4", "5"}
    link, unresolved = row["product_relationships"]
    assert link["cardinality"] == "many_to_one"
    assert link["target_keys"] == ["entity_id"]
    assert unresolved["kind"] == "unresolved"
    assert row["historical_product_supervision"]["reference_semantics"] == "partial"
    sent = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    for private in ("48.919263", "33.899481", "site-private", "Full contents", "https://", "methods.md", "entities.geojson"):
        assert private not in sent
    exposure, = receipt.product_exposures
    assert exposure.product_names == ("counts", "entities", "report")
    product_projection = {key: row[key] for key in ("products", "product_relationships")}
    assert exposure.projection_sha256 == hashlib.sha256(
        json.dumps(product_projection, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(),
    ).hexdigest()


@pytest.mark.parametrize("mutation", ["escape", "symlink", "missing_key", "undeclared_target", "extra_legacy_product"])
def test_bundle_rejects_unsafe_paths_and_invalid_declarations(tmp_path, mutation):
    root = tmp_path / "examples"
    folder = root / "episode"
    _bundle(folder)
    path = folder / "products.json"
    declaration = json.loads(path.read_text(encoding="utf-8"))
    if mutation == "escape":
        declaration["products"][0]["path"] = "../other.geojson"
    elif mutation == "symlink":
        source = folder / "entities.geojson"
        target = tmp_path / "geography.geojson"
        source.rename(target)
        source.symlink_to(target)
    elif mutation == "missing_key":
        declaration["relationships"][0]["source_keys"] = ["unavailable"]
    elif mutation == "undeclared_target":
        declaration["relationships"][0]["target"] = "other"
    else:
        (folder / "output.csv").write_text("other\n1\n", encoding="utf-8")
    path.write_text(json.dumps(declaration), encoding="utf-8")
    with pytest.raises(ValueError, match="product|Product"):
        ingest_collection(root, tmp_path / "archive", project_id="example", strict_paths=True)


def test_bundle_holdout_cannot_enter_selection_or_model_context(tmp_path):
    root = tmp_path / "examples"
    _bundle(root / "episode")
    workspace = tmp_path / "archive"
    collection = ingest_collection(root, workspace, partition=DatasetPartition.HOLDOUT)
    with pytest.raises(ValueError, match="adaptation partition"):
        prepare_episodes(collection)
    training_root = tmp_path / "training"
    _bundle(training_root / "episode")
    training = ingest_collection(training_root, tmp_path / "training-store")
    manifest = prepare_episodes(training)
    with pytest.raises(ValueError, match="adaptation partition"):
        select_training_episodes(collection, manifest, TrainingSelection(), ArtifactStore(workspace / "artifacts"))
    with pytest.raises(AdaptationError, match="adaptation partition"):
        _context(collection)


def test_legacy_pair_keeps_its_serialized_contract_and_named_view(tmp_path):
    episode = tmp_path / "examples" / "legacy"
    episode.mkdir(parents=True)
    (episode / "input.json").write_text("{}", encoding="utf-8")
    (episode / "output.csv").write_text("id,reading\na,12\n", encoding="utf-8")
    collection = ingest_collection(episode.parent, tmp_path / "archive", project_id="example")
    manifest = prepare_episodes(collection)
    assert manifest.digest == "ba7cd229b2e5d1ab8049f5e45cad1e8b549964671554b71be8e93458241495d1"
    assert manifest.schema_version == 2
    demo, = collection.demonstrations
    original, = manifest.episodes
    assert "products" not in demo.model_dump(mode="json")
    assert "products" not in original.model_dump(mode="json")
    named, = original.named_products
    assert named.name == "output"
    assert named.sha256 == original.product.sha256


def test_local_preparation_review_describes_bundles_without_opening_reports(tmp_path):
    from hikari.demonstrations.preparation_report import write_preparation_report
    from hikari.workbench.browser.learning_review import build_learning_review

    root = tmp_path / "examples"
    _bundle(root / "episode")
    workspace = tmp_path / "archive"
    collection = ingest_collection(root, workspace)
    manifest = prepare_episodes(collection)

    report = write_preparation_report(collection, manifest, workspace)
    view = build_learning_review(workspace, "completed")
    text = report.read_text(encoding="utf-8")
    assert view["preparation_report"] == text
    assert all(label in text for label in ("counts", "entities", "report", "many_to_one", "unresolved"))
    assert "Full contents of private report" not in text
    assert "48.919263" not in text


def test_geoparquet_profile_reports_schema_from_metadata_without_binary_values(tmp_path):
    from shapely import Point, to_wkb

    root = tmp_path / "examples"
    source = root / "episode"
    _bundle(source)
    geo = {"version": "1.1.0", "primary_column": "geometry",
           "columns": {"geometry": {"encoding": "WKB", "geometry_types": ["Point"],
                                    "bbox": [48.919263, 33.899481, 48.919263, 33.899481]}}}
    table = pa.table({"entity_id": ["region-a"], "citation_uri": ["https://example.org/private"],
                      "geometry": [to_wkb(Point(48.919263, 33.899481))]})
    pq.write_table(table.replace_schema_metadata({b"geo": json.dumps(geo).encode()}), source / "geography.geoparquet")
    (source / "products.json").write_text(json.dumps({
        "products": [{"name": "geography", "kind": "geographic_vector", "path": "geography.geoparquet",
                      "primary_key": ["entity_id"]}],
    }), encoding="utf-8")

    workspace = tmp_path / "archive"
    collection = ingest_collection(root, workspace)
    selected, _ = select_training_episodes(collection, prepare_episodes(collection), TrainingSelection(supervision="products"),
                                           ArtifactStore(workspace / "artifacts"))
    row, = _context(selected)["demonstrations"]
    product, = row["products"]
    assert product["file_format"] == "geoparquet"
    assert product["primary_key"] == ["entity_id"]
    assert product["profile"]["geometry_types"] == ["Point"]
    assert product["profile"]["crs"] == "OGC:CRS84"
    assert product["profile"]["record_count"] == 1
    assert product["profile"]["representative_records"] == []
    assert [column["name"] for column in product["profile"]["columns"]] == ["entity_id"]
    assert "48.919263" not in json.dumps(row)


def test_projection_bounds_wide_episodes_without_losing_product_identities(tmp_path):
    root = tmp_path / "examples"
    episode = root / "wide"
    episode.mkdir(parents=True)
    (episode / "input.json").write_text("{}", encoding="utf-8")
    products = []
    fields = ["identifier", *(f"field_{index:02d}_" + "descriptive" * 9 for index in range(85))]
    for index in range(8):
        name = f"table-{index}"
        path = f"{name}.csv"
        products.append({"name": name, "path": path, "kind": "table", "primary_key": ["identifier"]})
        (episode / path).write_text(",".join(fields) + "\n" + ",".join(["r1", *(["bounded record value"] * 85)]) + "\n",
                                    encoding="utf-8")
    (episode / "products.json").write_text(json.dumps({"products": products}), encoding="utf-8")

    collection = ingest_collection(root, tmp_path / "archive")
    row, = _context(collection)["demonstrations"]
    projection = {key: row[key] for key in ("products", "product_relationships")}
    assert len(json.dumps(projection, ensure_ascii=False, sort_keys=True, separators=(",", ":"))) <= 32_000
    assert [p["name"] for p in row["products"]] == [f"table-{index}" for index in range(8)]
    assert all(p["primary_key"] == ["identifier"] and p["profile"]["omitted_column_count"] > 0 for p in row["products"])


def test_bundled_review_sidecars_cannot_follow_external_links(tmp_path):
    root = tmp_path / "examples"
    episode = root / "one"
    _bundle(episode)
    holdout = tmp_path / "holdout.md"
    holdout.write_text("Evaluator-only sidecar", encoding="utf-8")
    reviews = episode / "reviews"
    reviews.mkdir()
    (reviews / "readme.md").symlink_to(holdout)

    with pytest.raises(ValueError, match="symbolic link or junction"):
        ingest_collection(root, tmp_path / "archive")


def test_selection_rejects_changed_relationship_declarations(tmp_path):
    root = tmp_path / "examples"
    _bundle(root / "one")
    workspace = tmp_path / "archive"
    collection = ingest_collection(root, workspace)
    manifest = prepare_episodes(collection)
    item, = collection.demonstrations
    changed = collection.model_copy(update={
        "demonstrations": (item.model_copy(update={"relationships": item.relationships[1:]}),),
    })

    with pytest.raises(ValueError, match="prepared manifest fingerprints"):
        select_training_episodes(changed, manifest, TrainingSelection(), ArtifactStore(workspace / "artifacts"))


def test_single_pass_dispatch_requires_a_current_selected_bundle_projection(tmp_path):
    from hikari.adaptation.single_pass import SinglePassAdapter
    from hikari.backends.mock import MockReasoningBackend
    from hikari.core.capability_registry import default_capability_registry

    root = tmp_path / "examples"
    _bundle(root / "one")
    workspace = tmp_path / "archive"
    collection = ingest_collection(root, workspace)
    captured = []

    def respond(request):
        captured.append(request)
        return {}

    adapter = SinglePassAdapter(MockReasoningBackend(respond), default_capability_registry())
    with pytest.raises(AdaptationError, match="reviewed episode selection"):
        adapter.adapt(collection, project_name="Example")
    assert captured == []
    selected, _ = select_training_episodes(collection, prepare_episodes(collection), TrainingSelection(supervision="products"),
                                           ArtifactStore(workspace / "artifacts"))
    item, = selected.demonstrations
    tampered = selected.model_copy(update={
        "demonstrations": (item.model_copy(update={"relationships": item.relationships[1:]}),),
    })
    with pytest.raises(AdaptationError, match="reviewed episode selection"):
        adapter.adapt(tampered, project_name="Example")
    assert captured == []
    with pytest.raises(AdaptationError, match="adaptation reasoning failed"):
        adapter.adapt(selected, project_name="Example", output_directory=tmp_path / "dispatch")
    request, = captured
    assert request.context["demonstrations"][0]["products"][0]["name"] == "counts"
    assert (tmp_path / "dispatch" / "historical-product-exposure.json").is_file()

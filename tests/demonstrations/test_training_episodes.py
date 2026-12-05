import json
from pathlib import Path

import pytest

from hikari.demonstrations.ingestion import ingest_collection
from hikari.demonstrations.models import DatasetPartition
from hikari.demonstrations.episodes import EpisodeManifest, prepare_episodes


def _pair(root: Path, name: str, input_: dict, rows: str) -> None:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "input.json").write_text(json.dumps(input_), encoding="utf-8")
    (folder / "output.csv").write_text(rows, encoding="utf-8")


def test_preparation_counts_task_episodes_separately_from_rows(tmp_path):
    source = tmp_path / "pairs"
    rows = "reading,report\n" + "12,https://example.org/report\n" * 80
    _pair(source, "north", {"region": "north"}, rows)
    _pair(source, "south", {"region": "south"}, "reading\n21\n")
    _pair(source, "north-copy", {"region": "north"}, rows)
    collection = ingest_collection(source, tmp_path / "store", project_id="stations")
    manifest = prepare_episodes(collection)
    assert manifest.episode_count == 2 and manifest.record_count == 81
    assert manifest.parameter_value_counts == {"region": 2}
    assert manifest.duplicate_pairs == 1
    assert manifest.episodes[0].reference_semantics == "partial"
    assert manifest.episodes[0].supervision.products is True
    assert manifest.episodes[0].supervision.grounded is False
    assert manifest.episodes[0].trajectory is None
    assert manifest.episodes[0].feedback is None
    assert EpisodeManifest.model_validate_json(manifest.model_dump_json()).digest == manifest.digest
    reversed_collection = collection.model_copy(update={"demonstrations": tuple(reversed(collection.demonstrations))})
    assert prepare_episodes(reversed_collection).digest == manifest.digest


def test_induction_preparation_rejects_independent_partition(tmp_path):
    source = tmp_path / "pairs"
    _pair(source, "north", {"region": "north"}, "reading\n12\n")
    collection = ingest_collection(
        source, tmp_path / "store", project_id="stations", partition=DatasetPartition.HOLDOUT,
    )
    with pytest.raises(ValueError, match="adaptation partition"):
        prepare_episodes(collection)


def test_content_fingerprint_ignores_store_receipt_ids(tmp_path):
    source = tmp_path / "pairs"
    _pair(source, "north", {"region": "north"}, "reading\n12\n")
    first = prepare_episodes(ingest_collection(source, tmp_path / "one", project_id="stations"))
    second = prepare_episodes(ingest_collection(source, tmp_path / "two", project_id="stations"))
    assert first.episodes[0].product.artifact_id != second.episodes[0].product.artifact_id
    assert first.digest == second.digest


def test_declared_supervision_keeps_reconstructed_trajectory_distinct(tmp_path):
    from hikari.demonstrations.episodes import EpisodeAnnotations
    from hikari.evidence.store import ArtifactStore

    source = tmp_path / "pairs"
    _pair(source, "north", {"region": "north"}, "reading\n12\n")
    (source / "north" / "trace.txt").write_text("Proposed sequence", encoding="utf-8")
    (source / "north" / "notes.txt").write_text("Expert correction", encoding="utf-8")
    store = tmp_path / "store"
    collection = ingest_collection(source, store, project_id="stations")
    annotations = EpisodeAnnotations.model_validate({"episodes": [{
        "source_folder": "north",
        "reference_semantics": "expert_adjudicated",
        "supervision": [
            {"path": "trace.txt", "kind": "trajectory", "origin": "reconstructed"},
            {"path": "notes.txt", "kind": "correction", "origin": "expert_supplied"},
        ],
    }]})
    manifest = prepare_episodes(collection, annotations=annotations, artifact_store=ArtifactStore(store / "artifacts"))
    episode, = manifest.episodes
    assert episode.trajectory[0].origin == "reconstructed" and not episode.supervision.procedure
    assert episode.feedback[0].origin == "expert_supplied" and episode.supervision.corrective
    assert episode.reference_semantics == "expert_adjudicated"
    assert manifest.experimental_items()[0].input_reference is None


def test_old_evidence_format_can_be_excluded_without_changing_products(tmp_path):
    from hikari.demonstrations.ingestion import DemonstrationIngestionError

    source = tmp_path / "pairs"
    _pair(source, "north", {"region": "north"}, "reading\n12\n")
    evidence = source / "north" / "evidence"
    evidence.mkdir()
    receipt = evidence / "source-manifest.json"
    receipt.write_text('{"schema_version":1}', encoding="utf-8")
    with pytest.raises(DemonstrationIngestionError):
        ingest_collection(source, tmp_path / "full", project_id="stations")
    collection = ingest_collection(source, tmp_path / "store", project_id="stations", include_optional_evidence=False)
    assert prepare_episodes(collection).record_count == 1
    assert receipt.read_text() == '{"schema_version":1}'


def test_product_exposure_masks_citations_and_selects_exact_episode_ids(tmp_path):
    from hikari.demonstrations.episode_selection import TrainingSelection, select_training_episodes
    from hikari.evidence.store import ArtifactStore

    source = tmp_path / "pairs"
    _pair(source, "north", {"region": "north"}, "reading,purity,description,source_quote\n12,0.93,Clear record https://example.org/north,North station reported 12.\n")
    _pair(source, "south", {"region": "south"}, "reading,purity,description,source_quote\n21,0.94,Clear record https://example.org/south,South station reported 21.\n")
    root = tmp_path / "store"
    collection = ingest_collection(source, root, project_id="stations")
    plan = TrainingSelection(supervision="products", max_episodes=1, seed=17)
    selected, receipt = select_training_episodes(collection, prepare_episodes(collection), plan, ArtifactStore(root / "artifacts"))
    reversed_ = collection.model_copy(update={"demonstrations": tuple(reversed(collection.demonstrations))})
    _, second = select_training_episodes(reversed_, prepare_episodes(reversed_), plan, ArtifactStore(root / "artifacts"))
    assert receipt == second and len(receipt.episode_ids) == 1
    episode, = selected.demonstrations
    assert episode.demonstration_id in receipt.episode_ids
    assert "https://" not in json.dumps(episode.task_output.profile)
    assert "source_quote" not in json.dumps(episode.task_output.profile)
    row, = episode.task_output.profile["representative_records"]
    assert row["values"]["description"] == "Clear record"
    assert row["values"]["purity"] in {"0.93", "0.94"}
    assert not episode.evidence_artifact_ids and episode.source_packet is None


@pytest.mark.parametrize("link_at", ["pair", "product", "archived_evidence"])
def test_episode_cli_refuses_linked_inputs_before_ingestion(tmp_path, link_at, capsys):
    from hikari.cli import main

    protected = tmp_path / "evaluator"
    _pair(protected, "holdout", {"region": "unseen"}, "reading\n72\n")
    source = tmp_path / "submitted"
    source.mkdir()
    if link_at == "pair":
        (source / "pair").symlink_to(protected / "holdout", target_is_directory=True)
    else:
        _pair(source, "pair", {"region": "train"}, "reading\n12\n")
        if link_at == "product":
            product = source / "pair" / "output.csv"
            product.unlink()
            product.symlink_to(protected / "holdout" / "output.csv")
        else:
            evidence = source / "pair" / "evidence"
            evidence.mkdir()
            (evidence / "evaluator.csv").symlink_to(protected / "holdout" / "output.csv")
    archive = tmp_path / "archive"
    assert main(["prepare-episodes", "--workspace", str(archive), "--demonstrations", str(source),
                 "--project-id", "stations"]) == 1
    assert "symbolic link" in capsys.readouterr().err
    assert not (archive / "artifacts").exists()


@pytest.mark.parametrize("format_", ["json", "parquet"])
def test_structured_products_preserve_bytes_and_support_ablations(tmp_path, format_):
    from hikari.demonstrations.episode_selection import TrainingSelection, select_training_episodes
    from hikari.evidence.store import ArtifactStore

    source = tmp_path / "pairs"
    _pair(source, "north", {"region": "north"}, "reading\n12\n")
    folder = source / "north"
    (folder / "output.csv").unlink()
    product = folder / f"output.{format_}"
    rows = [
        {"reading": 12, "ratio": 1e-8, "station_id": "007", "qualified": True, "source_uri": "https://example.org/report"},
        {"reading": 16, "ratio": 1.5, "station_id": "008", "qualified": False},
    ]
    if format_ == "json":
        product.write_text(json.dumps({"records": rows}), encoding="utf-8")
    else:
        import pyarrow as pa
        import pyarrow.parquet as pq

        pq.write_table(pa.Table.from_pylist(rows), product)
    root = tmp_path / "store"
    collection = ingest_collection(source, root, project_id="stations", strict_paths=True)
    manifest = prepare_episodes(collection)
    episode, = collection.demonstrations
    store = ArtifactStore(root / "artifacts")
    assert episode.task_output.file_format == format_
    assert store.read_bytes(episode.task_output.artifact_id) == product.read_bytes()
    assert manifest.record_count == 2
    selected, _ = select_training_episodes(collection, manifest, TrainingSelection(supervision="products"), store)
    assert "source_uri" not in json.dumps(selected.demonstrations[0].task_output.profile)
    for product_episode in (episode, selected.demonstrations[0]):
        inferred = {column["name"]: column["inferred_type"] for column in product_episode.task_output.profile["columns"]}
        assert {name: inferred[name] for name in ("ratio", "station_id", "qualified")} == {
            "ratio": "number", "station_id": "string", "qualified": "boolean",
        }
    assert {row["values"]["reading"] for row in selected.demonstrations[0].task_output.profile["representative_records"]} == {"12", "16"}


def test_supervision_exposure_is_scoped_to_selected_modality_and_bound_to_pair(tmp_path):
    from hikari.adaptation.single_pass import _context
    from hikari.demonstrations.episode_selection import TrainingSelection, select_training_episodes
    from hikari.demonstrations.episodes import EpisodeAnnotations
    from hikari.evidence.store import ArtifactStore

    pairs = tmp_path / "pairs"
    _pair(pairs, "internal-example-001", {"region": "north"}, "reading\n12\n")
    archive = tmp_path / "archive"
    materials = tmp_path / "authorized-materials"
    named_episode = materials / "north"
    named_episode.mkdir(parents=True)
    (named_episode / "method.md").write_text("Use independent readings.", encoding="utf-8")
    (named_episode / "review.md").write_text("Correct a mismatched station.", encoding="utf-8")
    collection = ingest_collection(pairs, archive)
    demo, = collection.demonstrations
    store = ArtifactStore(archive / "artifacts")
    receipt_input = {"source_folder": "north", "task_sha256": demo.task_input.content_hash,
                     "product_sha256": demo.task_output.content_hash, "supervision": [
        {"path": "method.md", "origin": "reconstructed", "kind": "procedure"},
        {"path": "review.md", "origin": "expert_supplied", "kind": "correction"},
    ]}
    annotations = EpisodeAnnotations.model_validate({"episodes": [receipt_input]})
    manifest = prepare_episodes(collection, annotations=annotations, annotations_root=materials, artifact_store=store)
    selected, receipt = select_training_episodes(collection, manifest, TrainingSelection(
        supervision="products", additional_supervision=("correction",),
    ), store)
    assert len(receipt.supervision_excerpts) == 1
    assert "Correct a mismatched station." not in receipt.model_dump_json()
    context = _context(selected)
    row, = context["demonstrations"]
    excerpt, = row["declared_supervision"]
    assert excerpt["kind"] == "correction" and excerpt["origin"] == "expert_supplied"
    assert excerpt["excerpt"] == "Correct a mismatched station."
    assert "independent readings" not in json.dumps(context)
    base, _ = select_training_episodes(collection, manifest, TrainingSelection(supervision="products"), store)
    assert "declared_supervision" not in _context(base)["demonstrations"][0]
    empty, objective = select_training_episodes(collection, manifest, TrainingSelection(supervision="objective"), store)
    assert empty is None and objective.episode_ids == ()
    wrong_pair = EpisodeAnnotations.model_validate({"episodes": [{**receipt_input, "product_sha256": "f" * 64}]})
    with pytest.raises(ValueError, match="approved task/product pair"):
        prepare_episodes(collection, annotations=wrong_pair, annotations_root=materials, artifact_store=store)

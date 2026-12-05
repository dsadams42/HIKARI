import hashlib
import json

import pytest

from hikari.adaptation.single_pass import _context
from hikari.demonstrations.episode_selection import TrainingSelection, select_training_episodes
from hikari.demonstrations.episodes import EpisodeAnnotations, prepare_episodes
from hikari.demonstrations.ingestion import ingest_collection
from hikari.demonstrations.preparation_report import write_preparation_report
from hikari.evidence.store import ArtifactStore


def _collection(tmp_path, episode_files):
    source = tmp_path / "pairs"
    for number, (name, files) in enumerate(episode_files.items(), 1):
        folder = source / name
        folder.mkdir(parents=True)
        (folder / "input.json").write_text(json.dumps({"station": name}), encoding="utf-8")
        (folder / "output.csv").write_text(f"reading\n{number}\n", encoding="utf-8")
        for filename, content in files.items():
            (folder / filename).write_text(content, encoding="utf-8")
    workspace = tmp_path / "training"
    return ingest_collection(source, workspace), workspace, ArtifactStore(workspace / "artifacts")


def _prepare(collection, store, *declarations):
    return prepare_episodes(
        collection, artifact_store=store,
        annotations=EpisodeAnnotations.model_validate({"episodes": list(declarations)}),
    )


def test_section_aware_exposure_preserves_late_method_and_accounts_for_omissions(tmp_path):
    method = "## Procedure\nUse the active calibration curve."
    document = "## Background\n" + "Station history. " * 30 + "\n\n" + method
    collection, _, store = _collection(tmp_path, {"north": {"method.md": document}})
    manifest = _prepare(collection, store, {"source_folder": "north", "supervision": [
        {"path": "method.md", "kind": "procedure", "origin": "reconstructed"},
    ]})
    options = dict(additional_supervision=("procedure",), supervision_total_characters=len(method))
    baseline, original_receipt = select_training_episodes(collection, manifest, TrainingSelection(**options), store)
    selected, receipt = select_training_episodes(collection, manifest, TrainingSelection(
        **options, supervision_representation="section_aware",
    ), store)

    baseline_text = _context(baseline)["demonstrations"][0]["declared_supervision"][0]["excerpt"]
    exposed = _context(selected)["demonstrations"][0]["declared_supervision"][0]
    assert baseline_text == document[:len(method)]
    assert exposed["excerpt"] == method
    assert exposed["authority"] == "reconstructed_procedure"
    assert exposed["eligibility"] == "exploratory"
    reference, = receipt.supervision_excerpts
    assert reference.sha256 == hashlib.sha256(document.encode()).hexdigest()
    assert reference.characters == original_receipt.supervision_excerpts[0].characters == len(method)
    assert reference.selected_source_ranges == ((len(document) - len(method), len(document)),)
    assert reference.omitted_characters == len(document) - len(method)
    assert reference.representation == "section_aware"
    assert reference.truncated
    assert method not in receipt.model_dump_json()
    assert select_training_episodes(collection, manifest, receipt.selection, store)[1] == receipt


def test_short_artifact_does_not_reduce_another_artifacts_budget(tmp_path):
    collection, _, store = _collection(tmp_path, {"north": {
        "method.txt": "Procedure " * 20, "actions.txt": "Action " * 20, "review.txt": "Required.",
    }})
    manifest = _prepare(collection, store, {"source_folder": "north", "supervision": [
        {"path": "method.txt", "kind": "procedure", "origin": "observed"},
        {"path": "actions.txt", "kind": "trajectory", "origin": "observed"},
        {"path": "review.txt", "kind": "correction", "origin": "expert_supplied"},
    ]})
    options = dict(additional_supervision=("procedure", "trajectory", "correction"),
                   supervision_total_characters=109, supervision_artifact_characters=65)
    for representation in ("excerpt", "section_aware"):
        _, receipt = select_training_episodes(collection, manifest, TrainingSelection(
            **options, supervision_representation=representation,
        ), store)
        assert {ref.kind: ref.characters for ref in receipt.supervision_excerpts} == {
            "procedure": 50, "trajectory": 50, "correction": 9,
        }
        assert receipt.supervision_characters == 109


def test_oversized_relevant_section_takes_precedence_over_short_preface(tmp_path):
    method = "## Procedure\nFirst calibrate with independent material. Then record the check results."
    document = "Preface.\n\n" + method
    collection, _, store = _collection(tmp_path, {"north": {"method.md": document}})
    manifest = _prepare(collection, store, {"source_folder": "north", "supervision": [
        {"path": "method.md", "kind": "procedure", "origin": "reconstructed"},
    ]})
    selected, _ = select_training_episodes(collection, manifest, TrainingSelection(
        additional_supervision=("procedure",), supervision_representation="section_aware",
        supervision_total_characters=40,
    ), store)
    item, = selected.demonstrations
    ref, = item.training_supervision
    assert ref.excerpt == method[:40]


@pytest.mark.parametrize("field", ["product", "sidecar"])
def test_independent_references_are_ineligible_for_adaptation(tmp_path, field):
    collection, _, store = _collection(tmp_path, {"north": {"reference.txt": "Evaluation-only target."}})
    reference = "independent_evaluation_reference"
    declaration = {"source_folder": "north"}
    if field == "product":
        declaration["product_authority"] = reference
    else:
        declaration["supervision"] = [
            {"path": "reference.txt", "kind": "constraint", "origin": "expert_supplied", "authority": reference},
        ]
    with pytest.raises(ValueError, match="independent evaluation references"):
        _prepare(collection, store, declaration)


def test_rejected_product_is_retained_for_review_and_omitted_from_learning(tmp_path):
    collection, workspace, store = _collection(tmp_path, {"north": {}, "south": {}})
    manifest = _prepare(collection, store, {"source_folder": "south", "product_authority": "rejected_observation"})
    rejected = next(episode for episode in manifest.episodes if episode.product_authority == "rejected_observation")
    assert rejected.supervision.products is False
    selected, receipt = select_training_episodes(collection, manifest, TrainingSelection(), store)
    (visible,) = selected.demonstrations
    assert visible.task_input.parsed == {"station": "north"}
    assert receipt.excluded_episode_ids == (rejected.episode_id,)
    report = write_preparation_report(collection, manifest, workspace).read_text()
    assert "Report schema 2" in report
    assert "rejected_observation" in report and "contrast_only" in report


def test_evidence_linkage_and_expert_origin_do_not_confer_adjudication(tmp_path):
    collection, _, store = _collection(tmp_path, {"north": {
        "source.txt": "Evidence-linked observation.", "feedback.txt": "Proposed correction.",
    }})
    manifest = _prepare(collection, store, {"source_folder": "north", "supervision": [
        {"path": "source.txt", "kind": "constraint", "origin": "observed",
         "authority": "evidence_linked_observation"},
        {"path": "feedback.txt", "kind": "correction", "origin": "expert_supplied"},
    ]})
    assert manifest.episodes[0].product_authority == "historical_draft"
    _, receipt = select_training_episodes(collection, manifest, TrainingSelection(
        additional_supervision=("constraint", "correction"),
    ), store)
    assert {ref.kind: (ref.authority, ref.eligibility) for ref in receipt.supervision_excerpts} == {
        "constraint": ("evidence_linked_observation", "exploratory"),
        "correction": ("unreviewed_observation", "exploratory"),
    }

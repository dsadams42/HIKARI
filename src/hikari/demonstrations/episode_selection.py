"""Deterministic episode subsampling and controlled demonstration exposure."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Literal

from pydantic import Field

from hikari.demonstrations.episodes import EpisodeManifest, EpisodeModel, _fingerprint
from hikari.demonstrations.models import DemonstrationCollection, ProjectDemonstration
from hikari.demonstrations.profiling import TableProfile, is_source_column, profile_csv
from hikari.demonstrations.source_preparation import URL_PATTERN
from hikari.evidence.store import ArtifactStore


class TrainingSelection(EpisodeModel):
    supervision: Literal["products", "grounded"] = "grounded"
    max_episodes: int | None = Field(default=None, ge=1)
    seed: int = 0


class TrainingExposure(EpisodeModel):
    dataset_sha256: str
    selection: TrainingSelection
    episode_ids: tuple[str, ...]


def _products_only(item: ProjectDemonstration, store: ArtifactStore) -> ProjectDemonstration:
    product = store.read_bytes(item.task_output.artifact_id).decode("utf-8-sig")
    original = TableProfile.model_validate(item.task_output.profile)
    table = profile_csv(product, max_representative_records=original.sampling_limit)
    included = [column.name for column in table.columns
                if not is_source_column(column) and not URL_PATTERN.search(column.name)]
    if not included:
        raise ValueError("Product-only exposure requires at least one non-citation scientific column.")
    reader = csv.DictReader(io.StringIO(product, newline=""))
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, included)
    writer.writeheader()
    for row in reader:
        writer.writerow({name: URL_PATTERN.sub("", row.get(name) or "").strip() for name in included})
    clean = profile_csv(buffer.getvalue(), max_representative_records=table.sampling_limit).model_copy(update={
        "representative_records": tuple(record.model_copy(update={
            "values": {name: URL_PATTERN.sub("", value).strip()
                       for name, value in record.values.items() if name in included},
            "selection_reasons": ("representative historical row",),
        }) for record in original.representative_records),
    })
    return item.model_copy(update={
        "task_output": item.task_output.model_copy(update={"profile": clean.model_dump(mode="json")}),
        "evidence_artifact_ids": (), "review_artifact_ids": (), "trace_artifact_ids": (), "source_packet": None,
        "metadata": {key: value for key, value in item.metadata.items() if key != "historical_evidence_readiness"},
    })


def select_training_episodes(
    collection: DemonstrationCollection, manifest: EpisodeManifest, selection: TrainingSelection, store: ArtifactStore,
) -> tuple[DemonstrationCollection, TrainingExposure]:
    if collection.collection_id != manifest.collection_id:
        raise ValueError("Training exposure must select from the prepared collection.")
    if selection.max_episodes is not None and selection.max_episodes > manifest.episode_count:
        raise ValueError("The training selection requests more episodes than are available.")
    ordered = sorted(manifest.episodes, key=lambda episode: _fingerprint([selection.seed, episode.episode_id]))
    chosen = tuple(sorted(episode.episode_id for episode in ordered[:selection.max_episodes]))
    by_id = {item.demonstration_id: item for item in collection.demonstrations}
    selected = tuple(by_id[key] for key in chosen)
    if selection.supervision == "products":
        selected = tuple(_products_only(item, store) for item in selected)
    receipt = TrainingExposure(dataset_sha256=manifest.digest, selection=selection, episode_ids=chosen)
    return collection.model_copy(update={
        "collection_id": "collection-" + _fingerprint(receipt.model_dump(mode="json"))[:20],
        "demonstrations": selected,
    }), receipt


def write_episode_receipts(manifest: EpisodeManifest, output: Path, exposure: TrainingExposure | None = None) -> None:
    (output / "training-episodes.json").write_text(
        manifest.model_dump_json(indent=2) + "\n",
        encoding="utf-8",
    )
    if exposure is not None:
        (output / "training-exposure.json").write_text(exposure.model_dump_json(indent=2) + "\n", encoding="utf-8")

"""Deterministic episode subsampling and controlled demonstration exposure."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from hikari.core.redaction import redact_text
from hikari.demonstrations.episodes import (
    EpisodeManifest,
    EpisodeModel,
    SupervisionArtifact,
    TrainingEpisode,
    _fingerprint,
)
from hikari.demonstrations.models import (
    DatasetPartition,
    DemonstrationCollection,
    ProjectDemonstration,
)
from hikari.demonstrations.profiling import TableProfile, is_source_column, profile_csv
from hikari.demonstrations.source_preparation import URL_PATTERN
from hikari.demonstrations.supervision import SupervisionExcerpt, SupervisionKind
from hikari.demonstrations.tabular_products import profile_structured_product
from hikari.evidence.store import ArtifactStore


class TrainingCorpusChangedError(ValueError):
    """A new run encountered different training content from an earlier arm."""


class TrainingSelection(EpisodeModel):
    supervision: Literal["objective", "products", "grounded"] = "grounded"
    max_episodes: int | None = Field(default=None, ge=1)
    seed: int = 0
    additional_supervision: tuple[SupervisionKind, ...] = ()

    @model_validator(mode="after")
    def validate_exposure(self) -> TrainingSelection:
        if self.supervision == "objective" and (self.max_episodes is not None or self.additional_supervision):
            raise ValueError("Objective-only exposure cannot select episodes or supervision.")
        if len(self.additional_supervision) != len(set(self.additional_supervision)):
            raise ValueError("Choose each additional supervision kind once.")
        return self


class SupervisionExposureReceipt(EpisodeModel):
    episode_id: str
    sha256: str
    kind: SupervisionKind
    excerpt_sha256: str
    characters: int
    truncated: bool


class TrainingExposure(EpisodeModel):
    dataset_sha256: str
    selection: TrainingSelection
    episode_ids: tuple[str, ...]
    supervision_excerpts: tuple[SupervisionExposureReceipt, ...] = ()


def _products_only(item: ProjectDemonstration, store: ArtifactStore) -> ProjectDemonstration:
    product = store.read_bytes(item.task_output.artifact_id)
    original = TableProfile.model_validate(item.task_output.profile)
    included = [column.name for column in original.columns
                if not is_source_column(column) and not URL_PATTERN.search(column.name)]
    if not included:
        raise ValueError("Product-only exposure requires at least one non-citation scientific column.")

    def clean_text(value: str) -> str:
        return URL_PATTERN.sub("", value).strip()

    if item.task_output.file_format == "csv":
        reader = csv.DictReader(io.StringIO(product.decode("utf-8-sig"), newline=""))
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, included)
        writer.writeheader()
        for row in reader:
            writer.writerow({name: clean_text(row.get(name) or "") for name in included})
        profile = profile_csv(buffer.getvalue(), max_representative_records=original.sampling_limit)
    else:
        profile = profile_structured_product(
            product, item.task_output.file_format, max_representative_records=original.sampling_limit,
            included_columns=included, clean_text=clean_text,
        )
    clean = profile.model_copy(update={
        "representative_records": tuple(record.model_copy(update={
            "values": {name: clean_text(value) for name, value in record.values.items() if name in included},
            "selection_reasons": ("representative historical row",),
        }) for record in original.representative_records),
    })
    return item.model_copy(update={
        "task_output": item.task_output.model_copy(update={"profile": clean.model_dump(mode="json")}),
        "evidence_artifact_ids": (), "review_artifact_ids": (), "trace_artifact_ids": (), "source_packet": None,
        "training_supervision": (),
        "metadata": {key: value for key, value in item.metadata.items() if key != "historical_evidence_readiness"},
    })


def _extra_refs(episode: TrainingEpisode, kinds: tuple[SupervisionKind, ...]) -> list[SupervisionArtifact]:
    return [item for group in (episode.methods, episode.trajectory, episode.feedback, episode.criteria)
            for item in group or () if item.kind in kinds]


def _expose_supervision(
    episodes: tuple[TrainingEpisode, ...], kinds: tuple[SupervisionKind, ...], store: ArtifactStore,
) -> tuple[dict[str, tuple[SupervisionExcerpt, ...]], tuple[SupervisionExposureReceipt, ...]]:
    if not kinds:
        return {}, ()
    candidates = [(episode.episode_id, ref) for episode in episodes for ref in _extra_refs(episode, kinds)]
    remaining = 16_000
    by_episode: dict[str, list[SupervisionExcerpt]] = {}
    receipts = []
    for index, (episode_id, ref) in enumerate(candidates):
        allowance = min(1_600, remaining // (len(candidates) - index))
        if allowance == 0:
            raise ValueError("The requested supervision exceeds the excerpt budget. Select fewer examples or modalities.")
        if store.get(ref.artifact_id).content_hash != ref.sha256:
            raise ValueError("Supervision content differs from its manifest fingerprint.")
        try:
            source = store.read_bytes(ref.artifact_id).decode("utf-8-sig").strip()
        except UnicodeError as exc:
            raise ValueError("Selected supervision requires a UTF-8 text, Markdown, CSV, or JSON excerpt.") from exc
        source = redact_text(source)
        if not source or "\x00" in source:
            raise ValueError("Selected supervision must be readable, nonempty text.")
        excerpt = source[:allowance]
        remaining -= len(excerpt)
        truncated = len(source) > len(excerpt)
        by_episode.setdefault(episode_id, []).append(SupervisionExcerpt(
            artifact_id=ref.artifact_id, sha256=ref.sha256, kind=ref.kind, origin=ref.origin,
            excerpt=excerpt, truncated=truncated,
        ))
        receipts.append(SupervisionExposureReceipt(
            episode_id=episode_id, sha256=ref.sha256, kind=ref.kind,
            excerpt_sha256=_fingerprint(excerpt), characters=len(excerpt), truncated=truncated,
        ))
    return {key: tuple(values) for key, values in by_episode.items()}, tuple(receipts)


def select_training_episodes(
    collection: DemonstrationCollection, manifest: EpisodeManifest, selection: TrainingSelection, store: ArtifactStore,
) -> tuple[DemonstrationCollection | None, TrainingExposure]:
    if collection.partition is not DatasetPartition.ADAPTATION or any(
        item.partition is not DatasetPartition.ADAPTATION for item in collection.demonstrations
    ):
        raise ValueError("Training exposure requires the adaptation partition.")
    if collection.collection_id != manifest.collection_id:
        raise ValueError("Training exposure must select from the prepared collection.")
    if selection.supervision == "objective":
        return None, TrainingExposure(dataset_sha256=manifest.digest, selection=selection, episode_ids=())
    if selection.max_episodes is not None and selection.max_episodes > manifest.episode_count:
        raise ValueError("The training selection requests more episodes than are available.")
    ordered = sorted(manifest.episodes, key=lambda episode: _fingerprint([selection.seed, episode.episode_id]))
    selected_episodes = tuple(sorted(ordered[:selection.max_episodes], key=lambda episode: episode.episode_id))
    chosen = tuple(episode.episode_id for episode in selected_episodes)
    by_id = {item.demonstration_id: item for item in collection.demonstrations}
    extra, references = _expose_supervision(selected_episodes, selection.additional_supervision, store)
    selected = tuple(by_id[key] for key in chosen)
    if selection.supervision == "products":
        selected = tuple(_products_only(item, store) for item in selected)
    selected = tuple(item.model_copy(update={"training_supervision": extra.get(item.demonstration_id, ())})
                     for item in selected)
    receipt = TrainingExposure(
        dataset_sha256=manifest.digest, selection=selection, episode_ids=chosen, supervision_excerpts=references,
    )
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

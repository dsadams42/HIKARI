"""Deterministic episode subsampling and controlled demonstration exposure."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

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
from hikari.demonstrations.profiling import TableProfile, is_source_column, profile_csv, profile_json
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
    visible_episode_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class PreparedLearningView:
    collection: DemonstrationCollection | None
    exposure: TrainingExposure


_REFERENCE_KEY = re.compile(r"(?:^|[^a-z])(?:urls?|uris?|quotes?|quotations?|citations?|excerpts?)(?:$|[^a-z])")


def _is_input_citation(name: str) -> bool:
    snake_case = re.sub(r"([a-z])([A-Z])", r"\1_\2", name)
    return bool(_REFERENCE_KEY.search(snake_case.casefold()) or URL_PATTERN.search(name))


def _without_input_citations(value: Any) -> Any:
    if isinstance(value, dict):
        return {name: _without_input_citations(item) for name, item in value.items() if not _is_input_citation(name)}
    if isinstance(value, list):
        return [_without_input_citations(item) for item in value]
    return URL_PATTERN.sub("", value).strip() if isinstance(value, str) else value


def _project_input(parsed: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    projected: dict[str, Any] = {}
    for field in fields:
        parts = field.split(".")
        value: Any = parsed
        for part in parts:
            if not isinstance(value, dict) or part not in value:
                break
            value = value[part]
        else:
            if isinstance(value, dict) or isinstance(value, list) and any(isinstance(cell, (dict, list)) for cell in value):
                raise ValueError(f"Declare scalar historical input fields or lists of scalar values: {field}")
            target = projected
            for part in parts[:-1]:
                target = target.setdefault(part, {})
            target[parts[-1]] = value
    return projected


def _project_product(
    item: ProjectDemonstration, store: ArtifactStore, *, isolated_intake: bool, hide_evidence: bool,
    product_fields: frozenset[str] | None, input_fields: tuple[str, ...],
) -> ProjectDemonstration:
    product = store.read_bytes(item.task_output.artifact_id)
    original = TableProfile.model_validate(item.task_output.profile)
    included = [
        column.name for column in original.columns
        if (product_fields is None or column.name in product_fields)
        and (not hide_evidence or (not is_source_column(column) and not URL_PATTERN.search(column.name)))
    ]
    if not included:
        raise ValueError("The exposure must include at least one eligible scientific product column.")

    def clean_text(value: str) -> str:
        return URL_PATTERN.sub("", value).strip() if hide_evidence else value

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
    clean = profile if isolated_intake else profile.model_copy(update={
        "representative_records": tuple(record.model_copy(update={
            "values": {name: clean_text(value) for name, value in record.values.items() if name in included},
            "selection_reasons": ("representative historical row",),
        }) for record in original.representative_records),
    })
    task_input = item.task_input
    if isolated_intake:
        masked = _project_input(task_input.parsed, input_fields)
        if hide_evidence:
            masked = _without_input_citations(masked)
        task_input = task_input.model_copy(update={
            "parsed": masked, "profile": profile_json(masked).model_dump(mode="json"), "original_content": "",
        })
    return item.model_copy(update={
        "task_input": task_input,
        "task_output": item.task_output.model_copy(update={"profile": clean.model_dump(mode="json")}),
        **({
            "evidence_artifact_ids": (), "review_artifact_ids": (), "trace_artifact_ids": (), "source_packet": None,
            "training_supervision": (),
            "metadata": {key: value for key, value in item.metadata.items() if key != "historical_evidence_readiness"},
        } if hide_evidence else {}),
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
    *, isolated_intake: bool = False, product_fields: frozenset[str] | None = None, input_fields: tuple[str, ...] = (),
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
    if isolated_intake and product_fields is None:
        raise ValueError("Isolated exposure needs a declared scientific product projection.")
    if selection.supervision == "products" or product_fields is not None:
        selected = tuple(_project_product(
            item, store, isolated_intake=isolated_intake,
            hide_evidence=selection.supervision == "products", product_fields=product_fields, input_fields=input_fields,
        ) for item in selected)
    if isolated_intake:
        selected = tuple(item.model_copy(update={
            "evidence_artifact_ids": (), "review_artifact_ids": (), "trace_artifact_ids": (),
        }) for item in selected)
    selected = tuple(item.model_copy(update={"training_supervision": extra.get(item.demonstration_id, ())})
                     for item in selected)
    visible_ids: tuple[str, ...] = ()
    if isolated_intake:
        visible_ids = tuple(f"demo-study-{number:03d}" for number in range(1, len(selected) + 1))
        selected = tuple(item.model_copy(update={"demonstration_id": visible_id})
                         for item, visible_id in zip(selected, visible_ids, strict=True))
    receipt = TrainingExposure(
        dataset_sha256=manifest.digest, selection=selection, episode_ids=chosen, supervision_excerpts=references,
        visible_episode_ids=visible_ids,
    )
    identity = [
        collection.project_id, selection.supervision,
        [(item.task_input.parsed, item.task_output.profile, [ref.excerpt for ref in item.training_supervision])
         for item in selected],
    ] if isolated_intake else receipt.model_dump(mode="json", exclude={"visible_episode_ids"})
    return collection.model_copy(update={
        "collection_id": "collection-" + _fingerprint(identity)[:20],
        "demonstrations": selected,
        **({"supplementary_context": None, "issues": (), "metadata": {"isolated_supervision": True}} if isolated_intake else {}),
    }), receipt


def write_episode_receipts(manifest: EpisodeManifest, output: Path, exposure: TrainingExposure | None = None) -> None:
    (output / "training-episodes.json").write_text(
        manifest.model_dump_json(indent=2) + "\n",
        encoding="utf-8",
    )
    if exposure is not None:
        (output / "training-exposure.json").write_text(exposure.model_dump_json(indent=2) + "\n", encoding="utf-8")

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
from hikari.demonstrations.supervision import (
    SupervisionAuthority,
    SupervisionEligibility,
    SupervisionExcerpt,
    SupervisionKind,
    SupervisionRepresentation,
    supervision_ranges,
)
from hikari.demonstrations.tabular_products import profile_structured_product
from hikari.evidence.store import ArtifactStore


class TrainingCorpusChangedError(ValueError):
    """A new run encountered different training content from an earlier arm."""


class TrainingSelection(EpisodeModel):
    supervision: Literal["objective", "products", "grounded"] = "grounded"
    max_episodes: int | None = Field(default=None, ge=1)
    seed: int = 0
    additional_supervision: tuple[SupervisionKind, ...] = ()
    supervision_representation: SupervisionRepresentation = SupervisionRepresentation.EXCERPT
    supervision_total_characters: int = Field(default=16_000, ge=1)
    supervision_artifact_characters: int = Field(default=1_600, ge=1)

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
    representation: SupervisionRepresentation = SupervisionRepresentation.EXCERPT
    authority: SupervisionAuthority = SupervisionAuthority.UNREVIEWED_OBSERVATION
    eligibility: SupervisionEligibility = SupervisionEligibility.EXPLORATORY
    allowance: int | None = None
    source_characters: int | None = None
    selected_source_ranges: tuple[tuple[int, int], ...] = ()
    omitted_characters: int | None = None


class TrainingExposure(EpisodeModel):
    dataset_sha256: str
    selection: TrainingSelection
    episode_ids: tuple[str, ...]
    supervision_excerpts: tuple[SupervisionExposureReceipt, ...] = ()
    visible_episode_ids: tuple[str, ...] = ()
    excluded_episode_ids: tuple[str, ...] = ()
    supervision_characters: int = 0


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


def _read_supervision(ref: SupervisionArtifact, store: ArtifactStore) -> str:
    if store.get(ref.artifact_id).content_hash != ref.sha256:
        raise ValueError("Supervision content differs from its manifest fingerprint.")
    try:
        source = redact_text(store.read_bytes(ref.artifact_id).decode("utf-8-sig").strip())
    except UnicodeError as exc:
        raise ValueError("Selected supervision requires a UTF-8 text, Markdown, CSV, or JSON excerpt.") from exc
    if not source or "\x00" in source:
        raise ValueError("Selected supervision must be readable, nonempty text.")
    return source


def _expose_supervision(
    episodes: tuple[TrainingEpisode, ...], selection: TrainingSelection, store: ArtifactStore,
) -> tuple[dict[str, tuple[SupervisionExcerpt, ...]], tuple[SupervisionExposureReceipt, ...]]:
    candidates = [(episode.episode_id, ref) for episode in episodes for ref in episode.supervision_artifacts
                  if ref.kind in selection.additional_supervision]
    remaining = selection.supervision_total_characters
    if len(candidates) > remaining:
        raise ValueError("The supervision budget must allow at least one character per selected artifact.")

    # Allocate against the same normalized source lengths in every representation.
    # Read each source on demand so large documents do not accumulate in memory.
    capacities = [min(selection.supervision_artifact_characters, len(_read_supervision(ref, store)))
                  for _, ref in candidates]
    allowances = [0] * len(capacities)
    for position, index in enumerate(sorted(range(len(capacities)), key=capacities.__getitem__)):
        slots = len(capacities) - position
        allowance = min(capacities[index], (remaining + slots - 1) // slots)
        allowances[index] = allowance
        remaining -= allowance

    by_episode: dict[str, list[SupervisionExcerpt]] = {}
    receipts = []
    for (episode_id, ref), allowance in zip(candidates, allowances, strict=True):
        source = _read_supervision(ref, store)
        authority = ref.resolved_authority
        representation = selection.supervision_representation
        ranges = supervision_ranges(source, ref.kind, representation, allowance)
        excerpt = "".join(source[start:end] for start, end in ranges)
        truncated = len(source) > len(excerpt)
        by_episode.setdefault(episode_id, []).append(SupervisionExcerpt(
            artifact_id=ref.artifact_id, sha256=ref.sha256, kind=ref.kind, origin=ref.origin,
            excerpt=excerpt, truncated=truncated, authority=authority, representation=representation,
        ))
        receipts.append(SupervisionExposureReceipt(
            episode_id=episode_id, sha256=ref.sha256, kind=ref.kind,
            excerpt_sha256=_fingerprint(excerpt), characters=len(excerpt), truncated=truncated,
            authority=authority, eligibility=authority.eligibility, representation=representation, allowance=allowance,
            source_characters=len(source), selected_source_ranges=ranges, omitted_characters=len(source) - len(excerpt),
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
    eligible = [episode for episode in manifest.episodes if episode.supervision.products
                and episode.product_authority.eligibility is not SupervisionEligibility.CONTRAST_ONLY]
    excluded = tuple(sorted({episode.episode_id for episode in manifest.episodes}
                            - {episode.episode_id for episode in eligible}))
    if not eligible:
        raise ValueError("The training manifest has no episodes with products eligible for learning.")
    if selection.max_episodes is not None and selection.max_episodes > len(eligible):
        raise ValueError("The training selection requests more episodes than are available.")
    ordered = sorted(eligible, key=lambda episode: _fingerprint([selection.seed, episode.episode_id]))
    selected_episodes = tuple(sorted(ordered[:selection.max_episodes], key=lambda episode: episode.episode_id))
    chosen = tuple(episode.episode_id for episode in selected_episodes)
    by_id = {item.demonstration_id: item for item in collection.demonstrations}
    extra, references = _expose_supervision(selected_episodes, selection, store)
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
    selected = tuple(item.model_copy(update={
        "training_supervision": extra.get(item.demonstration_id, ()),
        "training_product_authority": episode.product_authority,
    }) for item, episode in zip(selected, selected_episodes, strict=True))
    visible_ids: tuple[str, ...] = ()
    if isolated_intake:
        visible_ids = tuple(f"demo-study-{number:03d}" for number in range(1, len(selected) + 1))
        selected = tuple(item.model_copy(update={"demonstration_id": visible_id})
                         for item, visible_id in zip(selected, visible_ids, strict=True))
    receipt = TrainingExposure(
        dataset_sha256=manifest.digest, selection=selection, episode_ids=chosen, supervision_excerpts=references,
        visible_episode_ids=visible_ids, excluded_episode_ids=excluded,
        supervision_characters=sum(ref.characters for ref in references),
    )
    identity = [
        collection.project_id, selection.supervision,
        [(item.task_input.parsed, item.task_output.profile, item.training_product_authority,
          [ref.model_dump(mode="json", exclude={"artifact_id"}) for ref in item.training_supervision])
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

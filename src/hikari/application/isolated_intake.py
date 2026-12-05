"""Build a fresh experimental intake from a fixed authority and a masked episode view."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field, model_validator

from hikari.adaptation.single_pass import _context
from hikari.backends.base import ReasoningBackend
from hikari.demonstrations.episode_selection import (
    PreparedLearningView,
    write_episode_receipts,
)
from hikari.demonstrations.episodes import (
    EpisodeAnnotations,
    EpisodeManifest,
    prepare_episodes,
)
from hikari.demonstrations.ingestion import ingest_collection
from hikari.demonstrations.models import DemonstrationCollection
from hikari.evidence.store import ArtifactStore
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import (
    IntakeInput,
    IntakeModel,
    IntakeSession,
    ProjectConventions,
)
from hikari.initialization.historical_sources import (
    materialize_historical_pairs,
    reviewed_historical_corpus,
)
from hikari.initialization.material_review import validated_historical_pairs
from hikari.projects.output_design import OutputDesign


class ExperimentAuthority(IntakeModel):
    """Scientist-authored common inputs prepared without the material under ablation."""

    intent: IntakeInput
    conventions: ProjectConventions = ProjectConventions()
    historical_input_fields: tuple[str, ...] = Field(default=(), max_length=64)
    historical_product_fields: tuple[str, ...] = Field(default=(), max_length=256)

    @model_validator(mode="after")
    def review_constraints(self) -> ExperimentAuthority:
        if not self.intent.objective or self.intent.allow_live_evidence or self.intent.evidence_route not in (None, "local", "replay"):
            raise ValueError("Isolated experiments require a fixed objective and frozen local or replay evidence.")
        if any(not part.strip() for field in self.historical_input_fields for part in field.split(".")):
            raise ValueError("Use nonempty dotted historical input field paths.")
        if any(not field.strip() for field in self.historical_product_fields):
            raise ValueError("Use nonempty historical product field names.")
        return self

    @property
    def product_fields(self) -> frozenset[str] | None:
        if self.historical_product_fields:
            return frozenset(self.historical_product_fields)
        design = self.intent.output_design
        if design is None:
            return None
        measurements = {field.historical_column or field.name for field in design.fields}
        identity = design.historical_entity_column or design.entity_id_column
        return frozenset(measurements | ({identity} if identity else set()))


class IsolatedExperimentIntake(Elicitation):
    def __init__(
        self, root: Path, backend: ReasoningBackend, view: PreparedLearningView, output_design: OutputDesign | None,
    ) -> None:
        super().__init__(root, backend)
        self._episode_context = _context(view.collection, output_design) if view.collection is not None else None

    def _example_context(self, session: IntakeSession, visible_refs: set[str]) -> dict[str, Any]:
        context = super()._example_context(session, visible_refs)
        if self._episode_context is not None:
            context["controlled_historical_examples"] = self._episode_context
        return context

    def begin_authority(self, authority: ExperimentAuthority) -> IntakeSession:
        intent = authority.intent.model_copy(update={"evidence_route": authority.intent.evidence_route or "replay"})
        if authority.conventions.rules:
            self.confirm_conventions(intent.project_id, authority.conventions.model_copy(update={"version": 0}))
        return self.start(intent)


def prepare_experiment_corpus(
    engine: Elicitation,
    session: IntakeSession,
    output: Path,
    annotations: EpisodeAnnotations | None,
    annotations_root: Path | None,
) -> tuple[DemonstrationCollection | None, EpisodeManifest | None, ArtifactStore | None]:
    """Freeze eligible original pairs locally before assembling any learner input."""
    pairs = validated_historical_pairs(engine, session)
    if not pairs:
        if annotations is not None:
            raise ValueError("Episode annotations need an approved task/product pair.")
        return None, None, None
    corpus, _ = reviewed_historical_corpus(engine, session, pairs)
    if corpus is None:
        corpus = output / "source-pairs"
        materialize_historical_pairs(engine, pairs, corpus)
    collection = ingest_collection(corpus, output, project_id=session.intent.project_id, strict_paths=True)
    store = ArtifactStore(output / "artifacts")
    manifest = prepare_episodes(collection, annotations=annotations, artifact_store=store, annotations_root=annotations_root)
    write_episode_receipts(manifest, output)
    return collection, manifest, store

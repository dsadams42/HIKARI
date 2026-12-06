"""Task-scoped view over the original scientific records and validation history."""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations
from typing import Literal

from pydantic import BaseModel, ConfigDict

from hikari.coverage.models import CoverageGap
from hikari.discovery.service import EntityDiscoveryTarget
from hikari.evidence.models import Observation
from hikari.persistence.models import ValidationRecord
from hikari.persistence.repository import ScientificRepository
from hikari.projects.loader import package_content_digest
from hikari.review.models import ReviewStatus
from hikari.review.service import ReviewService
from hikari.validation.models import ValidationDisposition


class WorkingModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ScientificCollectionScope(WorkingModel):
    collection_id: str
    package_digest: str
    prior_run_ids: tuple[str, ...]
    open_gaps: tuple[CoverageGap, ...] = ()
    table_as_search: bool = False
    entity_target: EntityDiscoveryTarget | None = None
    known_table_entities: tuple[EntityDiscoveryTarget, ...] = ()


class ObservationRelationship(WorkingModel):
    earlier_id: str
    later_id: str
    kind: Literal["corroborates", "alternative", "conflict", "supersedes"]


class ScientificWorkingState(WorkingModel):
    observation_ids: tuple[str, ...] = ()
    eligible_observation_ids: tuple[str, ...] = ()
    relationships: tuple[ObservationRelationship, ...] = ()
    revalidation_required_ids: tuple[str, ...] = ()
    rule_abstentions: tuple[dict[str, object], ...] = ()
    rule_diagnostics: tuple[dict[str, object], ...] = ()


def _measurement_scope(observation: Observation) -> str:
    return package_content_digest({
        "temporal": observation.temporal_context,
        "geographic": observation.geographic_context,
        "scientific": observation.scientific_context,
        "unit": observation.unit,
    })


def _value_key(observation: Observation) -> str:
    return package_content_digest({"value": observation.value})


class WorkingObservationSet:
    """Select validated prior operands and retain the references behind decisions."""

    def __init__(
        self,
        repository: ScientificRepository,
        review: ReviewService,
        *,
        prior_run_ids: tuple[str, ...],
        package_digest: str,
        current_observations: tuple[Observation, ...] = (),
    ) -> None:
        self.repository = repository
        self.review = review
        self.observations: dict[str, Observation] = {}
        self.eligible: dict[str, Observation] = {}
        self.candidates: dict[str, Observation] = {}
        self.relationships: list[ObservationRelationship] = []
        self.affected: dict[str, set[str]] = defaultdict(set)

        for run_id in prior_run_ids:
            superseded = set(repository.entity_normalization_input_ids(workflow_run_id=run_id))
            for observation in repository.list_observations(
                workflow_run_id=run_id, package_digest=package_digest,
            ):
                identifier = observation.observation_id
                if identifier in superseded:
                    continue
                self.observations[identifier] = observation
                status = review.status(identifier)
                validations = repository.validations_for(identifier)
                if status in {ReviewStatus.REJECTED, ReviewStatus.CORRECTED}:
                    continue
                if any(not item.technical_valid for item in validations):
                    continue
                if status is ReviewStatus.ACCEPTED or (
                    status is ReviewStatus.DRAFT
                    and validations
                    and validations[-1].scientific_outcome == ValidationDisposition.SUPPORTED_DRAFT.value
                    and not validations[-1].details.get("source_supported_without_canonical_match")
                ):
                    self.eligible[identifier] = observation
                    self.candidates[identifier] = observation
                elif review.pending_revalidation(identifier):
                    self.affected[identifier]
                    self.candidates[identifier] = observation
                elif validations and validations[-1].scientific_outcome == ValidationDisposition.CONFLICTING_EVIDENCE.value:
                    self.candidates[identifier] = observation

        self.observations.update((item.observation_id, item) for item in current_observations)
        self.eligible.update((item.observation_id, item) for item in current_observations)
        self.candidates.update((item.observation_id, item) for item in current_observations)
        self._reconcile()

    def _reconcile(self) -> None:
        grouped: dict[tuple[str, str], list[Observation]] = defaultdict(list)
        for observation in self.candidates.values():
            if observation.value is not None:
                grouped[(observation.entity_id, observation.attribute_id)].append(observation)
        conflicted: dict[str, set[str]] = defaultdict(set)
        for group in grouped.values():
            identical: set[tuple[str, str, tuple[str, ...]]] = set()
            for observation in group:
                if observation.observation_id not in self.eligible:
                    continue
                signature = (
                    _measurement_scope(observation), _value_key(observation),
                    tuple(sorted(package_content_digest({
                        "hash": self.repository.get_artifact(fragment.artifact_id).content_hash,
                        "location": fragment.location.model_dump(mode="json"),
                        "content": fragment.content,
                    }) for identifier in observation.evidence_fragment_ids
                        if (fragment := self.repository.get_fragment(identifier)))),
                )
                if signature in identical:
                    self.eligible.pop(observation.observation_id)
                identical.add(signature)
            for earlier, later in combinations(group, 2):
                left, right = earlier.observation_id, later.observation_id
                if _measurement_scope(earlier) != _measurement_scope(later):
                    kind = "alternative"
                elif _value_key(earlier) == _value_key(later):
                    kind = "corroborates"
                else:
                    kind = "conflict"
                    conflicted[left].add(right)
                    conflicted[right].add(left)
                self.relationships.append(ObservationRelationship(earlier_id=left, later_id=right, kind=kind))

        self.affected.update((identifier, set(triggers)) for identifier, triggers in conflicted.items())
        for correction in self.repository.list_corrections():
            left, right = correction.original_observation_id, correction.corrected_observation_id
            if left in self.observations and right in self.observations:
                self.relationships.append(ObservationRelationship(earlier_id=left, later_id=right, kind="supersedes"))
                conflicted[left].add(right)

        # Derivation lineage is append-only. Propagate changes through existing dependencies.
        for identifier in self.observations:
            derivation = self.repository.derivation_for_output(identifier)
            if derivation is None:
                continue
            lineage = self.repository.reconstruct_lineage(identifier)
            triggers = {
                other for dependency in lineage.observation_ids if dependency != identifier
                for other in conflicted.get(dependency, ())
            }
            if triggers:
                self.affected[identifier].update(triggers)
        for identifier in (*conflicted, *self.affected):
            self.eligible.pop(identifier, None)

    def persist_revalidation(self) -> None:
        for identifier, triggers in self.affected.items():
            if not triggers:
                continue
            validation_id = "collection-revalidation-" + package_content_digest(
                {"observation": identifier, "changed_claims": sorted(triggers)}
            )[:24]
            if any(item.validation_id == validation_id for item in self.repository.validations_for(identifier)):
                continue
            self.repository.add_validation(ValidationRecord(
                validation_id=validation_id, target_id=identifier, technical_valid=True,
                scientific_outcome=ValidationDisposition.REQUIRES_HUMAN_REVIEW.value,
                details={"collection_revalidation": True, "changed_claim_ids": sorted(triggers)},
            ))

    def snapshot(self) -> ScientificWorkingState:
        return ScientificWorkingState(
            observation_ids=tuple(self.observations),
            eligible_observation_ids=tuple(self.eligible),
            relationships=tuple(self.relationships),
            revalidation_required_ids=tuple(
                item for item in self.affected if self.review.pending_revalidation(item)
            ),
        )

    def extraction_context(self) -> dict[str, object]:
        # Keep original fragments separate. Previous values must not become current citations.
        observations = tuple(self.eligible.values())[-12:]
        return {
            "known_entities": sorted({item.entity_id for item in observations}),
            "prior_observation_refs": [
                {"observation_id": item.observation_id, "entity_id": item.entity_id,
                 "attribute_id": item.attribute_id, "evidence_fragment_ids": item.evidence_fragment_ids[:6]}
                for item in observations
            ],
            "unresolved_relationships": [
                item.model_dump(mode="json") for item in self.relationships if item.kind == "conflict"
            ][-8:],
        }

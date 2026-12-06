"""Assess candidate and reviewed results against the same agreed pilot standard."""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING, Any

from hikari.coverage.models import CoverageObjective
from hikari.coverage.pilot import PilotCountingUnit, PilotCoverage, assess_pilot_coverage
from hikari.evidence.models import EvidenceFragment, SourceArtifact
from hikari.projects.models import ProjectPackage
from hikari.resolution.models import SpatialStatus
from hikari.review.models import ReviewStatus
from hikari.validation.models import ValidationDisposition

if TYPE_CHECKING:
    from hikari.application.services import ResearchApplication


def reviewed_pilot_coverage(
    package: ProjectPackage, parameters: dict[str, Any], counting_unit: PilotCountingUnit,
) -> CoverageObjective | None:
    """Use the reviewed output contract for pilot counting without a coverage operation."""
    if (coverage := package.coverage_for_task(parameters)) is not None:
        return coverage
    required = tuple(package.output_schema.get("required", ()))
    if not required and counting_unit is PilotCountingUnit.ENTITY:
        return None
    return CoverageObjective(required_attributes=required, minimum_supported_observations=max(1, len(required)))


def assess_pilot_runs(
    application: ResearchApplication, objective: CoverageObjective | None, run_ids: tuple[str, ...], *,
    counting_unit: PilotCountingUnit, target: int, accepted_only: bool = False,
    excluded_ids: Collection[str] = (),
    require_compatible_scope: bool = False,
) -> PilotCoverage:
    repository = application.repository
    observations = []
    reviewed_ids: set[str] = set()
    fragments: dict[str, EvidenceFragment] = {}
    artifacts: dict[str, SourceArtifact] = {}
    derivations: dict[str, tuple[str, ...]] = {}
    spatial: dict[str, SpatialStatus] = {}
    for run_id in run_ids:
        for resolution in repository.list_resolutions(workflow_run_id=run_id):
            if resolution.resolution_type == "spatial" and resolution.decision.get("status"):
                spatial[resolution.target_id] = SpatialStatus(resolution.decision["status"])
        for observation in application.review.reviewable_observations(run_id):
            identifier = observation.observation_id
            status = application.review.status(identifier)
            if status not in {ReviewStatus.DRAFT, ReviewStatus.ACCEPTED} or (
                accepted_only and status is not ReviewStatus.ACCEPTED
            ) or identifier in excluded_ids or application.review.pending_revalidation(identifier):
                continue
            validations = repository.validations_for(identifier)
            if any(not item.technical_valid for item in validations):
                continue
            if status is ReviewStatus.DRAFT and validations and validations[-1].scientific_outcome in {
                ValidationDisposition.UNSUPPORTED.value, ValidationDisposition.REJECTED_TECHNICAL.value,
                ValidationDisposition.CONFLICTING_EVIDENCE.value,
                ValidationDisposition.INSUFFICIENT_EVIDENCE.value,
                ValidationDisposition.REQUIRES_ADDITIONAL_ACQUISITION.value,
                ValidationDisposition.UNRESOLVED_INTERPRETATION.value,
            }:
                continue
            observations.append(observation)
            if status is ReviewStatus.ACCEPTED:
                reviewed_ids.add(identifier)
            if derivation := repository.derivation_for_output(identifier):
                derivations[identifier] = tuple(repository.get_observation(item).attribute_id
                                                for item in derivation.input_observation_ids)
            for fragment_id in observation.evidence_fragment_ids:
                if fragment_id in fragments:
                    continue
                fragment = repository.get_fragment(fragment_id)
                fragments[fragment_id] = fragment
                if fragment.artifact_id not in artifacts:
                    artifacts[fragment.artifact_id] = repository.get_artifact(fragment.artifact_id)
    return assess_pilot_coverage(
        objective, observations, counting_unit=counting_unit, fragments=fragments, artifacts=artifacts, target=target,
        reviewed_observation_ids=reviewed_ids, derivation_input_attributes=derivations,
        spatial_resolution_statuses=spatial,
        require_compatible_scope=require_compatible_scope,
    )

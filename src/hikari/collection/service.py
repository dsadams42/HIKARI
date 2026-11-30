"""Application-owned repeated discovery, execution, coverage, and follow-up."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone

from hikari.acquisition.base import (
    AcquisitionBudgetExceeded,
    AcquisitionError,
    AcquisitionProvider,
)
from hikari.application.services import ResearchApplication
from hikari.collection.models import (
    TERMINAL_COLLECTION_STATES,
    CollectionBudget,
    CollectionRound,
    CollectionRun,
    CollectionRunState,
)
from hikari.collection.store import CollectionStore
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import ExecutionBudget
from hikari.coverage.models import CoverageGap, CoverageRecord, CoverageReport
from hikari.coverage.service import CoverageService
from hikari.coverage.spatial import SpatialCoveragePlanner
from hikari.discovery.service import (
    DiscoveryAcquisitionError,
    DiscoveryNoSources,
    DiscoveryObjective,
    SpatialDiscoveryTarget,
    spatial_bounds_label,
)
from hikari.projects.loader import package_content_digest, package_document
from hikari.projects.models import ProjectPackage
from hikari.resolution.models import Coordinate, SpatialStatus
from hikari.validation.models import ValidationDisposition
from hikari.workflow.models import WorkflowState


class CollectionCoordinator:
    """Coordinate bounded rounds while ordinary HIKARI workflows own science."""

    def __init__(
        self,
        application: ResearchApplication,
        *,
        store: CollectionStore | None = None,
    ) -> None:
        self.application = application
        self.store = store or CollectionStore(application.database)

    def start(
        self,
        package: ProjectPackage,
        task: ScientificTask,
        *,
        provider: AcquisitionProvider,
        objective: DiscoveryObjective,
        collection_id: str,
        approval: ExecutionApproval,
        budget: CollectionBudget,
        max_rounds_per_call: int | None = None,
    ) -> CollectionRun:
        if package.coverage_objective is None:
            raise ValueError("repeated collection requires a project coverage objective")
        self._validate_location_provider(package)
        self._validate_spatial_objective(package, objective)
        content = package_document(package)
        run = CollectionRun(
            collection_id=collection_id,
            project_id=package.project_id,
            package_digest=package_content_digest(content),
            package_content=content,
            task=task,
            discovery_objective=objective,
            approval=approval,
            budget=budget,
        )
        self.store.create(run)
        return self._advance(run, package, provider, max_rounds_per_call)

    def resume(
        self,
        collection_id: str,
        *,
        provider: AcquisitionProvider,
        max_rounds_per_call: int | None = None,
    ) -> CollectionRun:
        run = self.store.get(collection_id)
        if run.state in TERMINAL_COLLECTION_STATES:
            return run
        package = ProjectPackage.model_validate(run.package_content)
        self._validate_location_provider(package)
        self._validate_spatial_objective(package, run.discovery_objective)
        return self._advance(run, package, provider, max_rounds_per_call)

    def _validate_location_provider(self, package: ProjectPackage) -> None:
        if (
            package.location_resolution_policy is not None
            and self.application.geocoding_provider is None
        ):
            raise ValueError("This package requires an authorized geocoding provider.")

    @staticmethod
    def _validate_spatial_objective(
        package: ProjectPackage, objective: DiscoveryObjective
    ) -> None:
        target = objective.spatial_target
        if target is None:
            return
        coverage = package.coverage_objective
        policy = coverage.spatial_policy if coverage is not None else None
        if policy is None:
            raise ValueError(
                "spatial discovery target is not governed by an approved spatial policy"
            )
        assert coverage is not None
        report = SpatialCoveragePlanner().assess(policy, ())
        cell = next(
            (item for item in report.cells if item.cell_id == target.cell_id), None
        )
        if (
            cell is None
            or target.centroid != cell.centroid
            or target.bounds_wgs84 != cell.bounds_wgs84
            or not set(target.required_attributes).issubset(
                coverage.required_attributes
            )
            or target.geographic_label != spatial_bounds_label(cell.bounds_wgs84)
        ):
            raise ValueError(
                "spatial discovery target is outside the approved spatial policy"
            )

    def _advance(
        self,
        run: CollectionRun,
        package: ProjectPackage,
        provider: AcquisitionProvider,
        max_rounds_per_call: int | None,
    ) -> CollectionRun:
        permitted = (
            run.budget.max_rounds - len(run.rounds)
            if max_rounds_per_call is None
            else min(max_rounds_per_call, run.budget.max_rounds - len(run.rounds))
        )
        if permitted <= 0:
            return self._stop(
                run,
                CollectionRunState.BUDGET_EXHAUSTED,
                "maximum_rounds_reached",
            )
        current = run.model_copy(
            update={"state": CollectionRunState.RUNNING, "updated_at": _now()}
        )
        self.store.save(current)
        requires_geocoding = package.location_resolution_policy is not None
        for _ in range(permitted):
            if not self._has_budget_for_round(
                current, requires_geocoding=requires_geocoding
            ):
                return self._stop(
                    current,
                    CollectionRunState.BUDGET_EXHAUSTED,
                    "execution_budget_exhausted",
                )
            round_number = len(current.rounds) + 1
            targeted = self._targeted_gaps(current)
            objective = self._round_objective(current.discovery_objective, targeted)
            self._validate_spatial_objective(package, objective)
            round_task = current.task.model_copy(
                update={
                    "task_id": f"{current.task.task_id}-round-{round_number}",
                }
            )
            workflow_run_id = f"{current.collection_id}-round-{round_number}"
            before_usage = _acquisition_usage(provider)
            prior_probes = tuple(
                probe for item in current.rounds for probe in item.search_probes
            )
            prior_acquired_uris = tuple(
                uri for item in current.rounds for uri in item.acquired_source_uris
            )
            execution_budget = (
                ExecutionBudget(
                    max_reasoning_calls=(
                        current.budget.max_reasoning_calls - current.reasoning_calls
                    ),
                    max_tool_calls=current.budget.max_tool_calls - current.tool_calls,
                )
                if requires_geocoding
                else None
            )
            acquisition_error: AcquisitionError | None = None
            try:
                outcome = self.application.execute_discovery(
                    package,
                    round_task,
                    provider=provider,
                    objective=objective,
                    run_id=workflow_run_id,
                    approval=current.approval,
                    budget=execution_budget,
                    prior_probes=prior_probes,
                    prior_acquired_uris=prior_acquired_uris,
                    max_acquisition_requests=(
                        current.budget.max_acquisition_requests
                        - current.acquisition_requests
                    ),
                    max_acquisition_results=(
                        current.budget.max_acquisition_results
                        - current.acquisition_results
                    ),
                    max_acquisition_bytes=(
                        current.budget.max_acquisition_bytes - current.acquisition_bytes
                    ),
                )
                discovery = outcome.discovery
                execution = outcome.execution
            except DiscoveryNoSources as exc:
                discovery = exc.result
                execution = None
            except DiscoveryAcquisitionError as exc:
                discovery = exc.result
                execution = None
                acquisition_error = exc.cause
            except AcquisitionError as exc:
                current = _account_acquisition_failure(current, provider, before_usage)
                if package.search_probe_policy is not None:
                    return self._stop_acquisition_failure(current, exc)
                return self._stop(
                    current,
                    CollectionRunState.BUDGET_EXHAUSTED,
                    "acquisition_budget_or_provider_failure",
                    error=str(exc),
                )
            except (OSError, RuntimeError, TypeError, ValueError, sqlite3.Error) as exc:
                return self._stop(
                    _account_acquisition_failure(current, provider, before_usage),
                    CollectionRunState.FAILED,
                    "workflow_failure",
                    error=str(exc),
                )
            workflow = execution.workflow if execution is not None else None
            coverage_run_ids = tuple(
                item.workflow_run_id
                for item in current.rounds
                if item.workflow_run_id is not None
            )
            observation_ids = ()
            if workflow is not None:
                coverage_run_ids += (workflow_run_id,)
                observation_ids = tuple(
                    item.observation_id
                    for item in self.application.repository.list_observations(
                        workflow_run_id=workflow_run_id
                    )
                )
            report, has_new_evidence = self._coverage_for_run_ids(package, coverage_run_ids)
            collection_round = CollectionRound(
                round_number=round_number,
                workflow_run_id=workflow_run_id if workflow is not None else None,
                task_id=round_task.task_id,
                objective=objective,
                targeted_gap_ids=tuple(item.gap_id for item in targeted),
                queries=discovery.queries,
                search_probes=discovery.search_probes,
                acquired_source_uris=(
                    tuple(item.uri for item in discovery.selected)
                    if execution is not None
                    else ()
                ),
                artifact_ids=execution.artifact_ids if execution is not None else (),
                observation_ids=observation_ids,
                coverage_report=report,
                workflow_state=(
                    workflow.state if workflow is not None else WorkflowState.SKIPPED
                ),
                reasoning_calls=workflow.reasoning_calls if workflow is not None else 0,
                tool_calls=workflow.tool_calls if workflow is not None else 0,
                **_acquisition_delta(provider, before_usage),
            )
            no_new_information = workflow is None or not has_new_evidence
            continue_probing = no_new_information and discovery.has_untried_probes
            follow_up_objectives_used = current.follow_up_objectives_used
            next_gap_ids = current.next_gap_ids
            if not continue_probing:
                follow_up_objectives_used += len(targeted)
                next_gaps = self._select_follow_up_gaps(
                    report,
                    current.budget.max_follow_up_objectives - follow_up_objectives_used,
                )
                next_gap_ids = tuple(item.gap_id for item in next_gaps)
            updated = {
                "rounds": current.rounds + (collection_round,),
                "next_gap_ids": next_gap_ids,
                "follow_up_objectives_used": follow_up_objectives_used,
                "reasoning_calls": current.reasoning_calls
                + collection_round.reasoning_calls,
                "tool_calls": current.tool_calls + collection_round.tool_calls,
                "acquisition_requests": current.acquisition_requests
                + collection_round.acquisition_requests,
                "acquisition_results": current.acquisition_results
                + collection_round.acquisition_results,
                "acquisition_bytes": current.acquisition_bytes
                + collection_round.acquisition_bytes,
                "updated_at": _now(),
            }
            current = current.model_copy(update=updated)
            if acquisition_error is not None:
                return self._stop_acquisition_failure(current, acquisition_error)
            self.store.save(current)
            if (
                requires_geocoding
                and collection_round.workflow_state is WorkflowState.BUDGET_EXHAUSTED
            ):
                return self._stop(
                    current,
                    CollectionRunState.BUDGET_EXHAUSTED,
                    "execution_budget_exhausted",
                )
            if report.satisfied:
                return self._stop(
                    current,
                    CollectionRunState.COMPLETED,
                    "objective_satisfied",
                )
            if continue_probing:
                continue
            if no_new_information:
                return self._stop(
                    current,
                    CollectionRunState.NO_NEW_INFORMATION,
                    "no_new_information",
                )
            if not next_gap_ids:
                return self._stop(
                    current,
                    CollectionRunState.REQUIRES_HUMAN_INPUT,
                    "follow_up_objective_budget_exhausted",
                )
        if len(current.rounds) >= current.budget.max_rounds:
            return self._stop(
                current,
                CollectionRunState.BUDGET_EXHAUSTED,
                "maximum_rounds_reached",
            )
        paused = current.model_copy(
            update={
                "state": CollectionRunState.PARTIALLY_COMPLETED,
                "stop_reason": "round_limit_reached_for_call",
                "updated_at": _now(),
            }
        )
        self.store.save(paused)
        return paused

    def _has_budget_for_round(
        self, run: CollectionRun, *, requires_geocoding: bool
    ) -> bool:
        required_tool_calls = 1 if requires_geocoding else 0
        return (
            run.reasoning_calls < run.budget.max_reasoning_calls
            and run.tool_calls + required_tool_calls <= run.budget.max_tool_calls
            and run.acquisition_requests + 2 <= run.budget.max_acquisition_requests
            and run.acquisition_results < run.budget.max_acquisition_results
            and run.acquisition_bytes < run.budget.max_acquisition_bytes
        )

    def _targeted_gaps(self, run: CollectionRun) -> tuple[CoverageGap, ...]:
        if not run.rounds:
            return ()
        by_id = {
            item.gap_id: item for item in run.rounds[-1].coverage_report.gaps
        }
        return tuple(by_id[item] for item in run.next_gap_ids if item in by_id)

    @staticmethod
    def _select_follow_up_gaps(
        report: CoverageReport, remaining: int
    ) -> tuple[CoverageGap, ...]:
        if remaining <= 0:
            return ()
        selected = report.gaps[:remaining]
        spatial = next(
            (item for item in selected if item.spatial_target is not None), None
        )
        return (spatial,) if spatial is not None else selected

    @staticmethod
    def _round_objective(
        base: DiscoveryObjective, gaps: tuple[CoverageGap, ...]
    ) -> DiscoveryObjective:
        if not gaps:
            return base
        terms = list(base.terminology)
        for gap in gaps:
            for value in (gap.attribute_id, gap.entity_id):
                if value and value not in terms:
                    terms.append(value)
        required_attributes = list(base.required_attributes)
        for gap in gaps:
            if gap.attribute_id and gap.attribute_id not in required_attributes:
                required_attributes.append(gap.attribute_id)
        spatial_gap = next(
            (item.spatial_target for item in gaps if item.spatial_target is not None),
            None,
        )
        spatial_target = None
        geographic_constraints = list(base.geographic_constraints)
        if spatial_gap is not None:
            geographic_label = spatial_bounds_label(spatial_gap.bounds_wgs84)
            spatial_target = SpatialDiscoveryTarget(
                cell_id=spatial_gap.cell_id,
                centroid=spatial_gap.centroid,
                bounds_wgs84=spatial_gap.bounds_wgs84,
                required_attributes=tuple(required_attributes),
                geographic_label=geographic_label,
            )
            if geographic_label not in geographic_constraints:
                geographic_constraints.append(geographic_label)
        return base.model_copy(
            update={
                "scientific_need": " ".join(
                    item.follow_up_objective for item in gaps
                ),
                "terminology": tuple(terms),
                "required_attributes": tuple(required_attributes),
                "geographic_constraints": tuple(geographic_constraints),
                "spatial_target": spatial_target,
            }
        )

    def _coverage_for_run_ids(
        self, package: ProjectPackage, run_ids: tuple[str, ...]
    ) -> tuple[CoverageReport, bool]:
        objective = package.coverage_objective
        if objective is None:
            raise ValueError("collection package has no coverage objective")
        records: dict[str, CoverageRecord] = {}
        has_new_evidence = False
        for run_id in run_ids:
            spatial_statuses = {
                item.target_id: SpatialStatus(item.decision["status"])
                for item in self.application.repository.list_resolutions(
                    workflow_run_id=run_id
                )
                if item.resolution_type == "spatial"
                and item.decision.get("status") is not None
            }
            superseded = set(
                self.application.repository.entity_normalization_input_ids(
                    workflow_run_id=run_id
                )
            )
            for observation in self.application.repository.list_observations(
                workflow_run_id=run_id
            ):
                if observation.observation_id in superseded:
                    continue
                validations = self.application.repository.validations_for(
                    observation.observation_id
                )
                disposition = validations[-1].scientific_outcome if validations else ""
                artifacts = {}
                fragment_fingerprints = set()
                for fragment_id in observation.evidence_fragment_ids:
                    fragment = self.application.repository.get_fragment(fragment_id)
                    artifact = artifacts.get(fragment.artifact_id)
                    if artifact is None:
                        artifact = self.application.repository.get_artifact(fragment.artifact_id)
                        artifacts[fragment.artifact_id] = artifact
                    fragment_fingerprints.add((
                        artifact.content_hash,
                        hashlib.sha256(fragment.content.encode("utf-8")).hexdigest(),
                        fragment.location.model_dump_json(),
                    ))
                signature = package_content_digest(
                    {
                        "observation": observation.model_dump(mode="json", include={
                            "entity_id", "attribute_id", "value", "unit", "geographic_context",
                            "temporal_context", "scientific_context", "uncertainty", "missing_reason",
                        }),
                        "evidence": sorted(fragment_fingerprints),
                    }
                )
                if (previous := records.get(signature)) is not None:
                    source_hashes = dict(zip(
                        previous.source_ids, previous.source_content_hashes, strict=True,
                    ))
                    source_hashes.update(
                        (item.artifact_id, item.content_hash) for item in artifacts.values()
                    )
                    records[signature] = previous.model_copy(update={
                        "source_ids": tuple(source_hashes),
                        "source_content_hashes": tuple(source_hashes.values()),
                    })
                    continue
                if run_id == run_ids[-1]:
                    has_new_evidence = True
                derivation = self.application.repository.derivation_for_output(
                    observation.observation_id
                )
                derivation_attributes = ()
                if derivation is not None:
                    derivation_attributes = tuple(
                        self.application.repository.get_observation(identifier).attribute_id
                        for identifier in derivation.input_observation_ids
                    )
                records[signature] = CoverageRecord(
                    observation_id=observation.observation_id,
                    entity_id=observation.entity_id,
                    attribute_id=observation.attribute_id,
                    evidence_fragment_ids=observation.evidence_fragment_ids,
                    source_ids=tuple(artifacts),
                    source_family_ids=tuple(
                        item.publisher or item.source_uri.split(":", 1)[0]
                        for item in artifacts.values()
                    ),
                    source_content_hashes=tuple(
                        item.content_hash for item in artifacts.values()
                    ),
                    geographic_unit=_context_value(
                        observation.geographic_context,
                        "geographic_unit",
                        "region",
                    ),
                    temporal_period=_context_value(
                        observation.temporal_context,
                        "temporal_period",
                        "period",
                        "date",
                    ),
                    review_status=self.application.review.status(
                        observation.observation_id
                    ).value,
                    supported=disposition == ValidationDisposition.SUPPORTED_DRAFT.value,
                    conflicting=disposition == ValidationDisposition.CONFLICTING_EVIDENCE.value,
                    derivation_input_attributes=derivation_attributes,
                    coordinate=_coordinate(observation.geographic_context),
                    spatial_resolution_status=spatial_statuses.get(observation.observation_id),
                )
        return CoverageService().assess(objective, tuple(records.values())), has_new_evidence

    def _stop(
        self,
        run: CollectionRun,
        state: CollectionRunState,
        reason: str,
        *,
        error: str | None = None,
    ) -> CollectionRun:
        stopped = run.model_copy(
            update={
                "state": state,
                "stop_reason": reason,
                "error": error,
                "updated_at": _now(),
            }
        )
        self.store.save(stopped)
        return stopped

    def _stop_acquisition_failure(
        self, run: CollectionRun, error: AcquisitionError
    ) -> CollectionRun:
        if isinstance(error, AcquisitionBudgetExceeded):
            return self._stop(
                run,
                CollectionRunState.BUDGET_EXHAUSTED,
                "acquisition_budget_exhausted",
                error=str(error),
            )
        return self._stop(
            run,
            CollectionRunState.FAILED,
            "acquisition_provider_failure",
            error=str(error),
        )


def _acquisition_usage(provider: AcquisitionProvider) -> dict[str, int]:
    return {
        "acquisition_requests": provider.budget.requests,
        "acquisition_results": provider.budget.results,
        "acquisition_bytes": provider.budget.bytes,
    }


def _acquisition_delta(
    provider: AcquisitionProvider, before: dict[str, int],
) -> dict[str, int]:
    return {name: value - before[name] for name, value in _acquisition_usage(provider).items()}


def _account_acquisition_failure(
    run: CollectionRun, provider: AcquisitionProvider, before: dict[str, int],
) -> CollectionRun:
    incurred = _acquisition_delta(provider, before)
    return run.model_copy(
        update={name: getattr(run, name) + value for name, value in incurred.items()}
    )


def _context_value(context: dict[str, object], *keys: str) -> str | None:
    for key in keys:
        value = context.get(key)
        if value is not None:
            return str(value)
    return None


def _coordinate(context: dict[str, object]) -> Coordinate | None:
    latitude = _as_float(context.get("latitude"))
    longitude = _as_float(context.get("longitude"))
    uncertainty = _as_float(context.get("uncertainty_radius_m"))
    if latitude is None or longitude is None:
        return None
    try:
        return Coordinate(
            latitude=latitude,
            longitude=longitude,
            uncertainty_radius_m=uncertainty,
        )
    except ValueError:
        return None


def _as_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


__all__ = ["CollectionCoordinator"]

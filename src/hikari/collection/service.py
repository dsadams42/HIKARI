"""Application-owned repeated discovery, execution, coverage, and follow-up."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from hikari.acquisition.base import (
    AcquisitionBudgetExceeded,
    AcquisitionError,
    AcquisitionProvider,
)
from hikari.acquisition.models import PublicRetrievalIntent
from hikari.application.services import ResearchApplication
from hikari.backends.base import ReasoningBackend
from hikari.collection.models import (
    FINALIZABLE_COLLECTION_STATES,
    TERMINAL_COLLECTION_STATES,
    CollectionBudget,
    CollectionRound,
    CollectionRun,
    CollectionRunState,
    CollectionStrategy,
    OperationalAction,
    OperationalDecision,
    ReviewedPilotPlan,
    RowQuotaProgress,
)
from hikari.collection.pilot import assess_pilot_runs, reviewed_pilot_coverage
from hikari.collection.planning import PlanningObservation, plan_follow_up
from hikari.collection.search_table import SearchTable, build_search_table, public_search_text, target_table_gap
from hikari.collection.store import CollectionStore
from hikari.collection.working_state import WorkingObservationSet
from hikari.compiler.artifact_composition import OBSERVATION_HANDOFF
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import ExecutionBudget
from hikari.coverage.models import CoverageGap, CoverageGapKind, CoverageObjective, CoverageRecord, CoverageReport
from hikari.coverage.pilot import PilotCountingUnit
from hikari.coverage.service import CoverageService
from hikari.coverage.spatial import SpatialCoveragePlanner
from hikari.demonstrations.coverage import scope_errors
from hikari.discovery.service import (
    DerivationComponentNeed,
    DiscoveryAcquisitionError,
    DiscoveryNoSources,
    DiscoveryObjective,
    DiscoveryResult,
    EntityDiscoveryTarget,
    ScientificDiscoveryService,
    SpatialDiscoveryTarget,
    spatial_bounds_label,
)
from hikari.projects.loader import package_content_digest, package_document
from hikari.projects.models import ProjectPackage
from hikari.resolution.models import Coordinate, SpatialStatus
from hikari.transformations.formula_models import non_acquirable_formula_fields
from hikari.validation.models import ValidationDisposition
from hikari.workflow.models import WorkflowState
from hikari.workflow.scientific_artifacts import ArtifactScope

if TYPE_CHECKING:
    from hikari.application.artifact_runs import ArtifactResource


class CollectionCoordinator:
    """Coordinate bounded rounds while ordinary HIKARI workflows own science."""

    def __init__(
        self,
        application: ResearchApplication,
        *,
        store: CollectionStore | None = None,
        planning_backend: ReasoningBackend | None = None,
    ) -> None:
        self.application = application
        self.store = store or CollectionStore(application.database)
        self.planning_backend = planning_backend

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
        strategy: CollectionStrategy = CollectionStrategy.DETERMINISTIC,
        table_as_search: bool = False,
        row_quota: int | None = None,
        reviewed_pilot: ReviewedPilotPlan | None = None,
        artifact_resources: dict[str, ArtifactResource] | None = None,
    ) -> CollectionRun:
        if errors := scope_errors(package.extensions, task.parameters):
            raise ValueError(" ".join(errors))
        if package.regional_discovery_policy is not None:
            objective = package.regional_discovery_policy.apply(task.parameters, objective)
        coverage = (reviewed_pilot_coverage(package, task.parameters, reviewed_pilot.counting_unit)
                    if reviewed_pilot is not None else package.coverage_for_task(task.parameters))
        if coverage is None:
            raise ValueError("repeated collection requires a project coverage objective")
        if objective.reviewed_entity_labels and objective.reviewed_entity_labels.keys() != set(coverage.required_entities):
            raise ValueError("Reviewed entity search labels must match the approved coverage roster.")
        for label in objective.reviewed_entity_labels.values():
            if not public_search_text(label):
                raise ValueError("Use a reviewed public entity name for search targeting.")
            PublicRetrievalIntent(objective="Locate a reviewed entity.", target_entity=label)
        if policy := package.collection_policy:
            if not 2 <= budget.max_rounds <= policy.max_rounds or budget.max_acquisition_requests > policy.max_requests:
                raise ValueError("Use the reviewed complete-row collection round and request limits.")
            if reviewed_pilot is not None:
                if reviewed_pilot.counting_unit is not PilotCountingUnit.ENTITY or row_quota not in (None, reviewed_pilot.target):
                    raise ValueError("The reviewed pilot target must count complete rows.")
                row_quota = reviewed_pilot.target
            if row_quota is None:
                raise ValueError("The complete-row collection policy requires a task-level row target.")
            table_as_search = True
            if policy.completion_rules:
                initial_fields = coverage.required_attributes or coverage.entity_evidence_alternatives[0]
                objective = objective.model_copy(update={"required_attributes": initial_fields})
        if row_quota is not None and not table_as_search:
            raise ValueError("A complete-row quota requires Table-as-Search.")
        if table_as_search and not (coverage.required_attributes or coverage.entity_evidence_alternatives):
            raise ValueError("Table-as-Search requires approved coverage fields or evidence alternatives.")
        if table_as_search and objective.entity_target is not None:
            raise ValueError("Table-as-Search derives follow-up targets from recorded evidence.")
        if strategy is CollectionStrategy.REASONING_ASSISTED and self.planning_backend is None:
            raise ValueError("Reasoning-assisted collection requires an explicitly configured planning backend.")
        self._validate_location_provider(package)
        self._validate_spatial_objective(package, objective)
        if reviewed_pilot and ((table_as_search and package.collection_policy is None)
                               or strategy is not CollectionStrategy.DETERMINISTIC):
            raise ValueError("Use the reviewed pilot's counting and discovery controls.")
        self._require_evidence_route(package, approval, provider, budget, reviewed_pilot)
        content = package_document(package)
        digest = package_content_digest(content)
        requires_review = self.application.lifecycle_registry is not None and OBSERVATION_HANDOFF in package.extensions
        collection_route = provider.evidence_route if requires_review or provider.evidence_route == "codex-web-direct-http" else None
        review_digest = None
        if requires_review:
            review_digest = self.application.authorize_collection(
                package, approval, digest, task=task, evidence_route=collection_route,
            )
        supplied = artifact_resources or {}
        artifacts = self.application.artifact_workflows
        reference_types = artifacts.require_reference_resources(package, supplied)
        run = CollectionRun(
            collection_id=collection_id,
            project_id=package.project_id,
            package_digest=digest,
            package_content=content,
            task=task,
            discovery_objective=objective,
            approval=approval,
            budget=budget,
            reviewed_pilot=reviewed_pilot,
            strategy=strategy,
            table_as_search=table_as_search,
            row_quota=row_quota,
            table_search_evidence_route=provider.evidence_route if table_as_search else None,
            collection_evidence_route=collection_route,
            collection_review_digest=review_digest,
        )
        with self.store.exclusive(run.collection_id):
            if supplied:
                self.application._authorize_package(package, approval)
                try:
                    self.store.get(run.collection_id)
                except KeyError:
                    pass
                else:
                    raise ValueError(f"collection run already exists: {run.collection_id}")
                scope = ArtifactScope(project_id=run.project_id, package_digest=run.package_digest,
                                      task_id=run.task.task_id, run_id=f"{run.collection_id}-artifacts")
                run = run.model_copy(update={
                    "reference_artifact_ids": artifacts.stage_reference_resources(scope, reference_types, supplied),
                })
            self.store.create(run)
            return self._finalize(self._advance(run, package, provider, max_rounds_per_call))

    def resume(
        self,
        collection_id: str,
        *,
        provider: AcquisitionProvider | None = None,
        max_rounds_per_call: int | None = None,
    ) -> CollectionRun:
        run = self.store.get(collection_id)
        with self.store.exclusive(run.collection_id):
            run = self.store.get(run.collection_id)
            if run.state in TERMINAL_COLLECTION_STATES:
                return self._finalize(run)
            if provider is None:
                raise ValueError("An active collection needs its authorized acquisition provider to resume discovery.")
            if provider.evidence_route == "codex-web-direct-http" and run.collection_evidence_route is None:
                raise ValueError("Start a new collection to select the publisher-byte acquisition route.")
            if run.collection_evidence_route is not None and provider.evidence_route is None:
                raise ValueError("Resume collection with its original acquisition route.")
            if run.table_as_search and run.table_search_evidence_route != provider.evidence_route:
                raise ValueError("Resume Table-as-Search with the original evidence route.")
            package = ProjectPackage.model_validate(run.package_content)
            if run.collection_evidence_route is not None or OBSERVATION_HANDOFF in package.extensions:
                self.application.authorize_saved_collection(package, run, evidence_route=provider.evidence_route)
            self._validate_location_provider(package)
            self._validate_spatial_objective(package, run.discovery_objective)
            self._require_evidence_route(package, run.approval, provider, run.budget, run.reviewed_pilot)
            return self._finalize(self._advance(run, package, provider, max_rounds_per_call))

    def _finalize(self, run: CollectionRun) -> CollectionRun:
        if (run.state not in FINALIZABLE_COLLECTION_STATES
                or OBSERVATION_HANDOFF not in run.package_content.get("extensions", {})
                or not run.rounds or not any(item.workflow_run_id for item in run.rounds)):
            return run
        if run.artifact_run_id is not None:
            existing = self.application.workflow_store.get_run(run.artifact_run_id)
            if existing.state not in {
                WorkflowState.PENDING, WorkflowState.RUNNING, WorkflowState.PARTIALLY_COMPLETED,
                WorkflowState.RETRYABLE_FAILURE,
            }:
                return run
        artifact_run_id = run.artifact_run_id
        try:
            workflow = self.application.artifact_workflows._finalize_collection(run.collection_id)
            artifact_run_id = workflow.run_id
            error = workflow.error
        except (KeyError, OSError, ValueError, sqlite3.Error) as exc:
            error = str(exc)
        if (artifact_run_id, error) == (run.artifact_run_id, run.artifact_finalization_error):
            return run
        updated = run.model_copy(update={
            "artifact_run_id": artifact_run_id, "artifact_finalization_error": error, "updated_at": _now(),
        })
        self.store.save(updated)
        return updated

    def _require_evidence_route(
        self, package: ProjectPackage, approval: ExecutionApproval, provider: AcquisitionProvider,
        budget: CollectionBudget, pilot: ReviewedPilotPlan | None,
    ) -> None:
        if pilot is not None:
            from hikari.initialization.workflow_feasibility import review_candidate_workflow

            review = review_candidate_workflow(package)
            if (approval is not ExecutionApproval.EXPERIMENTAL or not review or review["blockers"]
                    or review["digest"] != pilot.workflow_review_digest or provider.evidence_route != pilot.evidence_route
                    or {"live": "codex-web", "replay": "replay"}.get(review["evidence_mode"]) != pilot.evidence_route
                    or budget.max_rounds > 4 or budget.max_acquisition_requests > 10
                    or budget.max_acquisition_results > 20 or budget.max_acquisition_bytes > 2_000_000
                    or budget.max_follow_up_objectives > 4 or budget.max_reasoning_calls > 12 or budget.max_tool_calls):
                raise ValueError("The pilot must match its reviewed workflow, evidence route, and bounded budgets.")
        self.application.require_evidence_route(
            package, approval, provider.evidence_route, max_rounds=budget.max_rounds,
            allow_live_pilot=pilot is not None, reviewed_pilot_collection=pilot is not None,
        )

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
        if (run.rounds and run.rounds[-1].coverage_report.satisfied
                and run.rounds[-1].workflow_state in {
                    WorkflowState.COMPLETED, WorkflowState.REQUIRES_HUMAN_INPUT, WorkflowState.SKIPPED,
                }
                and (run.row_quota_progress is None or not run.row_quota_progress.shortfall)):
            self.application.authorize_saved_collection(package, run, evidence_route=provider.evidence_route)
            return self._stop_completed(run)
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
        coverage = (reviewed_pilot_coverage(package, run.task.parameters, run.reviewed_pilot.counting_unit)
                    if run.reviewed_pilot is not None else package.coverage_for_task(run.task.parameters))
        if coverage is None:
            raise ValueError("collection package has no coverage objective")
        self.store.save(current)
        requires_geocoding = package.location_resolution_policy is not None
        protected_fields = non_acquirable_formula_fields(package.scientific_formulas, package.formula_bindings)
        for _ in range(permitted):
            round_number = len(current.rounds) + 1
            pending, retained_discovery = self.store.acquisition_checkpoint(current.collection_id, round_number)
            spent = _with_acquisition_usage(current, pending)
            try:
                self.application.authorize_saved_collection(package, current, evidence_route=provider.evidence_route)
            except (KeyError, ValueError) as exc:
                return self._stop(spent, CollectionRunState.FAILED, "package_authorization_changed", error=str(exc))
            workflow_run_id = f"{current.collection_id}-round-{round_number}"
            archived_round = self.application.has_workflow_artifacts(workflow_run_id)
            if archived_round and retained_discovery is None:
                return self._stop(spent, CollectionRunState.FAILED, "workflow_identity_collision")
            selected_gaps = self._targeted_gaps(current)
            targeted = self._acquisition_gaps(selected_gaps, protected_fields)
            if selected_gaps and not targeted and retained_discovery is None:
                return self._stop(spent, CollectionRunState.REQUIRES_HUMAN_INPUT, "non_acquirable_scientific_requirements")
            objective = self._collection_objective(current, targeted)
            reacquisition = (
                self._reacquisition(current, targeted, objective, provider)
                if retained_discovery is None else None
            )
            staged = {}
            required_requests = 1 if reacquisition is not None else 2
            if retained_discovery is not None and not archived_round:
                try:
                    staged = self.store.staged_retrievals(current.collection_id, round_number)
                except ValueError as exc:
                    return self._stop(spent, CollectionRunState.FAILED, "staged_evidence_invalid", error=str(exc))
                missing = sum(source.uri not in staged for source in retained_discovery.selected)
                available_requests = current.budget.max_acquisition_requests - spent.acquisition_requests
                if staged and (missing > available_requests or spent.acquisition_bytes >= current.budget.max_acquisition_bytes):
                    retained_discovery = retained_discovery.model_copy(update={
                        "selected": tuple(source for source in retained_discovery.selected if source.uri in staged),
                    })
                    missing = 0
                required_requests = min(missing, 1)
            if not archived_round and not self._has_budget_for_round(
                spent, requires_geocoding=requires_geocoding, required_requests=required_requests,
                needs_search=retained_discovery is None and reacquisition is None,
            ):
                return self._stop(
                    spent,
                    CollectionRunState.BUDGET_EXHAUSTED,
                    "execution_budget_exhausted",
                )
            if retained_discovery is not None:
                objective = retained_discovery.objective
            else:
                current, decision = self._operational_decision(current, targeted, objective)
                if decision is not None and decision.action is OperationalAction.SEARCH:
                    targeted = tuple(gap for gap in targeted if gap.gap_id == decision.gap_id)
                    objective = self._collection_objective(current, targeted)
                    search_terms = tuple(term for term in decision.search_terms if term not in protected_fields)
                    objective = objective.model_copy(update={
                        "terminology": tuple(dict.fromkeys((*objective.terminology, *search_terms))),
                    })
                    reacquisition = self._reacquisition(current, targeted, objective, provider)
                    if reacquisition is None and required_requests == 1 and not self._has_budget_for_round(
                        _with_acquisition_usage(current, pending), requires_geocoding=requires_geocoding,
                        required_requests=2, needs_search=True,
                    ):
                        return self._stop(
                            _with_acquisition_usage(current, pending),
                            CollectionRunState.BUDGET_EXHAUSTED,
                            "execution_budget_exhausted",
                        )
                elif decision is not None and decision.action is not None:
                    state = (
                        CollectionRunState.REQUIRES_HUMAN_INPUT
                        if decision.action in {OperationalAction.REQUEST_CLARIFICATION, OperationalAction.RECOMMEND_ABSTENTION}
                        else CollectionRunState.NO_NEW_INFORMATION
                    )
                    return self._stop(_with_acquisition_usage(current, pending), state, f"planner_{decision.action.value}")
            self._validate_spatial_objective(package, objective)
            round_task = current.task.model_copy(
                update={
                    "task_id": f"{current.task.task_id}-round-{round_number}",
                }
            )
            prior_probes = tuple(
                probe for item in current.rounds for probe in item.search_probes
            )
            prior_acquired_uris = tuple(
                uri for item in current.rounds for uri in item.acquired_source_uris
            )
            execution_budget = ExecutionBudget(
                max_reasoning_calls=current.budget.max_reasoning_calls - current.reasoning_calls,
                max_tool_calls=current.budget.max_tool_calls - current.tool_calls,
            )
            acquisition_error: AcquisitionError | None = None
            workflow = None
            artifact_ids = ()
            try:
                if reacquisition is not None:
                    self.store.record_discovery(current.collection_id, round_number, reacquisition)
                    retained_discovery = reacquisition
                    objective = reacquisition.objective
                if archived_round:
                    assert retained_discovery is not None
                    discovery = retained_discovery
                    objective = discovery.objective
                    workflow = self.application.resume_discovery_round(
                        workflow_run_id, package, round_task, collection_id=current.collection_id, approval=current.approval,
                        budget=execution_budget,
                    )
                    artifact_ids = self.application.workflow_artifact_ids(workflow_run_id)
                else:
                    outcome = self.application.execute_discovery(
                        package,
                        round_task,
                        provider=provider,
                        objective=objective,
                        run_id=workflow_run_id,
                        approval=current.approval,
                        _collection_id=current.collection_id,
                        budget=execution_budget,
                        prior_probes=prior_probes,
                        prior_acquired_uris=prior_acquired_uris,
                        max_acquisition_requests=current.budget.max_acquisition_requests - spent.acquisition_requests,
                        max_acquisition_results=current.budget.max_acquisition_results - spent.acquisition_results,
                        max_acquisition_bytes=current.budget.max_acquisition_bytes - spent.acquisition_bytes,
                        on_acquisition_usage=lambda metric, count: self.store.debit_acquisition(
                            current.collection_id, round_number, metric, count,
                        ),
                        on_discovered=lambda result: self.store.record_discovery(
                            current.collection_id, round_number, result,
                        ),
                        on_retrieved=lambda uri, artifact: self.store.stage_retrieval(
                            current.collection_id, round_number, uri, artifact,
                        ),
                        retained_discovery=retained_discovery,
                        staged_retrievals=staged,
                        allow_live_pilot=current.reviewed_pilot is not None,
                        avoid_repeat_discovery=(current.reviewed_pilot is not None
                                                or bool(current.discovery_objective.reviewed_entity_labels)),
                    )
                    discovery = outcome.discovery
                    workflow = outcome.execution.workflow
                    artifact_ids = outcome.execution.artifact_ids
            except DiscoveryNoSources as exc:
                discovery = exc.result
            except DiscoveryAcquisitionError as exc:
                discovery = exc.result
                acquisition_error = exc.cause
            except AcquisitionError as exc:
                incurred, _ = self.store.acquisition_checkpoint(current.collection_id, round_number)
                return self._stop_acquisition_failure(_with_acquisition_usage(current, incurred), exc)
            except (OSError, RuntimeError, TypeError, ValueError, sqlite3.Error) as exc:
                incurred, _ = self.store.acquisition_checkpoint(current.collection_id, round_number)
                return self._stop(
                    _with_acquisition_usage(current, incurred),
                    CollectionRunState.FAILED,
                    "workflow_failure",
                    error=str(exc),
                )
            incurred, _ = self.store.acquisition_checkpoint(current.collection_id, round_number)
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
                        workflow_run_id=workflow_run_id, package_digest=current.package_digest,
                    )
                )
            working = WorkingObservationSet(
                self.application.repository, self.application.review,
                prior_run_ids=coverage_run_ids, package_digest=current.package_digest,
            )
            working.persist_revalidation()
            working_state = working.snapshot()
            if workflow is not None:
                for operation_id in ("coverage-assessment", "scientific-validation",
                                     "evidence-synthesis", "deterministic-transformation"):
                    operation = workflow.operations.get(operation_id)
                    if operation is not None and operation.output is not None:
                        working_state = working_state.model_copy(update={
                            "rule_abstentions": tuple(operation.output.get("rule_abstentions", ())),
                            "rule_diagnostics": tuple(operation.output.get("rule_diagnostics", ())),
                        })
                        break
            prior_table = current.rounds[-1].search_table if current.rounds else None
            attempted = {(row.entity_id, cell.attribute_id) for row in prior_table.rows
                         for cell in row.cells if cell.searched} if prior_table is not None else set()
            if current.table_as_search and discovery.queries:
                attempted.update((gap.entity_id, attribute) for gap in targeted if gap.entity_id is not None
                                 for attribute in gap.missing_attribute_ids or ((gap.attribute_id,) if gap.attribute_id else ()))
            report, has_new_evidence, search_table = self._coverage_for_run_ids(
                package, coverage, coverage_run_ids, excluded_ids=set(working_state.revalidation_required_ids),
                working=working if current.table_as_search else None, attempted=frozenset(attempted),
                row_quota=current.row_quota,
            )
            report, pilot_count = self._apply_reviewed_pilot(
                current, package, coverage, coverage_run_ids, report, set(working_state.revalidation_required_ids),
            )
            table_progress = search_table is not None and search_table.advanced(prior_table, coverage)
            retrieved = self.store.staged_retrievals(current.collection_id, round_number) if workflow is not None else {}
            acquired_uris = tuple(source.uri for source in discovery.selected if source.uri in retrieved)
            collection_round = CollectionRound(
                round_number=round_number,
                workflow_run_id=workflow_run_id if workflow is not None else None,
                task_id=round_task.task_id,
                objective=objective,
                targeted_gap_ids=tuple(item.gap_id for item in targeted),
                queries=discovery.queries,
                search_probes=discovery.search_probes,
                terminology_suggestions=discovery.terminology_suggestions,
                acquired_source_uris=acquired_uris,
                reacquired_source_uris=acquired_uris if discovery.targeted_reacquisition else (),
                artifact_ids=artifact_ids,
                observation_ids=observation_ids,
                coverage_report=report,
                working_state=working_state,
                search_table=search_table,
                table_progress=table_progress,
                pilot_count=pilot_count,
                workflow_state=(
                    workflow.state if workflow is not None else WorkflowState.SKIPPED
                ),
                reasoning_calls=workflow.reasoning_calls if workflow is not None else 0,
                tool_calls=workflow.tool_calls if workflow is not None else 0,
                **incurred,
            )
            no_new_information = workflow is None or not has_new_evidence
            if current.table_as_search:
                no_new_information = not table_progress
            eligible_gaps = self._acquisition_gaps(report.gaps, protected_fields)
            has_protected_gaps_only = bool(report.gaps) and not eligible_gaps
            continue_probing = no_new_information and discovery.has_untried_probes and not has_protected_gaps_only
            stalled = set(current.stalled_table_gap_ids)
            follow_up_objectives_used = current.follow_up_objectives_used
            next_gap_ids = current.next_gap_ids
            remaining = current.budget.max_follow_up_objectives - follow_up_objectives_used
            searchable_gaps = ()
            if not continue_probing:
                follow_up_objectives_used += len(targeted)
                remaining = current.budget.max_follow_up_objectives - follow_up_objectives_used
                acquisition_report = report.model_copy(update={"gaps": eligible_gaps})
                if search_table is not None:
                    if no_new_information:
                        stalled.update(gap.gap_id for gap in targeted)
                        if not current.rounds and not search_table.rows:
                            stalled.update(gap.gap_id for gap in search_table.gaps())
                    else:
                        stalled.clear()
                    searchable_gaps = self._select_table_gaps(search_table, acquisition_report, stalled)
                    next_gaps = searchable_gaps[:1] if remaining > 0 else ()
                else:
                    next_gaps = self._select_follow_up_gaps(
                        acquisition_report, remaining, base=current.discovery_objective,
                        rounds=(*current.rounds, collection_round),
                    )
                next_gap_ids = tuple(item.gap_id for item in next_gaps)
            updated = {
                "rounds": current.rounds + (collection_round,),
                "next_gap_ids": next_gap_ids,
                "stalled_table_gap_ids": tuple(sorted(stalled)),
                "follow_up_objectives_used": follow_up_objectives_used,
                "reasoning_calls": current.reasoning_calls
                + collection_round.reasoning_calls,
                "tool_calls": current.tool_calls + collection_round.tool_calls,
                **{metric: getattr(current, metric) + value for metric, value in incurred.items()},
                "updated_at": _now(),
            }
            current = current.model_copy(update=updated)
            if acquisition_error is not None:
                return self._stop_acquisition_failure(current, acquisition_error)
            self.store.save(current)
            if collection_round.workflow_state is WorkflowState.BUDGET_EXHAUSTED:
                return self._stop(
                    current,
                    CollectionRunState.BUDGET_EXHAUSTED,
                    "execution_budget_exhausted",
                )
            failure = next((record for record in workflow.operations.values()
                            if record.state is WorkflowState.TERMINAL_FAILURE), None) if workflow is not None else None
            if failure is not None:
                return self._stop(current, CollectionRunState.FAILED, "workflow_failure", error=failure.error)
            quota = current.row_quota_progress
            fixed_entities = set(coverage.required_entities)
            if quota is not None and quota.shortfall and fixed_entities and quota.complete_rows == len(fixed_entities):
                return self._stop(current, CollectionRunState.NO_NEW_INFORMATION, "row_quota_scope_exhausted")
            if report.satisfied:
                return self._stop_completed(current)
            if has_protected_gaps_only:
                return self._stop(current, CollectionRunState.REQUIRES_HUMAN_INPUT, "non_acquirable_scientific_requirements")
            if continue_probing:
                continue
            if search_table is not None and next_gap_ids:
                continue
            if current.discovery_objective.reviewed_entity_labels and next_gap_ids:
                continue
            if search_table is not None and searchable_gaps and remaining <= 0:
                return self._stop(current, CollectionRunState.BUDGET_EXHAUSTED, "follow_up_objective_budget_exhausted")
            if no_new_information:
                return self._stop(
                    current,
                    CollectionRunState.NO_NEW_INFORMATION,
                    "row_quota_search_exhausted" if quota is not None and quota.shortfall
                    else "no_table_progress" if search_table is not None else "no_new_information",
                )
            if not next_gap_ids:
                if search_table is not None and remaining > 0:
                    return self._stop(current, CollectionRunState.REQUIRES_HUMAN_INPUT, "table_identity_unresolved")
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
        self, run: CollectionRun, *, requires_geocoding: bool,
        required_requests: int, needs_search: bool,
    ) -> bool:
        required_tool_calls = 1 if requires_geocoding else 0
        return (
            run.reasoning_calls < run.budget.max_reasoning_calls
            and run.tool_calls + required_tool_calls <= run.budget.max_tool_calls
            and run.acquisition_requests + required_requests <= run.budget.max_acquisition_requests
            and (not needs_search or run.acquisition_results < run.budget.max_acquisition_results)
            and (required_requests == 0 or run.acquisition_bytes < run.budget.max_acquisition_bytes)
        )

    def _targeted_gaps(self, run: CollectionRun) -> tuple[CoverageGap, ...]:
        if not run.rounds:
            return ()
        by_id = {
            item.gap_id: item for item in run.rounds[-1].coverage_report.gaps
        }
        return tuple(by_id[item] for item in run.next_gap_ids if item in by_id)

    @staticmethod
    def _acquisition_gaps(
        gaps: tuple[CoverageGap, ...], protected_fields: frozenset[str],
    ) -> tuple[CoverageGap, ...]:
        if not protected_fields:
            return gaps
        eligible = []
        for gap in gaps:
            if gap.missing_attribute_ids:
                operands = tuple(field for field in gap.missing_attribute_ids if field not in protected_fields)
                if not operands:
                    continue
                if operands != gap.missing_attribute_ids:
                    gap = gap.model_copy(update={
                        "missing_attribute_ids": operands,
                        "target": ", ".join(operands),
                        "description": "Missing source-backed derivation components " + ", ".join(operands) + ".",
                        "follow_up_objective": "Acquire scientific evidence for " + ", ".join(operands) + ".",
                    })
            elif gap.attribute_id in protected_fields:
                continue
            eligible.append(gap)
        return tuple(eligible)

    def _reacquisition(
        self, run: CollectionRun, gaps: tuple[CoverageGap, ...],
        objective: DiscoveryObjective, provider: AcquisitionProvider,
    ) -> DiscoveryResult | None:
        intent = objective.public_retrieval_intent
        if (not run.rounds or not gaps or intent is None or not provider.supports_targeted_retrieval
                or objective.expand_entity_discovery):
            return None
        attribute_gaps = {
            CoverageGapKind.MISSING_ENTITY_ATTRIBUTE, CoverageGapKind.MISSING_ENTITY_EVIDENCE,
            CoverageGapKind.INSUFFICIENT_EVIDENCE, CoverageGapKind.MISSING_DERIVATION_COMPONENT,
        }
        missing = {
            field for gap in gaps if gap.kind in attribute_gaps
            for field in (gap.missing_attribute_ids or (gap.attribute_id,))
        }
        targets = tuple(field for field in intent.required_attributes if field in missing)
        if not targets:
            return None
        last = run.rounds[-1]
        target = objective.entity_target
        relevant_artifacts = None
        if target is not None:
            relevant_artifacts = {
                self.application.repository.get_fragment(fragment).artifact_id
                for identifier in last.observation_ids
                if (observation := self.application.repository.get_observation(identifier)).entity_id == target.entity_id
                for fragment in observation.evidence_fragment_ids
            }
        already_revisited = {uri for item in run.rounds for uri in item.reacquired_source_uris}
        for identifier in last.artifact_ids:
            if relevant_artifacts is not None and identifier not in relevant_artifacts:
                continue
            artifact = self.application.repository.get_artifact(identifier)
            if artifact.source_uri in last.acquired_source_uris and artifact.source_uri not in already_revisited:
                return ScientificDiscoveryService(provider).targeted_reacquisition(
                    objective, artifact.source_uri, targets, publisher=artifact.publisher or "unknown",
                )
        return None

    def _collection_objective(self, run: CollectionRun, gaps: tuple[CoverageGap, ...]) -> DiscoveryObjective:
        base = run.discovery_objective
        if not run.rounds and base.initial_terminology:
            return base.model_copy(update={"terminology": base.initial_terminology})
        known = self._component_context(run, gaps)
        objective = self._round_objective(base, gaps, known_context=known)
        quota_kinds = {CoverageGapKind.INSUFFICIENT_COMPLETE_ROWS}
        if run.reviewed_pilot:
            quota_kinds.add(CoverageGapKind.INSUFFICIENT_SUPPORTED_OBSERVATIONS)
        if gaps and gaps[0].kind in quota_kinds:
            objective = objective.model_copy(update={"expand_entity_discovery": True, "entity_target": None})
            return self._redirect_retrieval_intent(objective, None)
        table = run.rounds[-1].search_table if run.rounds else None
        gap = gaps[0] if gaps else None
        if gap is None or gap.entity_id is None:
            return objective
        label = base.reviewed_entity_labels.get(gap.entity_id)
        if table is None:
            if label is None:
                return objective
            attrs = gap.missing_attribute_ids or ((gap.attribute_id,) if gap.attribute_id else ())
            objective = objective.model_copy(update={
                "entity_target": EntityDiscoveryTarget(entity_id=gap.entity_id, label=label),
                "terminology": tuple(dict.fromkeys((*base.terminology, *(field.replace("_", " ") for field in attrs)))),
                "required_attributes": attrs,
            })
            return self._redirect_retrieval_intent(objective, label)
        target = next(row.identity for row in table.rows if row.entity_id == gap.entity_id)
        assert target is not None
        return self._redirect_retrieval_intent(target_table_gap(objective, target, gap), target.label)

    @staticmethod
    def _redirect_retrieval_intent(objective: DiscoveryObjective, label: str | None) -> DiscoveryObjective:
        intent = objective.public_retrieval_intent
        if intent is None or (label is not None and intent.target_entity == label):
            return objective
        try:
            if label is not None and not public_search_text(label):
                raise ValueError("Use a reviewed public target.")
            intent = PublicRetrievalIntent.model_validate({
                **intent.model_dump(),
                "objective": "Locate passages supporting the reviewed scientific measurements.",
                "target_entity": label, "search_intent": None,
                "period": tuple(value for value in intent.period if value in objective.temporal_constraints),
                "local_terms": (), "evidence_locators": (), "sections": (), "unresolved_attributes": (),
            })
        except ValueError:
            return objective.model_copy(update={"public_retrieval_intent": None})
        return objective.model_copy(update={"public_retrieval_intent": intent})

    @staticmethod
    def _select_table_gaps(table: SearchTable, report: CoverageReport, stalled: set[str]) -> tuple[CoverageGap, ...]:
        searchable_entities = {row.entity_id for row in table.rows if row.identity is not None}
        return tuple(gap for gap in report.gaps if (
            gap.gap_id not in stalled and (gap.entity_id is None or gap.entity_id in searchable_entities)
        ))

    def _component_context(
        self, run: CollectionRun, gaps: tuple[CoverageGap, ...],
    ) -> dict[str, dict[str, str]]:
        state = run.rounds[-1].working_state if run.rounds else None
        if state is None:
            return {}
        component_gaps = tuple(gap for gap in gaps if gap.missing_attribute_ids)
        if not component_gaps:
            return {}
        observations = tuple(self.application.repository.get_observation(oid) for oid in state.eligible_observation_ids)
        context: dict[str, dict[str, str]] = {}
        for gap in component_gaps:
            values: dict[str, set[str]] = {}
            configured = run.package_content.get("coverage_objective", {}).get("derivation_components", {})
            components = configured.get(gap.derived_attribute_id, ())
            for observation in observations:
                if observation.entity_id != gap.entity_id or observation.attribute_id not in components:
                    continue
                for fields, raw in (
                    (("period", "date", "year"), observation.temporal_context),
                    (("region", "geographic_unit", "country"), observation.geographic_context),
                    (("facility_type", "population", "method"), observation.scientific_context),
                ):
                    for field in fields:
                        value = raw.get(field)
                        if isinstance(value, str) and value.strip() and re.fullmatch(r"[\w./,' -]{1,80}", value):
                            values.setdefault(field, set()).add(value)
            context[gap.gap_id] = {field: next(iter(items)) for field, items in values.items() if len(items) == 1}
        return context

    def _operational_decision(
        self, run: CollectionRun, gaps: tuple[CoverageGap, ...], objective: DiscoveryObjective,
    ) -> tuple[CollectionRun, OperationalDecision | None]:
        round_number = len(run.rounds) + 1
        existing = next((item for item in run.planning_decisions if item.round_number == round_number), None)
        if existing is not None or self.planning_backend is None or run.strategy is CollectionStrategy.DETERMINISTIC:
            return run, existing
        state = run.rounds[-1].working_state if run.rounds else None
        observations = ()
        if state is not None:
            relevant_entities = {gap.entity_id for gap in gaps if gap.entity_id}
            observations = tuple(
                PlanningObservation(
                    observation_id=item.observation_id, entity_id=item.entity_id,
                    attribute_id=item.attribute_id, evidence_fragment_ids=item.evidence_fragment_ids[:6],
                    disposition=("eligible" if item.observation_id in state.eligible_observation_ids else "unresolved"),
                    context={"temporal": item.temporal_context, "geographic": item.geographic_context,
                             "scientific": item.scientific_context, "unit": item.unit},
                )
                for identifier in state.observation_ids[-24:]
                if (item := self.application.repository.get_observation(identifier))
                and (not relevant_entities or item.entity_id in relevant_entities)
            )

        def reserve(placeholder: OperationalDecision) -> None:
            nonlocal run
            run = run.model_copy(update={
                "reasoning_calls": run.reasoning_calls + 1,
                "planning_decisions": (*run.planning_decisions, placeholder),
                "updated_at": _now(),
            })
            self.store.save(run)

        decision = plan_follow_up(
            self.planning_backend, run, gaps, objective, scientific_context=observations,
            reserve_attempt=reserve,
        )
        if decision is not None:
            run = run.model_copy(update={"planning_decisions": (*run.planning_decisions[:-1], decision)})
            self.store.save(run)
        return run, decision

    def _select_follow_up_gaps(
        self, report: CoverageReport, remaining: int, *, base: DiscoveryObjective,
        rounds: tuple[CollectionRound, ...],
    ) -> tuple[CoverageGap, ...]:
        if remaining <= 0:
            return ()
        selected = report.gaps[:remaining]
        spatial = next(
            (item for item in selected if item.spatial_target is not None), None
        )
        if spatial is not None:
            return (spatial,)
        if base.reviewed_entity_labels:
            tried = {gap_id for item in rounds if item.queries or item.reacquired_source_uris
                     for gap_id in item.targeted_gap_ids}
            candidates = [gap for gap in report.gaps if gap.gap_id not in tried
                          and gap.entity_id in base.reviewed_entity_labels]
            if candidates:
                seen = {observation.entity_id for item in rounds for identifier in item.observation_ids
                        if (observation := self.application.repository.get_observation(identifier)).value is not None
                        and observation.evidence_fragment_ids}
                return (min(candidates, key=lambda gap: (gap.entity_id in seen, -gap.priority, gap.gap_id)),)
            return tuple(gap for gap in report.gaps
                         if gap.entity_id is None and gap.gap_id not in tried)[:remaining]
        return selected

    @staticmethod
    def _round_objective(
        base: DiscoveryObjective, gaps: tuple[CoverageGap, ...], *,
        known_context: dict[str, dict[str, str]] | None = None,
    ) -> DiscoveryObjective:
        if not gaps:
            return base
        terms = list(base.terminology)
        derived = {gap.derived_attribute_id for gap in gaps if gap.missing_attribute_ids}
        attributes = list(base.required_attributes)
        geographic_constraints = list(base.geographic_constraints)
        temporal_constraints = list(base.temporal_constraints)
        for gap in gaps:
            selected = gap.missing_attribute_ids or tuple(
                item for item in (gap.attribute_id,) if item and item not in derived
            )
            for value in (*selected, gap.entity_id):
                if value and value not in terms:
                    terms.append(value)
            attributes.extend(value for value in selected if value not in attributes)
            if gap.kind is CoverageGapKind.MISSING_GEOGRAPHY and gap.target not in geographic_constraints:
                geographic_constraints.append(gap.target)
            if gap.kind is CoverageGapKind.MISSING_TIME_PERIOD and gap.target not in temporal_constraints:
                temporal_constraints.append(gap.target)
        spatial_gap = next(
            (item.spatial_target for item in gaps if item.spatial_target is not None),
            None,
        )
        spatial_target = None
        if spatial_gap is not None:
            geographic_label = spatial_bounds_label(spatial_gap.bounds_wgs84)
            spatial_target = SpatialDiscoveryTarget(
                cell_id=spatial_gap.cell_id,
                centroid=spatial_gap.centroid,
                bounds_wgs84=spatial_gap.bounds_wgs84,
                required_attributes=tuple(attributes),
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
                "required_attributes": tuple(attributes),
                "derivation_needs": tuple(
                    DerivationComponentNeed(
                        derived_attribute_id=gap.derived_attribute_id,
                        missing_attribute_ids=gap.missing_attribute_ids, entity_id=gap.entity_id,
                        known_context=(known_context or {}).get(gap.gap_id, {}),
                    )
                    for gap in gaps if gap.missing_attribute_ids and gap.derived_attribute_id is not None
                ),
                "geographic_constraints": tuple(geographic_constraints),
                "temporal_constraints": tuple(temporal_constraints),
                "spatial_target": spatial_target,
            }
        )

    def coverage_for_release(
        self, run: CollectionRun, package: ProjectPackage, round_ids: tuple[str, ...],
        working: WorkingObservationSet, eligible_ids: set[str],
    ) -> tuple[CoverageReport, RowQuotaProgress | None]:
        coverage = (reviewed_pilot_coverage(package, run.task.parameters, run.reviewed_pilot.counting_unit)
                    if run.reviewed_pilot is not None else package.coverage_for_task(run.task.parameters))
        if coverage is None:
            raise ValueError("The collection has no recorded coverage objective.")
        report, _, table = self._coverage_for_run_ids(
            package, coverage, round_ids, excluded_ids=set(), working=working if run.table_as_search else None,
            row_quota=run.row_quota, eligible_ids=eligible_ids,
        )
        report, _ = self._apply_reviewed_pilot(
            run, package, coverage, round_ids, report, set(working.observations) - eligible_ids,
        )
        quota = None
        if run.row_quota is not None and table is not None:
            quota = RowQuotaProgress(target=run.row_quota, complete_rows=table.complete_rows,
                                     shortfall=max(0, run.row_quota - table.complete_rows))
        return report, quota

    def _apply_reviewed_pilot(
        self, run: CollectionRun, package: ProjectPackage, objective: CoverageObjective, run_ids: tuple[str, ...],
        report: CoverageReport, excluded_ids: set[str],
    ) -> tuple[CoverageReport, int | None]:
        if run.reviewed_pilot is None:
            return report, None
        pilot = run.reviewed_pilot
        assessed = assess_pilot_runs(
            self.application, objective, run_ids, counting_unit=pilot.counting_unit, target=pilot.target,
            excluded_ids=excluded_ids,
            require_compatible_scope=bool(package.collection_policy and package.collection_policy.completion_rules),
        )
        gaps = assessed.gaps
        satisfied = assessed.satisfied
        if run.table_as_search:
            gaps = tuple({gap.gap_id: gap for gap in (*report.gaps, *gaps)}.values())
            satisfied = report.satisfied and satisfied
        return report.model_copy(update={"satisfied": satisfied, "gaps": gaps}), assessed.count

    def _coverage_for_run_ids(
        self, package: ProjectPackage, objective: CoverageObjective, run_ids: tuple[str, ...], *, excluded_ids: set[str],
        working: WorkingObservationSet | None = None,
        attempted: frozenset[tuple[str, str]] = frozenset(),
        row_quota: int | None = None,
        eligible_ids: set[str] | None = None,
    ) -> tuple[CoverageReport, bool, SearchTable | None]:
        digest = package_content_digest(package_document(package))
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
                workflow_run_id=run_id, package_digest=digest,
            ):
                if (observation.observation_id in superseded
                        or eligible_ids is not None and observation.observation_id not in eligible_ids):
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
                review_status = self.application.review.status(observation.observation_id).value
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
                        ((urlsplit(item.source_uri).hostname or "unknown").removeprefix("www.")
                         if working is not None else item.publisher or item.source_uri.split(":", 1)[0])
                        for item in artifacts.values()
                    ),
                    source_content_hashes=tuple(
                        item.content_hash for item in artifacts.values()
                    ),
                    geographic_unit=_context_value(
                        observation.geographic_context,
                        "geographic_unit",
                        "region",
                        "country",
                    ),
                    temporal_period=_context_value(
                        observation.temporal_context,
                        "temporal_period",
                        "period",
                        "date",
                        "year",
                    ),
                    review_status=review_status,
                    supported=(
                        observation.observation_id not in excluded_ids
                        and (disposition == ValidationDisposition.SUPPORTED_DRAFT.value
                             or review_status == "accepted")
                        and review_status in {"draft", "accepted"}
                        and not any(not item.technical_valid for item in validations)
                    ),
                    conflicting=(
                        observation.observation_id in excluded_ids
                        or disposition == ValidationDisposition.CONFLICTING_EVIDENCE.value
                    ),
                    derivation_input_attributes=derivation_attributes,
                    coordinate=_coordinate(observation.geographic_context),
                    spatial_resolution_status=spatial_statuses.get(observation.observation_id),
                )
        all_records = tuple(records.values())
        if working is None:
            return CoverageService().assess(objective, all_records), has_new_evidence, None
        columns = tuple(dict.fromkeys((
            *(field for field in package.output_schema.get("properties", {}) if field != "entity_id"),
            *objective.required_attributes,
            *(field for alternative in objective.entity_evidence_alternatives for field in alternative),
            *(field for components in objective.derivation_components.values() for field in components),
        )))
        table = build_search_table(objective, columns, all_records, working.observations, attempted=attempted)
        global_report = CoverageService().assess(objective.model_copy(update={
            "required_entities": tuple(row.entity_id for row in table.rows),
            "required_attributes": (), "entity_evidence_alternatives": (),
        }), all_records)
        table_gaps = table.gaps()
        covered_cells = tuple(cell for row in table.rows for cell in row.cells if cell.required)
        required_pairs = {(row.entity_id, cell.attribute_id) for row in table.rows for cell in row.cells if cell.required}
        quota_met = row_quota is not None and table.complete_rows >= row_quota
        if row_quota is not None and (not table.rows or (quota_met and not objective.required_entities)):
            table_gaps = ()
        global_gaps = tuple(gap for gap in global_report.gaps if (
            gap.entity_id is None or (gap.entity_id, gap.attribute_id) in required_pairs
            and (not quota_met or bool(objective.required_entities))
        ))
        quota_gaps = ()
        if row_quota is not None and not quota_met:
            quota_gaps = (CoverageGap(
                gap_id="table-row-quota", kind=CoverageGapKind.INSUFFICIENT_COMPLETE_ROWS,
                priority=60, target=str(row_quota),
                description=f"{table.complete_rows} of {row_quota} required rows are complete.",
                follow_up_objective="Discover more eligible entities to complete the remaining rows.",
            ),)
        # Prefer a missing operand over a search for the derived value itself.
        derivation_gaps = tuple(gap for gap in global_gaps if gap.missing_attribute_ids)
        derivation_pairs = {(gap.entity_id, gap.attribute_id) for gap in derivation_gaps}
        scoped_gaps = tuple(gap for gap in table_gaps if (gap.entity_id, gap.attribute_id) not in derivation_pairs)
        gaps = (*derivation_gaps, *scoped_gaps, *(gap for gap in global_gaps if not gap.missing_attribute_ids), *quota_gaps)
        covered = sum(cell.status == "supported" for cell in covered_cells)
        return global_report.model_copy(update={
            "satisfied": not gaps,
            "gaps": gaps,
            "required_entity_attribute_pairs": len(covered_cells),
            "covered_entity_attribute_pairs": covered,
        }), has_new_evidence, table

    def _stop_completed(self, run: CollectionRun) -> CollectionRun:
        reason = "pilot_target_reached" if run.reviewed_pilot else (
            "row_quota_reached" if run.row_quota is not None else "objective_satisfied"
        )
        return self._stop(run, CollectionRunState.COMPLETED, reason)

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


def _with_acquisition_usage(run: CollectionRun, incurred: dict[str, int]) -> CollectionRun:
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

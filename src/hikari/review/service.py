"""Transactional human review service."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from hikari.evidence.models import Observation
from hikari.persistence.models import CorrectionRecord, RecordOrigin
from hikari.persistence.repository import ScientificRepository
from hikari.review.models import (
    InvalidReviewTransition,
    ReviewAction,
    ReviewEvent,
    ReviewStatus,
)
from hikari.validation.deterministic import DeterministicObservationValidator
from hikari.validation.evidence import evidence_shortfall
from hikari.validation.models import QuoteRequirement, ScientificValidationPolicy
from hikari.validation.quotes import verify_quote
from hikari.workflow.store import WorkflowStore


_TERMINAL = {
    ReviewStatus.ACCEPTED,
    ReviewStatus.REJECTED,
    ReviewStatus.CORRECTED,
}


class ReviewService:
    def __init__(
        self, repository: ScientificRepository, *, workflow_store: WorkflowStore | None = None
    ) -> None:
        self.repository = repository
        self.workflow_store = workflow_store or WorkflowStore(repository.database)

    def quote_requirement(self, observation: Observation) -> QuoteRequirement | None:
        context = self.repository.get_observation_context(observation.observation_id)
        try:
            run = self.workflow_store.get_run(context.workflow_run_id)
        except KeyError:
            return None  # Repository-only observations have no compiled package policy.
        return next(
            (
                QuoteRequirement.model_validate(item)
                for operation in run.workflow.operations
                if operation.capability_id == "scientific_validation"
                for item in operation.configuration.get("quote_requirements", ())
                if item["attribute_id"] == observation.attribute_id
            ),
            None,
        )

    def status(self, observation_id: str) -> ReviewStatus:
        self.repository.get_observation(observation_id)
        history = self.history(observation_id)
        if self.pending_revalidation(observation_id, history=history):
            return ReviewStatus.DEFERRED
        return history[-1].resulting_status if history else ReviewStatus.DRAFT

    def pending_revalidation(
        self, observation_id: str, *, history: tuple[ReviewEvent, ...] | None = None
    ) -> bool:
        history = self.history(observation_id) if history is None else history
        latest = history[-1] if history else None
        if latest and latest.resulting_status in {ReviewStatus.REJECTED, ReviewStatus.CORRECTED}:
            return False
        return any(
            record.details.get("collection_revalidation")
            and (latest is None or record.created_at > latest.decided_at)
            for record in self.repository.validations_for(observation_id)
        )

    def reviewable_observations(self, workflow_run_id: str) -> tuple[Observation, ...]:
        superseded_inputs = set(self.repository.entity_normalization_input_ids(
            workflow_run_id=workflow_run_id
        ))
        return tuple(
            observation
            for observation in self.repository.list_observations(workflow_run_id=workflow_run_id)
            if observation.observation_id not in superseded_inputs
        )

    def unreviewed_observation_ids(self, workflow_run_id: str) -> tuple[str, ...]:
        """Return retained drafts that still need a recorded scientific decision."""
        return tuple(
            observation.observation_id
            for observation in self.reviewable_observations(workflow_run_id)
            if self.status(observation.observation_id) is ReviewStatus.DRAFT
            or self.pending_revalidation(observation.observation_id)
        )

    def history(self, observation_id: str) -> tuple[ReviewEvent, ...]:
        return tuple(
            ReviewEvent.model_validate_json(payload)
            for payload in self.repository.review_event_payloads(observation_id)
        )

    def require_technically_acceptable(self, observation: Observation) -> None:
        """Apply the same technical gates at acceptance and export."""
        invalid = next((
            record for record in self.repository.validations_for(observation.observation_id)
            if not record.technical_valid
        ), None)
        if invalid is not None:
            technical = invalid.details.get("technical")
            errors = technical.get("errors", ()) if isinstance(technical, dict) else ()
            reason = " ".join(str(error) for error in errors)
            raise InvalidReviewTransition(
                f"Failed technical validation prevents acceptance. {reason or 'Correct the observation first.'}"
            )
        context = self.repository.get_observation_context(observation.observation_id)
        try:
            run = self.workflow_store.get_run(context.workflow_run_id)
        except KeyError:
            return  # Repository-only observations have no compiled package policy.
        policy_data = next((
            operation.configuration["validation_policy"]
            for operation in run.workflow.operations
            if operation.capability_id == "scientific_validation"
            and "validation_policy" in operation.configuration
        ), None)
        if policy_data is not None:
            policy = ScientificValidationPolicy.model_validate(policy_data)
            if observation.value is None and any(
                item.attribute_id == observation.attribute_id for item in policy.quote_requirements
            ):
                raise InvalidReviewTransition(
                    "The package requires a verified supporting quote before acceptance."
                )
            fragments = tuple(self.repository.get_fragment(fragment_id)
                              for fragment_id in dict.fromkeys(observation.evidence_fragment_ids))
            artifacts = {
                identifier: self.repository.get_artifact(identifier)
                for identifier in {fragment.artifact_id for fragment in fragments}
            } if policy.minimum_independent_sources or policy.quote_requirements else {}
            report = DeterministicObservationValidator().validate(
                observation, policy, fragments, task_parameters=run.workflow.task.parameters, source_artifacts=artifacts,
            )
            if not report.valid:
                raise InvalidReviewTransition(
                    "Failed technical validation prevents acceptance: " + " ".join(report.errors)
                )
            if (shortfall := evidence_shortfall(policy, fragments, artifacts)) is not None:
                raise InvalidReviewTransition(shortfall)
            return
        # Older stored workflows carried exact quote rules without the full policy.
        requirement = self.quote_requirement(observation)
        if requirement is not None:
            fragments = tuple(self.repository.get_fragment(fragment_id) for fragment_id in observation.evidence_fragment_ids)
            artifacts = {identifier: self.repository.get_artifact(identifier)
                         for identifier in {fragment.artifact_id for fragment in fragments}}
            quote_check = verify_quote(
                observation.extensions.get("supporting_quote"), fragments,
                require_literal_value=requirement.require_literal_value, value=observation.value, source_artifacts=artifacts,
            )
            if not quote_check.matched:
                raise InvalidReviewTransition(
                    "The package requires a verified supporting quote before acceptance."
                )

    def accept(
        self,
        observation_id: str,
        *,
        reviewer_id: str,
        rationale: str,
        decided_at: datetime | None = None,
    ) -> ReviewEvent:
        return self._record(
            observation_id,
            ReviewAction.ACCEPT,
            reviewer_id=reviewer_id,
            rationale=rationale,
            decided_at=decided_at,
        )

    def reject(
        self,
        observation_id: str,
        *,
        reviewer_id: str,
        rationale: str,
        decided_at: datetime | None = None,
    ) -> ReviewEvent:
        return self._record(
            observation_id,
            ReviewAction.REJECT,
            reviewer_id=reviewer_id,
            rationale=rationale,
            decided_at=decided_at,
        )

    def defer(
        self,
        observation_id: str,
        *,
        reviewer_id: str,
        rationale: str,
        decided_at: datetime | None = None,
    ) -> ReviewEvent:
        return self._record(
            observation_id,
            ReviewAction.DEFER,
            reviewer_id=reviewer_id,
            rationale=rationale,
            decided_at=decided_at,
        )

    def correct(
        self,
        observation_id: str,
        *,
        corrected_observation: Observation,
        reviewer_id: str,
        rationale: str,
        decided_at: datetime | None = None,
    ) -> ReviewEvent:
        previous = self._check_transition(observation_id, ReviewAction.CORRECT)
        if corrected_observation.observation_id == observation_id:
            raise ValueError("a correction must create a distinct observation")
        event = self._event(
            observation_id,
            ReviewAction.CORRECT,
            previous=previous,
            reviewer_id=reviewer_id,
            rationale=rationale,
            decided_at=decided_at,
            replacement_observation_id=corrected_observation.observation_id,
        )
        original_context = self.repository.get_observation_context(observation_id)
        corrected_context = original_context.model_copy(
            update={
                "operation_id": f"review:{event.event_id}",
                "origin": RecordOrigin.HUMAN_CORRECTED,
            }
        )
        correction = CorrectionRecord(
            correction_id=f"correction-{event.event_id}",
            original_observation_id=observation_id,
            corrected_observation_id=corrected_observation.observation_id,
            review_decision_id=event.event_id,
            reason=rationale,
            created_at=event.decided_at,
        )
        with self.repository.atomic() as transaction:
            transaction.add_observation(
                corrected_observation,
                corrected_context,
                idempotency_key=f"review-correction:{event.event_id}",
            )
            transaction.add_review_event(event)
            transaction.add_correction(correction)
            transaction.flag_collection_dependents(observation_id, original_context, review_event_id=event.event_id)
        return event

    def _record(
        self,
        observation_id: str,
        action: ReviewAction,
        *,
        reviewer_id: str,
        rationale: str,
        decided_at: datetime | None,
    ) -> ReviewEvent:
        previous = self._check_transition(observation_id, action)
        event = self._event(
            observation_id,
            action,
            previous=previous,
            reviewer_id=reviewer_id,
            rationale=rationale,
            decided_at=decided_at,
        )
        if action is ReviewAction.REJECT:
            context = self.repository.get_observation_context(observation_id)
            with self.repository.atomic() as transaction:
                transaction.add_review_event(event)
                transaction.flag_collection_dependents(observation_id, context, review_event_id=event.event_id)
        else:
            self.repository.add_review_event(event)
        return event

    def _check_transition(
        self, observation_id: str, action: ReviewAction
    ) -> ReviewStatus:
        normalized_output = self.repository.entity_normalization_output_id(
            observation_id
        )
        if normalized_output is not None:
            raise InvalidReviewTransition(
                f"observation is superseded by normalized output {normalized_output}"
            )
        previous = self.status(observation_id)
        if previous in _TERMINAL:
            raise InvalidReviewTransition(
                f"cannot {action.value} an observation with terminal status {previous.value}"
            )
        if previous is ReviewStatus.DEFERRED and action is ReviewAction.DEFER and not self.pending_revalidation(observation_id):
            raise InvalidReviewTransition("observation is already deferred")
        if action is ReviewAction.ACCEPT:
            self.require_technically_acceptable(self.repository.get_observation(observation_id))
        return previous

    @staticmethod
    def _event(
        observation_id: str,
        action: ReviewAction,
        *,
        previous: ReviewStatus,
        reviewer_id: str,
        rationale: str,
        decided_at: datetime | None,
        replacement_observation_id: str | None = None,
    ) -> ReviewEvent:
        values = {
            "event_id": f"review-{uuid4().hex}",
            "observation_id": observation_id,
            "action": action,
            "previous_status": previous,
            "resulting_status": {
                ReviewAction.ACCEPT: ReviewStatus.ACCEPTED,
                ReviewAction.REJECT: ReviewStatus.REJECTED,
                ReviewAction.CORRECT: ReviewStatus.CORRECTED,
                ReviewAction.DEFER: ReviewStatus.DEFERRED,
            }[action],
            "reviewer_id": reviewer_id,
            "rationale": rationale,
            "replacement_observation_id": replacement_observation_id,
        }
        if decided_at is not None:
            values["decided_at"] = decided_at
        return ReviewEvent.model_validate(values)


__all__ = ["ReviewService"]

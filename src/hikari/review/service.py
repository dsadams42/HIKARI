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


_TERMINAL = {
    ReviewStatus.ACCEPTED,
    ReviewStatus.REJECTED,
    ReviewStatus.CORRECTED,
}


class ReviewService:
    def __init__(self, repository: ScientificRepository) -> None:
        self.repository = repository

    def status(self, observation_id: str) -> ReviewStatus:
        self.repository.get_observation(observation_id)
        history = self.history(observation_id)
        return history[-1].resulting_status if history else ReviewStatus.DRAFT

    def history(self, observation_id: str) -> tuple[ReviewEvent, ...]:
        return tuple(
            ReviewEvent.model_validate_json(payload)
            for payload in self.repository.review_event_payloads(observation_id)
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
        if previous is ReviewStatus.DEFERRED and action is ReviewAction.DEFER:
            raise InvalidReviewTransition("observation is already deferred")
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

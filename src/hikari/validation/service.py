"""Layer deterministic and bounded semantic scientific validation."""

from __future__ import annotations

from hikari.backends.base import ReasoningBackend
from hikari.evidence.models import EvidenceFragment, Observation
from hikari.validation.deterministic import DeterministicObservationValidator
from hikari.validation.models import (
    ObservationValidationResult,
    ScientificValidationPolicy,
    ScientificValidationReport,
    ValidationDisposition,
)
from hikari.validation.semantic import assess_semantic_support


class ScientificValidationService:
    def __init__(
        self,
        *,
        semantic_backend: ReasoningBackend | None = None,
        deterministic: DeterministicObservationValidator | None = None,
    ) -> None:
        self.semantic_backend = semantic_backend
        self.deterministic = deterministic or DeterministicObservationValidator()

    def validate(
        self,
        observation: Observation,
        policy: ScientificValidationPolicy,
        fragments: tuple[EvidenceFragment, ...],
    ) -> ObservationValidationResult:
        technical = self.deterministic.validate(observation, policy, fragments)
        if not technical.valid:
            scientific = ScientificValidationReport(
                disposition=ValidationDisposition.REJECTED_TECHNICAL,
                supported=False,
                reasons=("Technical validation failed.",),
            )
            return self._result(observation, policy, technical, scientific)
        if observation.conflict_group:
            scientific = ScientificValidationReport(
                disposition=ValidationDisposition.CONFLICTING_EVIDENCE,
                supported=False,
                reasons=(
                    f"Observation belongs to conflict group {observation.conflict_group}.",
                ),
            )
            return self._result(observation, policy, technical, scientific)
        if observation.value is None:
            scientific = ScientificValidationReport(
                disposition=ValidationDisposition.INSUFFICIENT_EVIDENCE,
                supported=False,
                reasons=(observation.missing_reason or "Scientific value is missing.",),
            )
            return self._result(observation, policy, technical, scientific)
        if policy.require_evidence and (
            len(observation.evidence_fragment_ids) < policy.minimum_evidence_fragments
        ):
            scientific = ScientificValidationReport(
                disposition=ValidationDisposition.INSUFFICIENT_EVIDENCE,
                supported=False,
                reasons=("Required supporting evidence is incomplete.",),
            )
            return self._result(observation, policy, technical, scientific)

        tentative_warning = any(
            "tentative constraint" in warning.lower()
            for warning in technical.warnings
        )
        if not policy.semantic_validation_required:
            disposition = (
                ValidationDisposition.REQUIRES_HUMAN_REVIEW
                if tentative_warning
                else ValidationDisposition.SUPPORTED_DRAFT
            )
            scientific = ScientificValidationReport(
                disposition=disposition,
                supported=not tentative_warning,
                reasons=(
                    "Tentative policy requires human confirmation."
                    if tentative_warning
                    else "All configured deterministic validation checks passed."
                ,),
            )
            return self._result(observation, policy, technical, scientific)
        if self.semantic_backend is None:
            scientific = ScientificValidationReport(
                disposition=ValidationDisposition.REQUIRES_HUMAN_REVIEW,
                supported=False,
                reasons=("Required semantic validation backend is unavailable.",),
            )
            return self._result(observation, policy, technical, scientific)

        selected_fragments = tuple(
            fragment
            for fragment in fragments
            if fragment.fragment_id in set(observation.evidence_fragment_ids)
        )
        output, backend_result = assess_semantic_support(
            self.semantic_backend, observation, policy, selected_fragments
        )
        if output is None:
            scientific = ScientificValidationReport(
                disposition=ValidationDisposition.REQUIRES_HUMAN_REVIEW,
                supported=False,
                reasons=("Semantic validation failed and cannot support acceptance.",),
                semantic_backend_used=True,
                semantic_backend_name=backend_result.backend_name,
            )
            return self._result(observation, policy, technical, scientific)

        disposition = _semantic_disposition(output, tentative_warning)
        supported = disposition is ValidationDisposition.SUPPORTED_DRAFT
        scientific = ScientificValidationReport(
            disposition=disposition,
            supported=supported,
            reasons=tuple(output["reasons"]),
            semantic_backend_used=True,
            semantic_backend_name=backend_result.backend_name,
            misleading_evidence=bool(output["misleading"]),
        )
        return self._result(observation, policy, technical, scientific)

    @staticmethod
    def _result(
        observation: Observation,
        policy: ScientificValidationPolicy,
        technical,
        scientific: ScientificValidationReport,
    ) -> ObservationValidationResult:
        return ObservationValidationResult(
            observation_id=observation.observation_id,
            policy_id=policy.policy_id,
            technical=technical,
            scientific=scientific,
            requires_human_review=True,
            authoritative=False,
        )


def _semantic_disposition(
    output: dict, tentative_warning: bool
) -> ValidationDisposition:
    if tentative_warning:
        return ValidationDisposition.REQUIRES_HUMAN_REVIEW
    if output["misleading"] or not output["supported"]:
        return {
            "conflicting": ValidationDisposition.CONFLICTING_EVIDENCE,
            "ambiguous": ValidationDisposition.UNRESOLVED_INTERPRETATION,
        }.get(output["outcome"], ValidationDisposition.UNSUPPORTED)
    if not output["qualifiers_preserved"]:
        return ValidationDisposition.UNRESOLVED_INTERPRETATION
    return ValidationDisposition.SUPPORTED_DRAFT


__all__ = ["ScientificValidationService"]

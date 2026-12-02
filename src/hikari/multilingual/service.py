"""Transactional, provider-neutral multilingual evidence processing."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict

from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import ExecutionBudget, ReasoningRequest, ReasoningResult, ReasoningStatus
from hikari.evidence.models import EvidenceFragment
from hikari.multilingual.base import LanguageDetector, TranslationProvider
from hikari.multilingual.models import (
    LanguageIdentification,
    TranslationDisposition,
    TranslationInterpretation,
    TranslationRecord,
    TranslationRequest,
)
from hikari.multilingual.preservation import validate_preservation
from hikari.persistence.repository import ScientificRepository
from hikari.projects.models import LanguagePolicy, UnsupportedLanguageAction


class MultilingualProcessingError(RuntimeError):
    """Base class for safe multilingual processing failures."""


class TranslationUnavailableError(MultilingualProcessingError):
    """Raised when an approved translation route cannot be executed."""


class MultilingualBudgetError(MultilingualProcessingError):
    """Raised before provider execution when a policy budget is exceeded."""


class MultilingualFragmentResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fragment_id: str
    identification_id: str
    detected_language: str | None
    translation_id: str | None = None
    interpretation_id: str | None = None
    effective_text: str
    disposition: TranslationDisposition | None = None
    review_required: bool = False
    abstained: bool = False
    warnings: tuple[str, ...] = ()
    reasoning_calls: int = 0


@dataclass(frozen=True)
class _PreparedFragment:
    result: MultilingualFragmentResult
    identification: LanguageIdentification
    translation: TranslationRecord | None = None
    interpretation: TranslationInterpretation | None = None


_INTERPRETATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "interpreted_text": {"type": "string", "minLength": 1},
        "alternatives": {"type": "array", "items": {"type": "string"}},
        "warnings": {"type": "array", "items": {"type": "string"}},
        "review_required": {"type": "boolean"},
    },
    "required": [
        "interpreted_text",
        "alternatives",
        "warnings",
        "review_required",
    ],
    "additionalProperties": False,
}


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}-{digest}"


def _policy_digest(policy: LanguagePolicy) -> str:
    payload = json.dumps(
        policy.model_dump(mode="json"),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


_SECRET_ASSIGNMENT = re.compile(
    r"(?i)(\b(?:api[_-]?key|access[_-]?token|authorization|password|secret|credential)\b\s*[:=]\s*)([^\s,;]+)"
)


def _redacted_error(error: Exception) -> str:
    return _SECRET_ASSIGNMENT.sub(r"\1[REDACTED]", str(error))


class MultilingualEvidenceService:
    """Identify, translate, validate, and persist a source fragment atomically."""

    def __init__(
        self,
        repository: ScientificRepository,
        *,
        detector: LanguageDetector,
        translation_provider: TranslationProvider,
        interpretation_backend: ReasoningBackend | None = None,
    ) -> None:
        self.repository = repository
        self.detector = detector
        self.translation_provider = translation_provider
        self.interpretation_backend = interpretation_backend

    def identify_fragment(
        self, fragment: EvidenceFragment, policy: LanguagePolicy
    ) -> LanguageIdentification:
        if policy.preferred_detector and policy.preferred_detector != self.detector.detector_id:
            raise TranslationUnavailableError(
                f"preferred detector {policy.preferred_detector!r} is not configured"
            )
        identification_id = _stable_id(
            "language",
            fragment.fragment_id,
            hashlib.sha256(fragment.content.encode("utf-8")).hexdigest(),
            self.detector.detector_id,
            _policy_digest(policy),
        )
        try:
            return self.repository.get_language_identification(identification_id)
        except KeyError:
            pass
        candidates = tuple(str(item) for item in policy.expected_source_languages)
        detected = self.detector.identify(
            fragment.content,
            candidate_languages=candidates,
        )
        return detected.model_copy(
            update={
                "identification_id": identification_id,
                "fragment_id": fragment.fragment_id,
            }
        )

    def process_fragment(
        self,
        fragment: EvidenceFragment,
        policy: LanguagePolicy,
        *,
        identification: LanguageIdentification | None = None,
    ) -> MultilingualFragmentResult:
        prepared = self._prepare_fragment(
            fragment, policy, identification=identification
        )
        self._persist_many((prepared,))
        return prepared.result

    def process_fragments(
        self,
        fragments: tuple[EvidenceFragment, ...],
        policy: LanguagePolicy,
        *,
        identifications: dict[str, LanguageIdentification] | None = None,
        reason: Callable[[ReasoningRequest], ReasoningResult | None] | None = None,
    ) -> tuple[MultilingualFragmentResult, ...]:
        """Process and commit a workflow batch as one transaction."""

        if len(fragments) > policy.max_fragments:
            raise MultilingualBudgetError(
                f"evidence fragment count exceeds language policy budget ({policy.max_fragments})"
            )
        total_characters = sum(len(fragment.content) for fragment in fragments)
        if total_characters > policy.max_characters:
            raise MultilingualBudgetError(
                f"evidence character count exceeds language policy budget ({policy.max_characters})"
            )
        prepared = tuple(
            self._prepare_fragment(
                fragment,
                policy,
                identification=(identifications or {}).get(fragment.fragment_id),
                reason=reason,
            )
            for fragment in fragments
        )
        self._persist_many(prepared)
        return tuple(item.result for item in prepared)

    def _prepare_fragment(
        self,
        fragment: EvidenceFragment,
        policy: LanguagePolicy,
        *,
        identification: LanguageIdentification | None = None,
        reason: Callable[[ReasoningRequest], ReasoningResult | None] | None = None,
    ) -> _PreparedFragment:
        if len(fragment.content) > policy.max_characters:
            raise MultilingualBudgetError(
                f"fragment exceeds multilingual character budget ({policy.max_characters})"
            )
        identification = identification or self.identify_fragment(fragment, policy)
        detected = identification.detected_language
        if detected is None:
            return _PreparedFragment(
                result=MultilingualFragmentResult(
                    fragment_id=fragment.fragment_id,
                    identification_id=identification.identification_id,
                    detected_language=None,
                    effective_text=fragment.content,
                    disposition=TranslationDisposition.AMBIGUOUS,
                    review_required=True,
                    abstained=True,
                    warnings=identification.warnings
                    + (identification.indeterminate_reason or "language indeterminate",),
                ),
                identification=identification,
            )

        if detected == policy.working_language:
            return _PreparedFragment(
                result=MultilingualFragmentResult(
                    fragment_id=fragment.fragment_id,
                    identification_id=identification.identification_id,
                    detected_language=detected,
                    effective_text=fragment.content,
                    review_required=identification.review_required,
                    warnings=identification.warnings,
                ),
                identification=identification,
            )

        if (
            policy.preferred_translation_provider
            and policy.preferred_translation_provider
            != self.translation_provider.provider_id
        ):
            raise TranslationUnavailableError(
                "preferred translation provider is not configured: "
                + policy.preferred_translation_provider
            )

        target = str(policy.working_language)
        route_allowed = not policy.allowed_routes or any(
            route[0] == detected and route[-1] == target
            for route in policy.allowed_routes
        )
        if not route_allowed or not self.translation_provider.supports(detected, target):
            if policy.unsupported_language_action is UnsupportedLanguageAction.ABSTAIN:
                return _PreparedFragment(
                    result=MultilingualFragmentResult(
                        fragment_id=fragment.fragment_id,
                        identification_id=identification.identification_id,
                        detected_language=detected,
                        effective_text=fragment.content,
                        disposition=TranslationDisposition.UNSUPPORTED_LANGUAGE,
                        review_required=True,
                        abstained=True,
                        warnings=(f"No approved translation route from {detected} to {target}.",),
                    ),
                    identification=identification,
                )
            raise TranslationUnavailableError(
                f"no approved translation route from {detected} to {target}"
            )

        request = TranslationRequest(
            request_id=_stable_id(
                "translation-request",
                fragment.fragment_id,
                _policy_digest(policy),
                self.translation_provider.provider_id,
            ),
            fragment_id=fragment.fragment_id,
            source_text=fragment.content,
            source_language=detected,
            target_language=target,
            glossary=policy.glossary,
            max_output_characters=policy.max_characters,
        )
        existing_translation = self.repository.translation_for_request(request.request_id)
        if existing_translation is not None:
            expected_hash = hashlib.sha256(fragment.content.encode("utf-8")).hexdigest()
            if (
                existing_translation.policy_digest != _policy_digest(policy)
                or existing_translation.original_content_hash != expected_hash
            ):
                raise TranslationUnavailableError(
                    "persisted translation request does not match current evidence and policy"
                )
            translation = existing_translation
        else:
            try:
                translated = self.translation_provider.translate(request)
            except (FileNotFoundError, RuntimeError, ValueError) as exc:
                raise TranslationUnavailableError(_redacted_error(exc)) from exc
            if len(translated.translated_text) > policy.max_characters:
                raise MultilingualBudgetError("translated text exceeds multilingual character budget")
            if tuple(translated.route) != (detected, target):
                raise TranslationUnavailableError(
                    "translation provider returned a route not approved by the project policy"
                )

            checks = validate_preservation(
                fragment.content,
                translated.translated_text,
                protected_terms=policy.protected_terms,
            )
            preservation_failed = any(not check.passed for check in checks)
            disposition = (
                TranslationDisposition.INVARIANT_FAILURE
                if preservation_failed
                else TranslationDisposition.SUPPORTED
            )
            translation = TranslationRecord(
                translation_id=_stable_id(
                    "translation",
                    fragment.fragment_id,
                    _policy_digest(policy),
                    translated.provider_id,
                    translated.model_digest,
                    target,
                ),
                fragment_id=fragment.fragment_id,
                language_identification_id=identification.identification_id,
                request_id=request.request_id,
                policy_digest=_policy_digest(policy),
                source_language=detected,
                target_language=target,
                original_content_hash=hashlib.sha256(
                    fragment.content.encode("utf-8")
                ).hexdigest(),
                literal_text=translated.translated_text,
                provider_id=translated.provider_id,
                provider_version=translated.provider_version,
                model_id=translated.model_id,
                model_digest=translated.model_digest,
                route=translated.route,
                runtime_ms=translated.runtime_ms,
                provider_metadata=translated.metadata,
                preservation_checks=checks,
                disposition=disposition,
                warnings=translated.warnings,
                review_required=preservation_failed or identification.review_required,
            )
        interpretation, reasoning_calls = self._interpret_if_needed(
            fragment, translation, policy, reason=reason,
        )
        return _PreparedFragment(
            result=MultilingualFragmentResult(
                fragment_id=fragment.fragment_id,
                identification_id=identification.identification_id,
                detected_language=detected,
                translation_id=translation.translation_id,
                interpretation_id=(
                    interpretation.interpretation_id
                    if interpretation is not None
                    else None
                ),
                effective_text=(
                    interpretation.interpreted_text
                    if interpretation is not None
                    and not interpretation.review_required
                    and all(check.passed for check in interpretation.preservation_checks)
                    else translation.literal_text
                ),
                disposition=translation.disposition,
                review_required=translation.review_required
                or (
                    interpretation.review_required
                    if interpretation is not None
                    else False
                ),
                warnings=translation.warnings
                + (interpretation.warnings if interpretation is not None else ()),
                reasoning_calls=reasoning_calls,
            ),
            identification=identification,
            translation=translation,
            interpretation=interpretation,
        )

    def _interpret_if_needed(
        self,
        fragment: EvidenceFragment,
        translation: TranslationRecord,
        policy: LanguagePolicy,
        *, reason: Callable[[ReasoningRequest], ReasoningResult | None] | None = None,
    ) -> tuple[TranslationInterpretation | None, int]:
        glossary_matches = tuple(
            term
            for term in policy.glossary
            if term.casefold() in fragment.content.casefold()
        )
        if self.interpretation_backend is None or not (
            glossary_matches
            or translation.warnings
            or translation.ambiguities
            or translation.review_required
        ):
            return None, 0
        interpretation_id = _stable_id("interpretation", translation.translation_id)
        try:
            return self.repository.get_translation_interpretation(interpretation_id), 0
        except KeyError:
            pass
        request = ReasoningRequest(
            request_id=_stable_id("interpretation", translation.translation_id),
            task_instructions=(
                "Interpret the literal translation only to preserve project scientific "
                "terminology. Do not add factual content or alter preserved quantities."
            ),
            output_schema=_INTERPRETATION_SCHEMA,
            context={
                "original_text": fragment.content,
                "literal_translation": translation.literal_text,
                "glossary": policy.glossary,
                "preservation_checks": [
                    item.model_dump(mode="json")
                    for item in translation.preservation_checks
                ],
            },
            constraints=(
                "The literal translation remains authoritative as a derived aid.",
                "Return alternatives and require review when terminology is ambiguous.",
                "Never change numbers, dates, units, coordinates, URLs, or identifiers.",
            ),
            budget=ExecutionBudget(max_reasoning_calls=1, max_tool_calls=0),
        )
        result = (reason or self.interpretation_backend.reason)(request)
        if result is None:
            return None, 0
        if result.status is not ReasoningStatus.SUCCEEDED or result.structured_output is None:
            return None, 1
        value = result.structured_output
        interpretation_checks = validate_preservation(
            translation.literal_text,
            value["interpreted_text"],
            protected_terms=policy.protected_terms,
        )
        interpretation_failed = any(not check.passed for check in interpretation_checks)
        interpretation = TranslationInterpretation(
            interpretation_id=interpretation_id,
            translation_id=translation.translation_id,
            interpreted_text=value["interpreted_text"],
            backend_id=result.backend_name,
            model_id=result.backend_version,
            glossary_refs=glossary_matches,
            alternatives=tuple(value["alternatives"]),
            warnings=tuple(value["warnings"]),
            preservation_checks=interpretation_checks,
            review_required=bool(value["review_required"]) or interpretation_failed,
        )
        return interpretation, 1

    def _persist_many(self, prepared: tuple[_PreparedFragment, ...]) -> None:
        with self.repository.atomic() as transaction:
            for item in prepared:
                transaction.add_language_identification(item.identification)
                if item.translation is not None:
                    transaction.add_translation(item.translation)
                if item.interpretation is not None:
                    transaction.add_translation_interpretation(item.interpretation)


__all__ = [
    "MultilingualBudgetError",
    "MultilingualEvidenceService",
    "MultilingualFragmentResult",
    "MultilingualProcessingError",
    "TranslationUnavailableError",
]

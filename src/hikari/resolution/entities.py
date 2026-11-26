"""Conservative deterministic entity resolution with explicit ambiguity."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from hikari.resolution.models import (
    CandidateScore,
    EntityCandidate,
    EntityQuery,
    EntityResolutionDecision,
    ResolutionMethod,
    ResolutionStatus,
)
from hikari.resolution.spatial import haversine_distance_m


class EntityResolver:
    def __init__(
        self,
        *,
        similarity_threshold: float = 0.9,
        ambiguity_margin: float = 0.03,
        max_context_distance_m: float = 25_000,
    ) -> None:
        if not 0 <= similarity_threshold <= 1:
            raise ValueError("similarity_threshold must be between zero and one")
        self.similarity_threshold = similarity_threshold
        self.ambiguity_margin = ambiguity_margin
        self.max_context_distance_m = max_context_distance_m

    def resolve(
        self, query: EntityQuery, candidates: tuple[EntityCandidate, ...]
    ) -> EntityResolutionDecision:
        typed = tuple(
            item for item in candidates if item.entity.semantic_type == query.semantic_type
        )
        if not typed:
            return _empty_decision()

        identifier_matches = tuple(
            item for item in typed if _identifiers_match(query, item)
        )
        if identifier_matches:
            return self._decide_exact(
                query, identifier_matches, ResolutionMethod.EXACT_IDENTIFIER
            )

        normalized_query = _normalize(query.label)
        normalized = tuple(
            item
            for item in typed
            if normalized_query
            in {_normalize(label) for label in (*item.entity.labels, *item.aliases)}
        )
        if normalized:
            method = (
                ResolutionMethod.EXACT_LABEL
                if len(normalized) == 1
                and query.label
                in (*normalized[0].entity.labels, *normalized[0].aliases)
                else ResolutionMethod.NORMALIZED_LABEL
            )
            return self._decide_exact(
                query, normalized, method
            )

        scored = sorted(
            (
                CandidateScore(
                    entity_id=item.entity.entity_id,
                    score=_similarity(query.label, item),
                    reasons=("normalized label similarity",),
                )
                for item in typed
            ),
            key=lambda item: (-item.score, item.entity_id),
        )
        eligible = tuple(
            item for item in scored if item.score >= self.similarity_threshold
        )
        if not eligible:
            return EntityResolutionDecision(
                status=ResolutionStatus.NO_MATCH,
                method=ResolutionMethod.NONE,
                candidates=tuple(scored[:3]),
                requires_human_review=False,
            )
        if len(eligible) > 1 and eligible[0].score - eligible[1].score <= self.ambiguity_margin:
            return EntityResolutionDecision(
                status=ResolutionStatus.AMBIGUOUS,
                method=ResolutionMethod.SIMILARITY,
                candidates=eligible,
                uncertainty={"ambiguity_margin": self.ambiguity_margin},
                requires_human_review=True,
                supporting_evidence_fragment_ids=_evidence_for_ids(typed, eligible),
            )
        chosen = next(
            item for item in typed if item.entity.entity_id == eligible[0].entity_id
        )
        conflicts = self._context_conflicts(query, chosen)
        if conflicts:
            return _conflict_decision(
                ResolutionMethod.SIMILARITY, eligible, conflicts, chosen
            )
        return EntityResolutionDecision(
            status=ResolutionStatus.MATCHED,
            method=ResolutionMethod.SIMILARITY,
            chosen_entity_id=chosen.entity.entity_id,
            candidates=(eligible[0],),
            uncertainty={"similarity_score": eligible[0].score},
            requires_human_review=True,
            supporting_evidence_fragment_ids=chosen.evidence_fragment_ids,
        )

    def _decide_exact(
        self,
        query: EntityQuery,
        matches: tuple[EntityCandidate, ...],
        method: ResolutionMethod,
    ) -> EntityResolutionDecision:
        scores = tuple(
            CandidateScore(
                entity_id=item.entity.entity_id,
                score=1.0,
                reasons=(method.value,),
            )
            for item in matches
        )
        if len(matches) > 1:
            return EntityResolutionDecision(
                status=ResolutionStatus.AMBIGUOUS,
                method=method,
                candidates=scores,
                requires_human_review=True,
                supporting_evidence_fragment_ids=tuple(
                    dict.fromkeys(
                        fragment
                        for item in matches
                        for fragment in item.evidence_fragment_ids
                    )
                ),
            )
        chosen = matches[0]
        conflicts = self._context_conflicts(query, chosen)
        if conflicts:
            return _conflict_decision(method, scores, conflicts, chosen)
        return EntityResolutionDecision(
            status=ResolutionStatus.MATCHED,
            method=method,
            chosen_entity_id=chosen.entity.entity_id,
            candidates=scores,
            requires_human_review=False,
            supporting_evidence_fragment_ids=chosen.evidence_fragment_ids,
        )

    def _context_conflicts(
        self, query: EntityQuery, candidate: EntityCandidate
    ) -> tuple[str, ...]:
        conflicts = [
            key
            for key, value in query.attributes.items()
            if key in candidate.entity.attributes
            and candidate.entity.attributes[key] != value
        ]
        if query.coordinate is not None and candidate.coordinate is not None:
            distance = haversine_distance_m(query.coordinate, candidate.coordinate)
            allowances = (
                (query.coordinate.uncertainty_radius_m or 0)
                + (candidate.coordinate.uncertainty_radius_m or 0)
            )
            if distance > self.max_context_distance_m + allowances:
                conflicts.append("coordinate_distance")
        return tuple(sorted(conflicts))


def _identifiers_match(query: EntityQuery, candidate: EntityCandidate) -> bool:
    return any(
        key in candidate.identifiers and candidate.identifiers[key] == value
        for key, value in query.identifiers.items()
    )


def _normalize(value: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", ascii_value.lower())


def _similarity(label: str, candidate: EntityCandidate) -> float:
    normalized = _normalize(label)
    return max(
        SequenceMatcher(None, normalized, _normalize(value)).ratio()
        for value in (*candidate.entity.labels, *candidate.aliases)
    )


def _evidence_for_ids(
    candidates: tuple[EntityCandidate, ...], scores: tuple[CandidateScore, ...]
) -> tuple[str, ...]:
    identifiers = {score.entity_id for score in scores}
    return tuple(
        dict.fromkeys(
            fragment
            for candidate in candidates
            if candidate.entity.entity_id in identifiers
            for fragment in candidate.evidence_fragment_ids
        )
    )


def _conflict_decision(
    method: ResolutionMethod,
    scores: tuple[CandidateScore, ...],
    conflicts: tuple[str, ...],
    candidate: EntityCandidate,
) -> EntityResolutionDecision:
    return EntityResolutionDecision(
        status=ResolutionStatus.CONFLICT,
        method=method,
        candidates=scores,
        conflicts=conflicts,
        requires_human_review=True,
        supporting_evidence_fragment_ids=candidate.evidence_fragment_ids,
    )


def _empty_decision() -> EntityResolutionDecision:
    return EntityResolutionDecision(
        status=ResolutionStatus.NO_MATCH,
        method=ResolutionMethod.NONE,
        requires_human_review=False,
    )


__all__ = ["EntityResolver"]

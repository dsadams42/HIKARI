"""Deterministic project-guided query planning, ranking, and acquisition."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from hikari.acquisition.base import AcquisitionProvider
from hikari.acquisition.models import (
    RetrievalRequest,
    RetrievedArtifact,
    SearchCandidate,
    SearchRequest,
)
from hikari.resolution.models import Coordinate


class DiscoveryModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SpatialDiscoveryTarget(DiscoveryModel):
    """Immutable approved geographic target for one bounded follow-up round."""

    cell_id: str = Field(min_length=1)
    centroid: Coordinate
    bounds_wgs84: tuple[float, float, float, float]
    required_attributes: tuple[str, ...] = ()
    geographic_label: str | None = None


class DiscoveryObjective(DiscoveryModel):
    scientific_need: str = Field(min_length=1)
    terminology: tuple[str, ...] = Field(min_length=1)
    geographic_constraints: tuple[str, ...] = ()
    temporal_constraints: tuple[str, ...] = ()
    preferred_source_categories: tuple[str, ...] = ()
    preferred_domains: tuple[str, ...] = ()
    required_attributes: tuple[str, ...] = ()
    spatial_target: SpatialDiscoveryTarget | None = None
    max_queries: int = Field(default=3, ge=1, le=10)
    max_selected_sources: int = Field(default=5, ge=1, le=20)


class RankedSource(DiscoveryModel):
    uri: str
    title: str
    snippet: str
    source_category: str
    relevance_score: float
    authority_score: float
    selection_reasons: tuple[str, ...]


class DiscoveryResult(DiscoveryModel):
    objective: DiscoveryObjective
    queries: tuple[str, ...]
    ranked_candidates: tuple[RankedSource, ...]
    selected: tuple[RankedSource, ...]
    duplicate_uris: tuple[str, ...]


def spatial_bounds_label(
    bounds_wgs84: tuple[float, float, float, float],
) -> str:
    """Return a deterministic provider-readable label for an approved cell."""

    west, south, east, north = bounds_wgs84
    return (
        f"WGS84 bounds {west:.6f},{south:.6f} to "
        f"{east:.6f},{north:.6f}"
    )


class ScientificDiscoveryService:
    def __init__(self, provider: AcquisitionProvider) -> None:
        self.provider = provider

    def discover(self, objective: DiscoveryObjective) -> DiscoveryResult:
        queries = self._queries(objective)
        used_queries: list[str] = []
        candidates: list[SearchCandidate] = []
        for index, query in enumerate(queries[: objective.max_queries], start=1):
            used_queries.append(query)
            response = self.provider.search(
                SearchRequest(
                    request_id=f"discovery-search-{index}",
                    query=query,
                    limit=max(objective.max_selected_sources * 3, 5),
                )
            )
            candidates.extend(response.candidates)
            if response.candidates:
                break
        unique: dict[str, SearchCandidate] = {}
        duplicates: list[str] = []
        for candidate in candidates:
            if candidate.uri in unique:
                duplicates.append(candidate.uri)
            else:
                unique[candidate.uri] = candidate
        ranked = tuple(
            sorted(
                (self._rank(candidate, objective) for candidate in unique.values()),
                key=lambda item: (-item.relevance_score, -item.authority_score, item.uri),
            )
        )
        selected = tuple(
            candidate
            for candidate in ranked
            if candidate.relevance_score > 0
        )[: objective.max_selected_sources]
        return DiscoveryResult(
            objective=objective,
            queries=tuple(used_queries),
            ranked_candidates=ranked,
            selected=selected,
            duplicate_uris=tuple(sorted(set(duplicates))),
        )

    def acquire_selected(
        self, result: DiscoveryResult
    ) -> tuple[RetrievedArtifact, ...]:
        return tuple(
            self.provider.retrieve(
                RetrievalRequest(
                    request_id=f"discovery-retrieve-{index}", uri=source.uri
                )
            )
            for index, source in enumerate(result.selected, start=1)
        )

    @staticmethod
    def _queries(objective: DiscoveryObjective) -> tuple[str, ...]:
        geographic_constraints = list(objective.geographic_constraints)
        if (
            objective.spatial_target is not None
            and objective.spatial_target.geographic_label
            and objective.spatial_target.geographic_label
            not in geographic_constraints
        ):
            geographic_constraints.append(objective.spatial_target.geographic_label)
        core = " ".join(
            (*objective.terminology, *geographic_constraints)
        ).strip()
        values = [f"{core} official report".strip(), core]
        if objective.temporal_constraints:
            values.insert(
                1, f"{core} {' '.join(objective.temporal_constraints)}".strip()
            )
        return tuple(dict.fromkeys(value for value in values if value))

    @staticmethod
    def _rank(
        candidate: SearchCandidate, objective: DiscoveryObjective
    ) -> RankedSource:
        text = f"{candidate.title} {candidate.snippet}".lower()
        terms = {
            term.lower()
            for term in (
                *objective.terminology,
                *(
                    item
                    for item in objective.geographic_constraints
                    if objective.spatial_target is None
                    or item != objective.spatial_target.geographic_label
                ),
                *objective.required_attributes,
            )
            if term
        }
        hits = sum(bool(re.search(rf"\b{re.escape(term)}\b", text)) for term in terms)
        relevance = hits / len(terms) if terms else 0.0
        reasons: list[str] = []
        if hits:
            reasons.append(f"matched {hits} project terms")
        if candidate.source_category in objective.preferred_source_categories:
            relevance += 0.3
            reasons.append("preferred source category")
        domain = (urlparse(candidate.uri).hostname or "").lower()
        authority = 0.0
        if any(
            domain == preferred or domain.endswith("." + preferred)
            for preferred in objective.preferred_domains
        ):
            authority = 1.0
            relevance += 0.2
            reasons.append("preferred source domain")
        return RankedSource(
            uri=candidate.uri,
            title=candidate.title,
            snippet=candidate.snippet,
            source_category=candidate.source_category,
            relevance_score=relevance,
            authority_score=authority,
            selection_reasons=tuple(reasons),
        )


__all__ = [
    "DiscoveryObjective",
    "DiscoveryResult",
    "RankedSource",
    "ScientificDiscoveryService",
    "SpatialDiscoveryTarget",
    "spatial_bounds_label",
]

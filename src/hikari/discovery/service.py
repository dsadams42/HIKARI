"""Deterministic project-guided query planning, ranking, and acquisition."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

from hikari.acquisition.base import (
    AcquisitionBudgetExceeded,
    AcquisitionError,
    AcquisitionNotFound,
    AcquisitionProvider,
    AcquisitionProviderError,
)
from hikari.acquisition.models import (
    PublicRetrievalIntent,
    RetrievalRequest,
    RetrievedArtifact,
    SearchCandidate,
    SearchRequest,
    SearchTerminologySuggestion,
)
from hikari.discovery.terminology import contains_phrase, grounded_suggestions, localized_queries, normalized_text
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


class DerivationComponentNeed(DiscoveryModel):
    derived_attribute_id: str
    missing_attribute_ids: tuple[str, ...]
    entity_id: str | None = None
    known_context: dict[str, str] = Field(default_factory=dict)


class EntityDiscoveryTarget(DiscoveryModel):
    """Public identity and scope attached to an unresolved research row."""

    entity_id: str
    label: str = Field(min_length=1, max_length=160)
    aliases: tuple[str, ...] = Field(default=(), max_length=6)
    identity_context: dict[str, str] = Field(default_factory=dict)
    evidence_fragment_ids: tuple[str, ...] = ()


class DiscoveryObjective(DiscoveryModel):
    scientific_need: str = Field(min_length=1)
    terminology: tuple[str, ...] = Field(min_length=1)
    initial_terminology: tuple[Annotated[str, Field(min_length=1, max_length=160)], ...] = Field(
        default=(), max_length=12, description="Reviewed public search seed for the first collection round only.",
    )
    reviewed_entity_labels: dict[str, Annotated[str, Field(min_length=1, max_length=160)]] = Field(
        default_factory=dict, max_length=30, description="Public names for entities already in the approved coverage roster.",
    )
    geographic_constraints: tuple[str, ...] = ()
    temporal_constraints: tuple[str, ...] = ()
    preferred_source_categories: tuple[str, ...] = ()
    preferred_domains: tuple[str, ...] = ()
    regional_terms: tuple[str, ...] = ()
    required_attributes: tuple[str, ...] = ()
    derivation_needs: tuple[DerivationComponentNeed, ...] = ()
    spatial_target: SpatialDiscoveryTarget | None = None
    max_queries: int = Field(default=3, ge=1, le=10)
    max_selected_sources: int = Field(default=5, ge=1, le=20)
    scout_local_terminology: bool = False
    entity_target: EntityDiscoveryTarget | None = None
    expand_entity_discovery: bool = False
    public_retrieval_intent: PublicRetrievalIntent | None = None


_QUERY_FIELDS = ("terminology", "geography", "temporal", "attributes")
_QUERY_PLACEHOLDER = re.compile(r"\{(" + "|".join(_QUERY_FIELDS) + r")\}")
_QUERY_FIELDS_DESCRIPTION = ", ".join(f"{{{field}}}" for field in _QUERY_FIELDS)


class SearchProbePolicy(DiscoveryModel):
    """Ordered project-authored search variants for each discovery objective."""

    query_templates: tuple[Annotated[str, Field(min_length=1, max_length=500)], ...] = Field(
        min_length=1, max_length=10,
        description=(
            f"Literal query text with optional placeholders {_QUERY_FIELDS_DESCRIPTION}. "
            "The discovery objective supplies those values. Do not place custom task field names inside braces."
        ),
    )

    @field_validator("query_templates")
    @classmethod
    def validate_placeholders(cls, templates: tuple[str, ...]) -> tuple[str, ...]:
        for template in templates:
            if not template.strip():
                raise ValueError("search probe template must contain query text")
            if re.search(r"[{}]", _QUERY_PLACEHOLDER.sub("", template)):
                raise ValueError("search probe template contains an unsupported placeholder")
        return templates


class SearchProbeAttempt(DiscoveryModel):
    query: str = Field(min_length=1, max_length=500)
    outcome: Literal[
        "empty",
        "duplicate_only",
        "no_relevant_candidates",
        "relevant_candidates",
        "budget_exhausted",
        "provider_failure",
    ]
    candidate_count: int = Field(ge=0)
    new_candidate_uris: tuple[str, ...]
    duplicate_uris: tuple[str, ...]
    relevant_candidate_uris: tuple[str, ...]
    query_origin: Literal["standard", "local_terminology"] = "standard"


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
    search_probes: tuple[SearchProbeAttempt, ...] = ()
    has_untried_probes: bool = False
    targeted_reacquisition: bool = False
    terminology_suggestions: tuple[SearchTerminologySuggestion, ...] = ()


class DiscoveryNoSources(ValueError):
    """Discovery completed and its search history can be recorded without evidence."""

    def __init__(self, result: DiscoveryResult) -> None:
        super().__init__("scientific discovery found no evidence worth acquiring")
        self.result = result


class DiscoveryAcquisitionError(AcquisitionError):
    """Preserve probe history when a search or retrieval cannot finish."""

    def __init__(self, result: DiscoveryResult, cause: AcquisitionError) -> None:
        super().__init__(str(cause))
        self.result = result
        self.cause = cause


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

    def discover(
        self,
        objective: DiscoveryObjective,
        *,
        probe_policy: SearchProbePolicy | None = None,
        prior_probes: tuple[SearchProbeAttempt, ...] = (),
        prior_acquired_uris: tuple[str, ...] = (),
        max_acquisition_requests: int | None = None,
        max_acquisition_results: int | None = None,
        avoid_repeat: bool = False,
    ) -> DiscoveryResult:
        queries = (
            self._queries(objective)
            if probe_policy is None
            else self._probe_queries(objective, probe_policy, prior_probes)
        )
        regional_query = ""
        if objective.regional_terms:
            target = objective.entity_target
            identity = (target.label, *objective.terminology) if target is not None else ()
            regional_query = " ".join(dict.fromkeys((*identity, *objective.regional_terms,
                *self._geography(objective), *objective.temporal_constraints)))
            if len(regional_query) <= 500:
                queries = tuple(dict.fromkeys((regional_query, *queries)))
        if avoid_repeat:
            attempted = {normalized_text(item.query) for item in prior_probes}
            queries = tuple(query for query in queries if normalized_text(query) not in attempted)
        max_queries = objective.max_queries
        max_selected_sources = objective.max_selected_sources
        request_capacity = result_capacity = 0
        if queries:
            tracker = self.provider.budget
            request_capacity = tracker.remaining_requests
            if max_acquisition_requests is not None:
                request_capacity = min(request_capacity, max_acquisition_requests)
            if request_capacity < 2:
                raise AcquisitionBudgetExceeded(
                    "scientific discovery requires budget for search and retrieval"
                )
            result_capacity = tracker.remaining_results
            if max_acquisition_results is not None:
                result_capacity = min(result_capacity, max_acquisition_results)
            if result_capacity <= 0:
                raise AcquisitionBudgetExceeded("acquisition result budget exhausted")
            max_queries = min(max_queries, request_capacity - 1)
        used_queries: list[str] = []
        search_probes: list[SearchProbeAttempt] = []
        search_error: AcquisitionError | None = None
        suggestions: tuple[SearchTerminologySuggestion, ...] = ()
        unique: dict[str, RankedSource] = {}
        duplicates: set[str] = set()
        seen_uris = (
            set(prior_acquired_uris)
            if probe_policy is not None or avoid_repeat or objective.public_retrieval_intent is not None
            else set()
        )
        queued = [(query, objective.regional_terms if query == regional_query else ()) for query in queries]
        known_queries = {normalized_text(query) for query in queries}
        known_queries.update(normalized_text(item.query) for item in prior_probes)
        for index in range(1, max_queries + 1):
            if not queued or result_capacity <= 0:
                break
            query, local_terms = queued.pop(0)
            limit = min(max(objective.max_selected_sources * 3, 5), result_capacity)
            seeds = (
                tuple(term for term in objective.terminology if len(term) <= 160 and contains_phrase(query, term))[:12]
                if index == 1 and objective.scout_local_terminology else ()
            )
            used_queries.append(query)
            try:
                response = self.provider.search(
                    SearchRequest(
                        request_id=f"discovery-search-{index}",
                        query=query,
                        limit=limit,
                        terminology_seeds=seeds,
                    )
                )
            except AcquisitionError as exc:
                search_error = exc
                search_probes.append(
                    SearchProbeAttempt(
                        query=query,
                        outcome=(
                            "budget_exhausted"
                            if isinstance(exc, AcquisitionBudgetExceeded)
                            else "provider_failure"
                        ),
                        candidate_count=0,
                        new_candidate_uris=(),
                        duplicate_uris=(),
                        relevant_candidate_uris=(),
                        query_origin="local_terminology" if local_terms else "standard",
                    )
                )
                break
            result_capacity -= len(response.candidates)
            new_sources: list[RankedSource] = []
            probe_duplicates: set[str] = set()
            for candidate in response.candidates:
                if candidate.uri in seen_uris:
                    probe_duplicates.add(candidate.uri)
                    previous = unique.get(candidate.uri)
                    if not local_terms or previous is None or previous.relevance_score > 0:
                        continue
                seen_uris.add(candidate.uri)
                ranked_source = self._rank(candidate, objective, local_terms=local_terms)
                if candidate.uri in probe_duplicates and ranked_source.relevance_score <= 0:
                    continue
                unique[candidate.uri] = ranked_source
                new_sources.append(ranked_source)
            duplicates.update(probe_duplicates)
            relevant_uris = tuple(
                source.uri for source in new_sources if source.relevance_score > 0
            )
            if not response.candidates:
                outcome = "empty"
            elif not new_sources:
                outcome = "duplicate_only"
            elif not relevant_uris:
                outcome = "no_relevant_candidates"
            else:
                outcome = "relevant_candidates"
            search_probes.append(
                SearchProbeAttempt(
                    query=query,
                    outcome=outcome,
                    candidate_count=len(response.candidates),
                    new_candidate_uris=tuple(source.uri for source in new_sources if source.uri not in probe_duplicates),
                    duplicate_uris=tuple(sorted(probe_duplicates)),
                    relevant_candidate_uris=relevant_uris,
                    query_origin="local_terminology" if local_terms else "standard",
                )
            )
            local_variants = []
            if seeds:
                suggestions = grounded_suggestions(response, seeds)
                if index < max_queries and result_capacity > 0:
                    for variant, terms in localized_queries(
                        objective.terminology, (*self._geography(objective), *self._identity_labels(objective)[:1]),
                        objective.temporal_constraints, suggestions,
                    ):
                        normalized = normalized_text(variant)
                        if normalized not in known_queries:
                            known_queries.add(normalized)
                            local_variants.append((variant, terms))
                    queued[:0] = local_variants
            if probe_policy is None and objective.entity_target is None and relevant_uris and not local_variants:
                break
        ranked = tuple(
            sorted(
                unique.values(),
                key=lambda item: (-item.relevance_score, -item.authority_score, item.uri),
            )
        )
        max_selected_sources = min(max_selected_sources, max(0, request_capacity - len(used_queries)))
        selected = tuple(
            candidate
            for candidate in ranked
            if candidate.relevance_score > 0
        )[:max_selected_sources]
        result = DiscoveryResult(
            objective=objective,
            queries=tuple(used_queries),
            ranked_candidates=ranked,
            selected=selected,
            duplicate_uris=tuple(sorted(duplicates)),
            search_probes=tuple(search_probes),
            has_untried_probes=(
                (probe_policy is not None or avoid_repeat) and any(not terms for _, terms in queued)
            ),
            terminology_suggestions=suggestions,
        )
        if search_error is not None:
            raise DiscoveryAcquisitionError(result, search_error) from search_error
        return result

    def targeted_reacquisition(
        self, objective: DiscoveryObjective, uri: str, unresolved_attributes: tuple[str, ...], *,
        publisher: str = "unknown",
    ) -> DiscoveryResult:
        """Select a previously acquired source for one scoped missing-field request."""
        intent = objective.public_retrieval_intent
        if not self.provider.supports_targeted_retrieval or not intent or not unresolved_attributes:
            raise ValueError("targeted reacquisition requires supported and reviewed public intent")
        updated_intent = PublicRetrievalIntent.model_validate({
            **intent.model_dump(), "unresolved_attributes": unresolved_attributes,
        })
        targeted_objective = objective.model_copy(update={"public_retrieval_intent": updated_intent})
        source = RankedSource(
            uri=uri, title="", snippet="", source_category=publisher, relevance_score=1, authority_score=0,
            selection_reasons=("previously acquired source for unresolved public attribute",),
        )
        return DiscoveryResult(
            objective=targeted_objective, queries=(), ranked_candidates=(source,), selected=(source,),
            duplicate_uris=(), targeted_reacquisition=True,
        )

    def acquire_selected(
        self, result: DiscoveryResult, *,
        staged: dict[str, RetrievedArtifact] | None = None,
        on_retrieved: Callable[[str, RetrievedArtifact], None] | None = None,
    ) -> tuple[RetrievedArtifact, ...]:
        acquired = []
        last_failure: AcquisitionError | None = None
        for index, source in enumerate(result.selected, start=1):
            artifact = (staged or {}).get(source.uri)
            if artifact is None:
                try:
                    artifact = self.provider.retrieve(RetrievalRequest(
                        request_id=f"discovery-retrieve-{index}", uri=source.uri,
                        intent=result.objective.public_retrieval_intent,
                        targeted_follow_up=result.targeted_reacquisition,
                    ))
                except (AcquisitionNotFound, AcquisitionProviderError) as exc:
                    # Retrieval events retain each provider failure. An unavailable item
                    # does not invalidate another candidate's accessible evidence.
                    last_failure = exc
                    continue
                except AcquisitionError as exc:
                    if not result.search_probes and not result.targeted_reacquisition:
                        raise
                    raise DiscoveryAcquisitionError(result, exc) from exc
                if on_retrieved is not None:
                    on_retrieved(source.uri, artifact)
            acquired.append(artifact)
        if not acquired and last_failure is not None:
            if not result.search_probes and not result.targeted_reacquisition:
                raise last_failure
            raise DiscoveryAcquisitionError(result, last_failure) from last_failure
        return tuple(acquired)

    @staticmethod
    def _geography(objective: DiscoveryObjective) -> tuple[str, ...]:
        geographic_constraints = list(objective.geographic_constraints)
        if (
            objective.spatial_target is not None
            and objective.spatial_target.geographic_label
            and objective.spatial_target.geographic_label
            not in geographic_constraints
        ):
            geographic_constraints.append(objective.spatial_target.geographic_label)
        return tuple(geographic_constraints)

    @classmethod
    def _queries(cls, objective: DiscoveryObjective) -> tuple[str, ...]:
        if objective.entity_target is not None:
            scope = tuple(dict.fromkeys((*cls._geography(objective), *objective.temporal_constraints)))
            variants = []
            for label in cls._identity_labels(objective):
                core = " ".join((label, *objective.terminology, *scope))
                variants.extend((f"{core} official report", core))
            return tuple(dict.fromkeys(query for query in variants if len(query) <= 500))
        core = " ".join(
            (*objective.terminology, *cls._geography(objective))
        ).strip()
        values = [f"{core} official report".strip(), core]
        scientific_constraints = tuple(dict.fromkeys(
            value for need in objective.derivation_needs for value in need.known_context.values()
        ))
        if scientific_constraints:
            values.insert(1, f"{core} {' '.join(scientific_constraints)}".strip())
        if objective.temporal_constraints:
            values.insert(
                1, f"{core} {' '.join(objective.temporal_constraints)}".strip()
            )
        if objective.expand_entity_discovery:
            scoped_core = " ".join((core, *objective.temporal_constraints))
            values = [f"{scoped_core} {term}" for term in ("official report", "inventory", "catalog", "directory", "survey")]
            values.insert(1, scoped_core)
            values = [query for query in values if len(query) <= 500]
        return tuple(dict.fromkeys(value for value in values if value))

    @staticmethod
    def _identity_labels(objective: DiscoveryObjective) -> tuple[str, ...]:
        target = objective.entity_target
        return (target.label, *target.aliases) if target is not None else ()

    @classmethod
    def _probe_queries(
        cls,
        objective: DiscoveryObjective,
        policy: SearchProbePolicy,
        prior_probes: tuple[SearchProbeAttempt, ...],
    ) -> tuple[str, ...]:
        terms = {
            "terminology": " ".join(objective.terminology),
            "geography": " ".join(cls._geography(objective)),
            "temporal": " ".join(objective.temporal_constraints),
            "attributes": " ".join(objective.required_attributes),
        }
        seen = {probe.query for probe in prior_probes}
        queries: list[str] = []
        for template in policy.query_templates:
            rendered = _QUERY_PLACEHOLDER.sub(lambda match: terms[match[1]], template)
            if objective.entity_target is not None:
                required = (objective.entity_target.label, *objective.terminology,
                            *cls._geography(objective), *objective.temporal_constraints)
                missing = (value for value in required if not contains_phrase(rendered, value))
                rendered = " ".join((*missing, rendered))
            elif objective.expand_entity_discovery:
                scope = (*cls._geography(objective), *objective.temporal_constraints)
                missing = (value for value in scope if not contains_phrase(rendered, value))
                rendered = " ".join((rendered, *missing))
            query = " ".join(rendered.split())
            bounded = objective.entity_target is not None or objective.expand_entity_discovery
            if query and query not in seen and (not bounded or len(query) <= 500):
                queries.append(query)
                seen.add(query)
        return tuple(queries)

    @staticmethod
    def _rank(
        candidate: SearchCandidate, objective: DiscoveryObjective, *, local_terms: tuple[str, ...] = (),
    ) -> RankedSource:
        text = f"{candidate.title} {candidate.snippet}".lower()
        terms = {
            term.lower()
            for term in (
                *(local_terms or objective.terminology),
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
        hits = sum(contains_phrase(text, term) for term in terms)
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
        if not reasons:
            reasons.append("no project terms or source preferences matched")
        labels = ScientificDiscoveryService._identity_labels(objective)
        if labels and not any(contains_phrase(text, label) for label in labels):
            relevance = 0.0
            reasons.append("no targeted entity name matched")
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
    "DiscoveryAcquisitionError",
    "DiscoveryNoSources",
    "DiscoveryObjective",
    "DiscoveryResult",
    "RankedSource",
    "ScientificDiscoveryService",
    "SearchProbeAttempt",
    "SearchProbePolicy",
    "SpatialDiscoveryTarget",
    "spatial_bounds_label",
]

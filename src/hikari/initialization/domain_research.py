"""Bounded methods and domain evidence collection for reviewed induction."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError, model_validator

from hikari.acquisition.base import AcquisitionError, AcquisitionProvider
from hikari.acquisition.models import RetrievalRequest, SearchRequest
from hikari.discovery.regional import PublicPhrase, Publisher, RegionalDiscoveryPolicy, RegionalSearchProfile, TaskPath
from hikari.discovery.terminology import grounded_suggestions, normalized_text

MAX_RESEARCH_LOCALITIES = 3
SEARCH_RESULT_LIMIT = 2
MAX_ARM_BYTES = 65536
MAX_ARM_REQUESTS = 1 + SEARCH_RESULT_LIMIT
MAX_DOMAIN_REQUESTS = (MAX_ARM_REQUESTS * 2 + 1) * MAX_RESEARCH_LOCALITIES
MAX_DOMAIN_RESULTS = SEARCH_RESULT_LIMIT * 3 * MAX_RESEARCH_LOCALITIES
MAX_DOMAIN_BYTES = MAX_ARM_BYTES * 2 * MAX_RESEARCH_LOCALITIES
Language = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,2}$")]
AttributeId = Annotated[str, StringConstraints(min_length=1, max_length=80, pattern=r"^[\w][\w.-]*$")]
_PUBLIC_PHRASE = TypeAdapter(PublicPhrase)


class PublicLocality(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    place: PublicPhrase
    language: Language
    search_terms: tuple[PublicPhrase, ...] = Field(default=(), max_length=4)


class PublicResearchScope(BaseModel):
    """Values explicitly supplied by the operator for public research queries."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    topic: PublicPhrase
    target_fields: tuple[AttributeId, ...] = Field(min_length=1, max_length=20)
    publisher_domains: tuple[Publisher, ...] = Field(min_length=1, max_length=12)
    localities: tuple[PublicLocality, ...] = Field(default=(), max_length=MAX_RESEARCH_LOCALITIES)
    task_parameter: TaskPath | None = None

    @model_validator(mode="after")
    def validate_scope(self) -> PublicResearchScope:
        if len(set(self.target_fields)) != len(self.target_fields):
            raise ValueError("Research fields must be unique.")
        if len({normalized_text(item.place) for item in self.localities}) != len(self.localities):
            raise ValueError("Research localities must be unique.")
        if len(self.localities) > 1 and not self.task_parameter:
            raise ValueError("Bind multiple localities to a geographic task parameter.")
        if not self.localities and self.task_parameter:
            raise ValueError("A geographic task parameter requires a locality.")
        return self


class DomainEvidenceClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    source_id: str = Field(pattern=r"^domain-[0-9]+$")
    field: AttributeId
    quote: str = Field(min_length=12, max_length=460)
    reason: str = Field(min_length=1, max_length=600)


def _publisher(uri: str, domains: tuple[str, ...]) -> str | None:
    try:
        parts = urlsplit(uri)
    except ValueError:
        return None
    host = parts.hostname
    if parts.scheme != "https" or not host or parts.username or len(uri) > 1500:
        return None
    if any(host == domain or host.endswith("." + domain) for domain in domains):
        return host
    return None


def _arm(
    provider: AcquisitionProvider, *, query: str, arm_id: str, domains: tuple[str, ...],
    sources: list[dict[str, Any]], current_scope: Callable[[], None],
) -> dict[str, Any]:
    record: dict[str, Any] = {"query": query, "request_limit": MAX_ARM_REQUESTS, "result_limit": SEARCH_RESULT_LIMIT,
                             "byte_limit": MAX_ARM_BYTES, "source_ids": [], "status": "searched"}
    requests_before = provider.budget.requests
    with provider.budget.limit(requests=MAX_ARM_REQUESTS, results=SEARCH_RESULT_LIMIT, bytes_=MAX_ARM_BYTES):
        current_scope()
        response = None
        try:
            response = provider.search(SearchRequest(request_id=arm_id, query=query, limit=SEARCH_RESULT_LIMIT,
                                                     publisher_domains=domains))
        except AcquisitionError:
            record["status"] = "search_unavailable"
        if response:
            current_scope()
            record["provider"] = response.provider
            seen: set[str] = set()
            for item in response.candidates[:SEARCH_RESULT_LIMIT]:
                publisher = _publisher(item.uri, domains)
                if publisher is None or item.uri in seen:
                    continue
                seen.add(item.uri)
                source_id = f"domain-{len(sources) + 1}"
                source = {"source_id": source_id, "uri": item.uri, "title": item.title[:240],
                          "search_excerpt": item.snippet[:600], "status": "search_lead", "publisher": publisher}
                sources.append(source)
                record["source_ids"].append(source_id)
                current_scope()
                try:
                    artifact = provider.retrieve(RetrievalRequest(request_id=f"{arm_id}-{source_id}", uri=item.uri))
                except AcquisitionError:
                    artifact = None
                if artifact is None or artifact.uri != item.uri:
                    source["status"] = "retrieval_unavailable"
                    record["status"] = "partial_retrieval"
                    continue
                current_scope()
                source.update(status="retrieved", content_sha256=artifact.content_hash,
                              representation="model_mediated" if artifact.provider == "codex-web" else "returned_source",
                              excerpt=artifact.content[:6400].decode("utf-8", errors="replace"))
                if artifact.provider == "codex-web":
                    metadata = artifact.provider_metadata
                    source["web_search_observed"] = bool(metadata.get("web_search_events"))
                    source["citations"] = [citation["excerpt"][:1500] for citation in metadata.get("citations", ())
                        if citation.get("uri", "").rstrip("/") == item.uri.rstrip("/") and citation.get("excerpt")][:6]
    record["requests"] = provider.budget.requests - requests_before
    return record


def _scout(
    provider: AcquisitionProvider, scope: PublicResearchScope, locality: PublicLocality, *,
    query: str, arm_id: str, current_scope: Callable[[], None],
) -> dict[str, Any]:
    current_scope()
    try:
        response = provider.search(SearchRequest(request_id=arm_id, query=query, limit=SEARCH_RESULT_LIMIT,
            terminology_seeds=(scope.topic,), publisher_domains=scope.publisher_domains))
    except AcquisitionError:
        return {"status": "unavailable", "query": query, "suggestions": []}
    current_scope()
    vocabulary = []
    for item in grounded_suggestions(response, (scope.topic,)):
        if (item.language.split("-")[0] != locality.language.split("-")[0]
                or item.role not in {"target_concept", "target_measurement"}
                or _publisher(item.source_uri, scope.publisher_domains) is None):
            continue
        try:
            _PUBLIC_PHRASE.validate_python(item.term)
        except ValidationError:
            continue
        vocabulary.append(item.model_dump(mode="json"))
        if len(vocabulary) == 4:
            break
    return {"status": "searched", "query": query, "suggestions": vocabulary}


def collect_domain_sources(
    provider: AcquisitionProvider | None, scope: PublicResearchScope, *, current_scope: Callable[[], None],
) -> dict[str, Any]:
    """Create only bounded, public queries from explicitly shared scope and cited local vocabulary."""
    sources: list[dict[str, Any]] = []
    report = {"mode": provider.evidence_route if provider is not None else "unavailable", "sources": sources,
              "comparisons": [], "domain_search": None}
    if provider is None:
        return report
    with provider.budget.limit(requests=MAX_DOMAIN_REQUESTS, results=MAX_DOMAIN_RESULTS, bytes_=MAX_DOMAIN_BYTES):
        if not scope.localities:
            report["domain_search"] = _arm(provider, query=f"{scope.topic} official documentation", arm_id="domain-search",
                domains=scope.publisher_domains, sources=sources, current_scope=current_scope)
        for number, locality in enumerate(scope.localities, 1):
            baseline = f"{scope.topic} {locality.place}"
            terms = locality.search_terms
            scout = None
            if not terms:
                scout = _scout(provider, scope, locality, query=baseline, arm_id=f"domain-{number}-scout",
                               current_scope=current_scope)
                terms = tuple(dict.fromkeys(item["term"] for item in scout["suggestions"]))
            generic = _arm(provider, query=baseline, arm_id=f"domain-{number}-generic", sources=sources,
                           domains=scope.publisher_domains, current_scope=current_scope)
            localized_query = " ".join((*terms, locality.place))
            if terms and len(localized_query) <= 500 and normalized_text(localized_query) != normalized_text(baseline):
                localized = _arm(provider, query=localized_query, arm_id=f"domain-{number}-localized", sources=sources,
                                     domains=scope.publisher_domains, current_scope=current_scope)
            else:
                localized = {"query": "", "status": "local_vocabulary_missing", "source_ids": [], "requests": 0,
                             "request_limit": MAX_ARM_REQUESTS, "result_limit": SEARCH_RESULT_LIMIT, "byte_limit": MAX_ARM_BYTES}
            report["comparisons"].append({"place": locality.place, "language": locality.language, "local_terms": list(terms),
                                          "vocabulary_scout": scout, "generic": generic, "localized": localized})
    return report


def assess_domain_research(
    report: dict[str, Any], scope: PublicResearchScope, judgments: Iterable[dict[str, Any] | DomainEvidenceClaim],
) -> tuple[dict[str, Any], RegionalDiscoveryPolicy | None]:
    """Count bounded model judgments only when their source and literal quote are verifiable."""
    sources = {item["source_id"]: item for item in report["sources"]}
    accepted: dict[str, dict[str, DomainEvidenceClaim]] = defaultdict(dict)
    fields_by_hash: dict[str, set[str]] = defaultdict(set)
    rejected = 0
    for item in judgments:
        claim = DomainEvidenceClaim.model_validate(item)
        source = sources.get(claim.source_id, {})
        quote = normalized_text(claim.quote)
        if (claim.field not in scope.target_fields or source.get("status") != "retrieved"
                or not quote or quote not in normalized_text(source["excerpt"])):
            rejected += 1
            continue
        if source["representation"] == "model_mediated" and (not source["web_search_observed"]
                or not any(quote in normalized_text(excerpt) for excerpt in source["citations"])):
            rejected += 1
            continue
        accepted[claim.source_id][claim.field] = claim
        fields_by_hash[source["content_sha256"]].add(claim.field)

    def score(arm: dict) -> dict:
        supporting_ids = {}
        for identifier in arm["source_ids"]:
            digest = sources[identifier].get("content_sha256")
            if digest in fields_by_hash:
                supporting_ids.setdefault(digest, identifier)
        return {**arm, "supporting_sources": len(supporting_ids),
                "supported_fields": sorted({field for digest in supporting_ids for field in fields_by_hash[digest]}),
                "supporting_source_ids": list(supporting_ids.values())}

    comparisons, profiles = [], []
    for row in report["comparisons"]:
        generic, localized = score(row["generic"]), score(row["localized"])
        chosen_arm = max((("generic", generic), ("localized", localized)), key=lambda pair: (
            len(pair[1]["supported_fields"]), pair[1]["supporting_sources"],
        ))[0]
        selected = localized if chosen_arm == "localized" else generic
        viable = (generic["status"] == localized["status"] == "searched" and selected["supporting_sources"] > 0)
        comparisons.append({**row, "generic": generic, "localized": localized,
                            "selected_arm": chosen_arm if viable else None})
        if viable:
            profiles.append(RegionalSearchProfile(place=row["place"], language=row["language"],
                search_terms=tuple(row["local_terms"] if chosen_arm == "localized" else (scope.topic,)),
                preferred_domains=tuple(dict.fromkeys(sources[item]["publisher"] for item in selected["supporting_source_ids"]))))

    ordinary = score(report["domain_search"]) if report.get("domain_search") is not None else None
    verified = (len(profiles) == len(scope.localities) if scope.localities else bool(ordinary and ordinary["supporting_sources"]))
    status = ("verified_replay" if report["mode"] == "replay" else "verified_provider_sample") if verified else "insufficient_evidence"
    policy = RegionalDiscoveryPolicy(task_parameter=scope.task_parameter, profiles=tuple(profiles)) if verified and profiles else None
    return {**report, "status": status, "scope": scope.model_dump(mode="json"), "comparisons": comparisons,
            "domain_search": ordinary, "rejected_claims": rejected,
            "field_support": [item.model_dump(mode="json") for fields in accepted.values() for item in fields.values()]}, policy

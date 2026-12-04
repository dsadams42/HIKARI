"""Bounded live review of cited historical demonstration sources."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from enum import StrEnum
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from hikari.acquisition.base import (
    AcquisitionDenied,
    AcquisitionError,
    AcquisitionProvider,
)
from hikari.acquisition.models import RetrievalRequest, RetrievedArtifact, SearchRequest
from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.demonstrations.models import DatasetPartition
from hikari.demonstrations.sources import (
    HistoricalClaimLink,
    HistoricalClaimReviewStatus,
    HistoricalSource,
    HistoricalSourcePacket,
    SourceFidelity,
)
from hikari.evidence.models import ArtifactType
from hikari.evidence.store import ArtifactStore


class SourceReviewModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceRecheckStatus(StrEnum):
    RETRIEVED = "retrieved"
    HUMAN_REVIEW_REQUIRED = "human_review_required"
    RETRIEVAL_FAILED = "retrieval_failed"


class ClaimQuoteReview(SourceReviewModel):
    claim_id: str = Field(pattern=IDENTIFIER_PATTERN)
    quote_located: bool | None = None
    review_status: HistoricalClaimReviewStatus


class HistoricalSourceRecheck(SourceReviewModel):
    recheck_id: str = Field(pattern=IDENTIFIER_PATTERN)
    source_id: str = Field(pattern=IDENTIFIER_PATTERN)
    uri: str
    provider: str
    status: SourceRecheckStatus
    fidelity: SourceFidelity
    reviewed_at: datetime
    content_artifact_id: str | None = None
    content_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    media_type: str | None = None
    quote_reviews: tuple[ClaimQuoteReview, ...] = ()
    error_category: str | None = None


class ReplacementSourceCandidate(SourceReviewModel):
    candidate_id: str = Field(pattern=IDENTIFIER_PATTERN)
    source_ids: tuple[str, ...] = Field(min_length=1)
    uri: str
    title: str = ""
    snippet: str = ""
    provider: str
    review_status: HistoricalClaimReviewStatus = (
        HistoricalClaimReviewStatus.HUMAN_REVIEW_REQUIRED
    )


class HistoricalSourceReview(SourceReviewModel):
    schema_version: int = 1
    provider: str
    reviewed_at: datetime
    rechecks: tuple[HistoricalSourceRecheck, ...]
    replacement_candidates: tuple[ReplacementSourceCandidate, ...] = ()


def _identifier(prefix: str, material: str) -> str:
    return f"{prefix}-{hashlib.sha256(material.encode('utf-8')).hexdigest()[:20]}"


def _normalized(value: str) -> str:
    return " ".join(value.casefold().split())


def _quote_reviews(
    claims: tuple[HistoricalClaimLink, ...],
    content: bytes,
    *,
    provisional: bool,
) -> tuple[ClaimQuoteReview, ...]:
    text = _normalized(content.decode("utf-8", errors="replace"))
    results: list[ClaimQuoteReview] = []
    for claim in claims:
        located = (
            _normalized(claim.supporting_quote) in text
            if claim.supporting_quote
            else None
        )
        if provisional:
            status = HistoricalClaimReviewStatus.HUMAN_REVIEW_REQUIRED
        elif located is True:
            status = HistoricalClaimReviewStatus.VERIFIED_IN_SNAPSHOT
        elif located is False:
            status = HistoricalClaimReviewStatus.NOT_LOCATED
        else:
            status = HistoricalClaimReviewStatus.UNREVIEWED
        results.append(
            ClaimQuoteReview(
                claim_id=claim.claim_id,
                quote_located=located,
                review_status=status,
            )
        )
    return tuple(results)


def _artifact_type(media_type: str) -> ArtifactType:
    if media_type in {"text/html", "text/markdown"}:
        return ArtifactType.WEBPAGE
    if media_type.startswith("image/"):
        return ArtifactType.IMAGE
    return ArtifactType.DOCUMENT


def _search_query(
    source: HistoricalSource, claims: tuple[HistoricalClaimLink, ...]
) -> tuple[str, tuple[str, ...]]:
    parsed = urlparse(source.cited_uri)
    domain = parsed.hostname or ""
    terms = list(
        dict.fromkeys(
            re.sub(r"\s+", " ", value).strip()
            for claim in claims
            for value in (claim.observation_id, claim.field_name)
            if value.strip()
        )
    )[:4]
    query = " ".join([f"site:{domain}", *[f'"{term[:100]}"' for term in terms]])
    return query[:500], ((domain,) if domain else ())


class HistoricalSourceReviewer:
    def __init__(
        self,
        provider: AcquisitionProvider,
        store: ArtifactStore,
        *,
        partition: DatasetPartition = DatasetPartition.ADAPTATION,
        retrieval_cache: dict[str, RetrievedArtifact | AcquisitionError] | None = None,
    ) -> None:
        self.provider = provider
        self.store = store
        self.partition = partition
        self.retrieval_cache = retrieval_cache if retrieval_cache is not None else {}

    def _retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
        cached = self.retrieval_cache.get(request.uri)
        if isinstance(cached, AcquisitionError):
            raise cached
        if cached is not None:
            return cached
        try:
            retrieved = self.provider.retrieve(request)
        except AcquisitionDenied:
            raise
        except AcquisitionError as exc:
            self.retrieval_cache[request.uri] = exc
            raise
        self.retrieval_cache[request.uri] = retrieved
        return retrieved

    def review(
        self,
        packet: HistoricalSourcePacket,
        *,
        allow_search: bool = True,
    ) -> HistoricalSourceReview:
        if self.partition is not DatasetPartition.ADAPTATION:
            raise ValueError("live source review is restricted to the adaptation partition")
        reviewed_at = datetime.now(UTC)
        sources_by_uri: dict[str, list[HistoricalSource]] = {}
        for source in packet.sources:
            sources_by_uri.setdefault(source.cited_uri, []).append(source)
        claims_by_source: dict[str, tuple[HistoricalClaimLink, ...]] = {
            source.source_id: tuple(
                claim for claim in packet.claims if claim.source_id == source.source_id
            )
            for source in packet.sources
        }

        rechecks: list[HistoricalSourceRecheck] = []
        replacements: list[ReplacementSourceCandidate] = []
        for uri, sources in sources_by_uri.items():
            request_id = _identifier("historical-retrieve", uri)
            try:
                retrieved = self._retrieve(
                    RetrievalRequest(request_id=request_id, uri=uri, formats=("markdown",))
                )
            except AcquisitionDenied:
                raise
            except AcquisitionError as exc:
                for source in sources:
                    rechecks.append(
                        HistoricalSourceRecheck(
                            recheck_id=_identifier("recheck", f"{source.source_id}:failed"),
                            source_id=source.source_id,
                            uri=uri,
                            provider=type(self.provider).__name__,
                            status=SourceRecheckStatus.RETRIEVAL_FAILED,
                            fidelity=SourceFidelity.MODEL_MEDIATED_PROVISIONAL,
                            reviewed_at=reviewed_at,
                            quote_reviews=tuple(
                                ClaimQuoteReview(
                                    claim_id=claim.claim_id,
                                    review_status=HistoricalClaimReviewStatus.RETRIEVAL_FAILED,
                                )
                                for claim in claims_by_source[source.source_id]
                            ),
                            error_category=type(exc).__name__,
                        )
                    )
                if allow_search:
                    replacements.extend(
                        self._find_replacements(sources, claims_by_source, reviewed_at)
                    )
                continue
            rechecks.extend(
                self._successful_rechecks(
                    sources,
                    claims_by_source,
                    retrieved,
                    reviewed_at,
                )
            )
        provider_name = (
            rechecks[0].provider if rechecks else type(self.provider).__name__
        )
        return HistoricalSourceReview(
            provider=provider_name,
            reviewed_at=reviewed_at,
            rechecks=tuple(rechecks),
            replacement_candidates=tuple(replacements),
        )

    def _successful_rechecks(
        self,
        sources: list[HistoricalSource],
        claims_by_source: dict[str, tuple[HistoricalClaimLink, ...]],
        retrieved: RetrievedArtifact,
        reviewed_at: datetime,
    ) -> tuple[HistoricalSourceRecheck, ...]:
        provisional = retrieved.provider == "codex-web"
        fidelity = (
            SourceFidelity.MODEL_MEDIATED_PROVISIONAL
            if provisional
            else SourceFidelity.NORMALIZED_SOURCE
        )
        artifact = self.store.put_bytes(
            retrieved.content,
            source_uri=retrieved.uri,
            artifact_type=_artifact_type(retrieved.media_type),
            media_type=retrieved.media_type,
            metadata={
                "historical_source_recheck": True,
                "provider": retrieved.provider,
                "fidelity": fidelity.value,
                "provider_metadata": retrieved.provider_metadata,
            },
        )
        return tuple(
            HistoricalSourceRecheck(
                recheck_id=_identifier(
                    "recheck", f"{source.source_id}:{retrieved.content_hash}"
                ),
                source_id=source.source_id,
                uri=source.cited_uri,
                provider=retrieved.provider,
                status=(
                    SourceRecheckStatus.HUMAN_REVIEW_REQUIRED
                    if provisional
                    else SourceRecheckStatus.RETRIEVED
                ),
                fidelity=fidelity,
                reviewed_at=reviewed_at,
                content_artifact_id=artifact.artifact_id,
                content_hash=retrieved.content_hash,
                media_type=retrieved.media_type,
                quote_reviews=_quote_reviews(
                    claims_by_source[source.source_id],
                    retrieved.content,
                    provisional=provisional,
                ),
            )
            for source in sources
        )

    def _find_replacements(
        self,
        sources: list[HistoricalSource],
        claims_by_source: dict[str, tuple[HistoricalClaimLink, ...]],
        reviewed_at: datetime,
    ) -> tuple[ReplacementSourceCandidate, ...]:
        del reviewed_at
        source = sources[0]
        all_claims = tuple(
            claim
            for item in sources
            for claim in claims_by_source[item.source_id]
        )
        query, domains = _search_query(source, all_claims)
        try:
            response = self.provider.search(
                SearchRequest(
                    request_id=_identifier("historical-search", source.cited_uri),
                    query=query,
                    limit=5,
                    publisher_domains=domains,
                )
            )
        except AcquisitionDenied:
            raise
        except AcquisitionError:
            return ()
        source_ids = tuple(item.source_id for item in sources)
        return tuple(
            ReplacementSourceCandidate(
                candidate_id=_identifier(
                    "candidate", f"{source.cited_uri}:{candidate.uri}"
                ),
                source_ids=source_ids,
                uri=candidate.uri,
                title=candidate.title[:500],
                snippet=candidate.snippet[:2000],
                provider=response.provider,
            )
            for candidate in response.candidates
            if candidate.uri.rstrip("/") != source.cited_uri.rstrip("/")
        )


__all__ = [
    "ClaimQuoteReview",
    "HistoricalSourceRecheck",
    "HistoricalSourceReview",
    "HistoricalSourceReviewer",
    "ReplacementSourceCandidate",
    "SourceRecheckStatus",
]

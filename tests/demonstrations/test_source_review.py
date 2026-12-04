from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from hikari.acquisition.base import (
    AcquisitionDenied,
    AcquisitionProvider,
    AcquisitionProviderError,
)
from hikari.acquisition.models import (
    AcquisitionBudget,
    AcquisitionMode,
    RetrievalRequest,
    RetrievedArtifact,
    SearchCandidate,
    SearchRequest,
    SearchResponse,
)
from hikari.demonstrations.models import DatasetPartition
from hikari.demonstrations.source_review import HistoricalSourceReviewer
from hikari.demonstrations.sources import (
    HistoricalCandidateClaim,
    HistoricalCitationScope,
    HistoricalSource,
    HistoricalSourcePacket,
)
from hikari.evidence.store import ArtifactStore


class FixtureProvider(AcquisitionProvider):
    def __init__(
        self,
        root: Path,
        *,
        provider_name: str = "fixture-web",
        content: bytes = b"Example Plant employs 42 people at this site.",
        denied: bool = False,
        fail_retrieval: bool = False,
        candidates: tuple[SearchCandidate, ...] = (),
    ) -> None:
        super().__init__(
            cache_root=root / "cache",
            budget=AcquisitionBudget(max_requests=20, max_results=20, max_bytes=100_000),
        )
        self.provider_name = provider_name
        self.content = content
        self.denied = denied
        self.fail_retrieval = fail_retrieval
        self.candidates = candidates
        self.retrieval_requests: list[RetrievalRequest] = []
        self.search_requests: list[SearchRequest] = []

    def retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
        if self.denied:
            raise AcquisitionDenied("live review not authorized")
        self.retrieval_requests.append(request)
        if self.fail_retrieval:
            raise AcquisitionProviderError("source unavailable")
        return RetrievedArtifact(
            request_id=request.request_id,
            uri=request.uri,
            mode=AcquisitionMode.LIVE,
            provider=self.provider_name,
            media_type="text/markdown",
            content=self.content,
            content_hash=hashlib.sha256(self.content).hexdigest(),
            provider_metadata={"human_review_required": self.provider_name == "codex-web"},
        )

    def search(self, request: SearchRequest) -> SearchResponse:
        if self.denied:
            raise AcquisitionDenied("live review not authorized")
        self.search_requests.append(request)
        return SearchResponse(
            request_id=request.request_id,
            query=request.query,
            mode=AcquisitionMode.LIVE,
            provider=self.provider_name,
            candidates=self.candidates,
        )


def _packet(*, duplicate_uri: bool = False) -> HistoricalSourcePacket:
    sources = [
        HistoricalSource(
            source_id="source-one",
            cited_uri="https://example.org/report",
            provider="historical-corpus",
            fidelity="normalized_source",
            status="archived",
        )
    ]
    claims = [
        HistoricalCandidateClaim(
            claim_id="claim-one",
            observation_id="facility-one",
            row_index=0,
            field_name="employee_count",
            reported_value="42",
            unit="employees",
        )
    ]
    scopes = [
        HistoricalCitationScope(
            scope_id="scope-one",
            observation_id="facility-one",
            claim_ids=("claim-one",),
            source_ids=("source-one",),
        )
    ]
    if duplicate_uri:
        sources.append(
            HistoricalSource(
                source_id="source-two",
                cited_uri="https://example.org/report",
                provider="historical-corpus",
                fidelity="normalized_source",
                status="archived",
            )
        )
        claims.append(
            HistoricalCandidateClaim(
                claim_id="claim-two",
                observation_id="facility-two",
                row_index=1,
                field_name="reported_area",
                reported_value="1000",
                unit="m2",
            )
        )
        scopes.append(
            HistoricalCitationScope(
                scope_id="scope-two",
                observation_id="facility-two",
                claim_ids=("claim-two",),
                source_ids=("source-two",),
            )
        )
    return HistoricalSourcePacket(
        sources=tuple(sources),
        claims=tuple(claims),
        citation_scopes=tuple(scopes),
    )


def _reviewer(
    tmp_path: Path,
    provider: AcquisitionProvider,
    *,
    partition: DatasetPartition = DatasetPartition.ADAPTATION,
) -> HistoricalSourceReviewer:
    return HistoricalSourceReviewer(
        provider,
        ArtifactStore(tmp_path / "artifacts"),
        partition=partition,
    )


def test_live_review_propagates_provider_authorization_denial(tmp_path: Path) -> None:
    provider = FixtureProvider(tmp_path, denied=True)

    with pytest.raises(AcquisitionDenied, match="not authorized"):
        _reviewer(tmp_path, provider).review(_packet())


def test_retrieves_each_unique_uri_once_without_asserting_claim_support(
    tmp_path: Path,
) -> None:
    provider = FixtureProvider(tmp_path)

    review = _reviewer(tmp_path, provider).review(_packet(duplicate_uri=True))

    assert len(provider.retrieval_requests) == 1
    assert len(review.rechecks) == 2
    assert {item.source_id for item in review.rechecks} == {"source-one", "source-two"}
    assert all(item.content_artifact_id for item in review.rechecks)
    assert all(item.quote_reviews == () for item in review.rechecks)


def test_shared_review_cache_deduplicates_uri_across_demonstrations(tmp_path: Path) -> None:
    provider = FixtureProvider(tmp_path)
    shared_cache = {}

    HistoricalSourceReviewer(
        provider,
        ArtifactStore(tmp_path / "first-artifacts"),
        retrieval_cache=shared_cache,
    ).review(_packet())
    HistoricalSourceReviewer(
        provider,
        ArtifactStore(tmp_path / "second-artifacts"),
        retrieval_cache=shared_cache,
    ).review(_packet())

    assert len(provider.retrieval_requests) == 1


def test_codex_web_retrieval_is_always_provisional_and_requires_review(tmp_path: Path) -> None:
    provider = FixtureProvider(tmp_path, provider_name="codex-web")

    review = _reviewer(tmp_path, provider).review(_packet())

    recheck = review.rechecks[0]
    assert recheck.fidelity == "model_mediated_provisional"
    assert recheck.status == "human_review_required"


def test_failed_retrieval_runs_one_bounded_moved_source_search(tmp_path: Path) -> None:
    candidate = SearchCandidate(
        uri="https://example.org/moved-report",
        title="Moved report",
        snippet="The current facility report",
        source_category="web",
    )
    provider = FixtureProvider(tmp_path, fail_retrieval=True, candidates=(candidate,))

    review = _reviewer(tmp_path, provider).review(_packet(), allow_search=True)

    assert review.rechecks[0].status == "retrieval_failed"
    assert len(provider.search_requests) == 1
    assert provider.search_requests[0].limit <= 5
    assert provider.search_requests[0].query == 'site:example.org "report"'
    assert review.replacement_candidates[0].uri == candidate.uri
    assert review.replacement_candidates[0].review_status == "human_review_required"


def test_failed_retrieval_does_not_search_when_disabled(tmp_path: Path) -> None:
    provider = FixtureProvider(tmp_path, fail_retrieval=True)

    review = _reviewer(tmp_path, provider).review(_packet(), allow_search=False)

    assert review.rechecks[0].status == "retrieval_failed"
    assert provider.search_requests == []
    assert review.replacement_candidates == ()


def test_live_review_never_mutates_historical_source_packet(tmp_path: Path) -> None:
    packet = _packet()
    before = packet.model_dump(mode="json")

    _reviewer(tmp_path, FixtureProvider(tmp_path)).review(packet)

    assert packet.model_dump(mode="json") == before
    assert packet.sources[0].provider == "historical-corpus"


def test_holdout_source_packets_cannot_be_reviewed_live(tmp_path: Path) -> None:
    provider = FixtureProvider(tmp_path)

    with pytest.raises(ValueError, match="adaptation partition"):
        _reviewer(tmp_path, provider, partition=DatasetPartition.HOLDOUT).review(_packet())

    assert provider.retrieval_requests == []


def test_current_source_refresh_invalidates_old_links_and_readiness(tmp_path: Path) -> None:
    from hikari.backends.mock import MockReasoningBackend
    from hikari.demonstrations.source_linking import link_prepared_sources, load_evidence_readiness
    from hikari.demonstrations.source_preparation import prepare_source_packets, review_prepared_sources
    from hikari.demonstrations.sources import load_source_packet

    root = tmp_path / "corpus"
    example = root / "example"
    example.mkdir(parents=True)
    (example / "input.json").write_text('{"region":"north"}', encoding="utf-8")
    (example / "output.csv").write_text("count,source\n42,https://example.org/report\n", encoding="utf-8")
    workspace = tmp_path / "workspace"
    prepare_source_packets(root)
    review_prepared_sources(root, workspace, FixtureProvider(workspace))

    def response(request):
        claim, = request.context["claims"]
        segment, = request.context["segments"]
        return {"links": [{"claim_id": claim["claim_id"], "source_id": segment["source_id"],
            "segment_id": segment["segment_id"], "supporting_quote": "employs 42 people",
            "relationship_status": "supported"}]}

    initial = link_prepared_sources(root, workspace, MockReasoningBackend(response))
    assert initial.verified_link_count == 1
    assert load_evidence_readiness(example).status == "ready"

    provider = FixtureProvider(workspace, content=b"The station no longer reports a count.")
    review_prepared_sources(root, workspace, provider)
    assert not load_source_packet(example).evidence_links
    assert load_evidence_readiness(example) is None
    after = link_prepared_sources(root, workspace, MockReasoningBackend({"links": []}))
    assert after.reasoning_call_count == 1
    assert after.verified_link_count == 0
    assert after.readiness[0].status == "unavailable"

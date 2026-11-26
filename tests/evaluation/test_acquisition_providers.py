from __future__ import annotations

import json
from pathlib import Path

from hikari.acquisition.base import AcquisitionProvider, AcquisitionProviderError
from hikari.acquisition.models import (
    AcquisitionBudget,
    AcquisitionMode,
    RetrievalRequest,
    RetrievedArtifact,
    SearchCandidate,
    SearchRequest,
    SearchResponse,
)
from hikari.evaluation.acquisition_providers import (
    AcquisitionComparisonCase,
    compare_acquisition_providers,
    write_acquisition_provider_report,
)


class _FixtureProvider(AcquisitionProvider):
    def __init__(
        self,
        cache_root: Path,
        *,
        provider_name: str,
        results: dict[str, tuple[str, ...]],
        failing_queries: frozenset[str] = frozenset(),
    ) -> None:
        super().__init__(
            cache_root=cache_root,
            budget=AcquisitionBudget(max_requests=20, max_results=100, max_bytes=1000),
        )
        self.provider_name = provider_name
        self.results = results
        self.failing_queries = failing_queries

    def search(self, request: SearchRequest) -> SearchResponse:
        self.budget.begin_request()
        if request.query in self.failing_queries:
            raise AcquisitionProviderError("fixture search failure")
        candidates = tuple(
            SearchCandidate(uri=uri, title=uri, snippet="", source_category="web")
            for uri in self.results.get(request.query, ())[: request.limit]
        )
        self.budget.add_results(len(candidates))
        return SearchResponse(
            request_id=request.request_id,
            query=request.query,
            mode=AcquisitionMode.LIVE,
            provider=self.provider_name,
            candidates=candidates,
        )

    def retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
        raise NotImplementedError


def test_provider_comparison_preserves_separate_treatments_and_writes_reports(
    tmp_path: Path,
) -> None:
    cases = (
        AcquisitionComparisonCase(
            case_id="dataset-search",
            query="public land cover dataset",
            relevant_uris=frozenset(
                {
                    "https://science.example/land-cover",
                    "https://catalog.example/land-cover",
                }
            ),
            limit=3,
        ),
        AcquisitionComparisonCase(
            case_id="report-search",
            query="public land cover report",
            relevant_uris=frozenset({"https://science.example/report"}),
            limit=3,
        ),
    )
    providers = {
        "codex_web": _FixtureProvider(
            tmp_path / "codex-cache",
            provider_name="codex-web",
            results={
                "public land cover dataset": (
                    "https://science.example/land-cover",
                    "https://science.example/land-cover",
                    "https://irrelevant.example/page",
                ),
                "public land cover report": ("https://science.example/report",),
            },
        ),
        "firecrawl": _FixtureProvider(
            tmp_path / "firecrawl-cache",
            provider_name="firecrawl-v2",
            results={
                "public land cover dataset": (
                    "https://catalog.example/land-cover",
                    "https://other.example/page",
                )
            },
            failing_queries=frozenset({"public land cover report"}),
        ),
    }

    comparison = compare_acquisition_providers(
        experiment_id="codex-v-firecrawl",
        cases=cases,
        providers=providers,
    )

    codex = comparison.treatments["codex_web"]
    assert codex.provider == "codex-web"
    assert codex.metrics.queries_succeeded == 2
    assert codex.metrics.candidates == 4
    assert codex.metrics.unique_candidates == 3
    assert codex.metrics.relevant_candidates == 2
    assert codex.metrics.relevant_recall == 2 / 3
    assert codex.metrics.acquisition_requests == 2
    assert codex.metrics.acquisition_results == 4
    assert codex.metrics.acquisition_bytes == 0

    firecrawl = comparison.treatments["firecrawl"]
    assert firecrawl.provider == "firecrawl-v2"
    assert firecrawl.metrics.queries_succeeded == 1
    assert firecrawl.metrics.failures == 1
    assert firecrawl.case_results[1].error_type == "AcquisitionProviderError"
    assert "fixture search failure" not in firecrawl.case_results[1].error_summary

    paths = write_acquisition_provider_report(comparison, tmp_path / "report")
    payload = json.loads(paths.json_path.read_text(encoding="utf-8"))
    assert set(payload["treatments"]) == {"codex_web", "firecrawl"}
    markdown = paths.markdown_path.read_text(encoding="utf-8")
    assert "codex_web" in markdown
    assert "firecrawl" in markdown
    assert "Acquisition provider comparison" in markdown
    assert "provider corpora and ranking behavior can differ" in markdown

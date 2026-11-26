from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from hikari.acquisition.firecrawl import FirecrawlConfig, FirecrawlProvider
from hikari.acquisition.local import LocalAcquisitionProvider
from hikari.acquisition.models import (
    AcquisitionBudget,
    AcquisitionMode,
    RetrievalRequest,
    SearchRequest,
)
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.acquisition.base import (
    AcquisitionBudgetExceeded,
    AcquisitionDenied,
    AcquisitionNotFound,
    AcquisitionProviderError,
)


def _replay_fixture(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "searches": {
                    "synthetic nitrogen north": [
                        {
                            "uri": "https://public.example/reports/north-nitrogen",
                            "title": "Northern nitrogen monitoring report",
                            "snippet": "Public synthetic monitoring measurements.",
                            "source_category": "institutional_report",
                        },
                        {
                            "uri": "https://irrelevant.example/sports",
                            "title": "Sports results",
                            "snippet": "Unrelated content.",
                            "source_category": "other",
                        },
                    ]
                },
                "documents": {
                    "https://public.example/reports/north-nitrogen": {
                        "media_type": "text/html",
                        "content": "<p>Station N-1 reported 4 mg/L nitrogen.</p>",
                        "provider_metadata": {"snapshot": "fixture-v1"},
                    }
                },
                "errors": {"https://public.example/missing": "fixture not found"},
            }
        ),
        encoding="utf-8",
    )


def test_replay_search_and_retrieval_are_deterministic_cached_and_budgeted(
    tmp_path: Path,
) -> None:
    fixture = tmp_path / "replay.json"
    _replay_fixture(fixture)
    provider = ReplayAcquisitionProvider(
        fixture,
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=3, max_results=5, max_bytes=10_000),
    )
    request = SearchRequest(
        request_id="search-001", query="synthetic nitrogen north", limit=5
    )

    first = provider.search(request)
    second = provider.search(request)
    document = provider.retrieve(
        RetrievalRequest(
            request_id="retrieve-001",
            uri=first.candidates[0].uri,
        )
    )

    assert first == second
    assert first.mode is AcquisitionMode.REPLAY
    assert first.candidates[0].uri == "https://public.example/reports/north-nitrogen"
    assert document.content == b"<p>Station N-1 reported 4 mg/L nitrogen.</p>"
    assert document.content_hash
    events = provider.cache.events()
    assert [event.operation for event in events] == ["search", "search", "retrieve"]
    assert events[1].cache_hit is True
    assert events[2].provider_metadata == {"snapshot": "fixture-v1"}
    assert "cached" in events[0].provider_status

    with pytest.raises(AcquisitionBudgetExceeded):
        provider.retrieve(
            RetrievalRequest(
                request_id="retrieve-over-budget",
                uri="https://public.example/reports/north-nitrogen",
            )
        )


def test_replay_errors_and_duplicate_content_are_explicit(tmp_path: Path) -> None:
    fixture = tmp_path / "replay.json"
    _replay_fixture(fixture)
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    payload["documents"]["https://public.example/reports/copy"] = payload["documents"][
        "https://public.example/reports/north-nitrogen"
    ]
    fixture.write_text(json.dumps(payload), encoding="utf-8")
    provider = ReplayAcquisitionProvider(
        fixture,
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=4, max_results=10, max_bytes=10_000),
    )

    original = provider.retrieve(
        RetrievalRequest(request_id="original", uri="https://public.example/reports/north-nitrogen")
    )
    duplicate = provider.retrieve(
        RetrievalRequest(request_id="copy", uri="https://public.example/reports/copy")
    )
    assert original.content_hash == duplicate.content_hash
    assert duplicate.duplicate_of_uri == original.uri

    with pytest.raises(AcquisitionNotFound, match="fixture not found"):
        provider.retrieve(
            RetrievalRequest(request_id="missing", uri="https://public.example/missing")
        )


def test_local_provider_confines_files_to_authorized_root(tmp_path: Path) -> None:
    root = tmp_path / "authorized"
    root.mkdir()
    document = root / "report.txt"
    document.write_text("synthetic local evidence", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("prohibited", encoding="utf-8")
    provider = LocalAcquisitionProvider(
        root,
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=2, max_results=1, max_bytes=1000),
    )

    result = provider.retrieve(
        RetrievalRequest(request_id="local-001", uri="report.txt")
    )
    assert result.content == b"synthetic local evidence"
    assert result.mode is AcquisitionMode.LOCAL
    with pytest.raises(AcquisitionDenied, match="authorized root"):
        provider.retrieve(
            RetrievalRequest(request_id="local-escape", uri=str(outside))
        )


def test_firecrawl_requires_authorization_credential_safe_uri_and_budget(
    tmp_path: Path,
) -> None:
    calls: list[dict[str, object]] = []

    def transport(method, url, headers, payload, timeout):  # type: ignore[no-untyped-def]
        calls.append(
            {"method": method, "url": url, "headers": headers, "payload": payload}
        )
        if url.endswith("/search"):
            return {
                "success": True,
                "data": {
                    "web": [
                        {
                            "url": "https://public.example/report",
                            "title": "Public report",
                            "description": "Synthetic scientific report",
                        }
                    ]
                },
            }
        return {
            "success": True,
            "data": {
                "markdown": "# Synthetic report",
                "metadata": {"sourceURL": "https://public.example/report"},
            },
        }

    denied = FirecrawlProvider(
        FirecrawlConfig(api_key="secret", external_transfer_authorized=False),
        cache_root=tmp_path / "denied-cache",
        budget=AcquisitionBudget(max_requests=1, max_results=5, max_bytes=1000),
        transport=transport,
    )
    with pytest.raises(AcquisitionDenied, match="not authorized"):
        denied.search(SearchRequest(request_id="denied", query="public science", limit=1))
    assert calls == []

    with pytest.raises(ValueError, match="credential"):
        FirecrawlProvider(
            FirecrawlConfig(api_key=None, external_transfer_authorized=True),
            cache_root=tmp_path / "missing-key",
            budget=AcquisitionBudget(max_requests=1, max_results=5, max_bytes=1000),
            transport=transport,
        )

    provider = FirecrawlProvider(
        FirecrawlConfig(api_key="secret", external_transfer_authorized=True),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=3, max_results=5, max_bytes=1000),
        transport=transport,
    )
    search = provider.search(
        SearchRequest(request_id="search-live", query="public science", limit=1)
    )
    repeated_search = provider.search(
        SearchRequest(request_id="search-live", query="public science", limit=1)
    )
    retrieved = provider.retrieve(
        RetrievalRequest(request_id="scrape-live", uri=search.candidates[0].uri)
    )

    assert repeated_search == search
    assert search.candidates[0].uri == "https://public.example/report"
    assert retrieved.content == b"# Synthetic report"
    assert len(calls) == 2
    assert provider.cache.events()[1].cache_hit is True
    assert calls[0]["headers"]["Authorization"] == "Bearer secret"  # type: ignore[index]
    assert "secret" not in search.model_dump_json()
    assert "secret" not in retrieved.model_dump_json()
    with pytest.raises(AcquisitionBudgetExceeded):
        provider.search(SearchRequest(request_id="too-many", query="another query", limit=1))

    unsafe = FirecrawlProvider(
        FirecrawlConfig(api_key="secret", external_transfer_authorized=True),
        cache_root=tmp_path / "unsafe-cache",
        budget=AcquisitionBudget(max_requests=1, max_results=5, max_bytes=1000),
        transport=transport,
    )
    with pytest.raises(AcquisitionDenied, match="public HTTP"):
        unsafe.retrieve(RetrievalRequest(request_id="ssrf", uri="http://127.0.0.1/admin"))


def test_firecrawl_rejects_sensitive_search_material_before_transfer(tmp_path: Path) -> None:
    provider = FirecrawlProvider(
        FirecrawlConfig(api_key="secret", external_transfer_authorized=True),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=1, max_results=5, max_bytes=1000),
        transport=lambda *args: {"success": True, "data": {"web": []}},
    )
    with pytest.raises(AcquisitionDenied, match="sensitive"):
        provider.search(
            SearchRequest(
                request_id="sensitive-query",
                query="api_key=do-not-transfer station report",
                limit=1,
            )
        )


def test_firecrawl_crawl_job_polling_is_bounded_budgeted_and_preserves_results(
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, str]] = []
    statuses = iter(
        (
            {"status": "scraping", "total": 2, "completed": 1, "creditsUsed": 1, "data": []},
            {
                "status": "completed",
                "total": 2,
                "completed": 2,
                "creditsUsed": 2,
                "data": [
                    {
                        "markdown": "# Synthetic page",
                        "metadata": {"sourceURL": "https://public.example/page"},
                    }
                ],
            },
        )
    )

    def transport(method, url, headers, payload, timeout):  # type: ignore[no-untyped-def]
        calls.append((method, url))
        if method == "POST":
            return {"success": True, "id": "123e4567-e89b-12d3-a456-426614174000", "url": "https://api.firecrawl.dev/v2/crawl/123e4567-e89b-12d3-a456-426614174000"}
        return next(statuses)

    provider = FirecrawlProvider(
        FirecrawlConfig(api_key="secret", external_transfer_authorized=True),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=3, max_results=10, max_bytes=1000),
        transport=transport,
    )
    started = provider.start_crawl(
        request_id="crawl-start",
        uri="https://public.example",
        limit=2,
    )
    status = provider.wait_for_crawl(
        request_id="crawl-status",
        job_id=str(started["id"]),
        max_polls=2,
        poll_interval_seconds=0,
    )

    assert status["status"] == "completed"
    assert status["data"][0]["metadata"]["sourceURL"] == "https://public.example/page"
    assert [method for method, _ in calls] == ["POST", "GET", "GET"]
    assert calls[-1][1].endswith("/crawl/123e4567-e89b-12d3-a456-426614174000")
    assert [event.provider_status for event in provider.cache.events()] == [
        "crawl_started",
        "crawl_scraping",
        "crawl_completed",
    ]


def test_firecrawl_crawl_polling_rejects_failure_timeout_and_unsafe_job_id(
    tmp_path: Path,
) -> None:
    responses = iter(({"status": "scraping", "data": []}, {"status": "failed", "data": []}))
    provider = FirecrawlProvider(
        FirecrawlConfig(api_key="secret", external_transfer_authorized=True),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=3, max_results=10, max_bytes=1000),
        transport=lambda method, url, headers, payload, timeout: next(responses),
    )
    with pytest.raises(AcquisitionProviderError, match="failed"):
        provider.wait_for_crawl(
            request_id="failed-crawl",
            job_id="123e4567-e89b-12d3-a456-426614174000",
            max_polls=2,
            poll_interval_seconds=0,
        )
    with pytest.raises(AcquisitionDenied, match="job identifier"):
        provider.get_crawl_status(request_id="unsafe-job", job_id="../../secret")


@pytest.mark.parametrize(
    ("request_type", "parameters", "reserved"),
    [
        (SearchRequest, {"query": "api_key=stolen"}, "query"),
        (SearchRequest, {"limit": 100}, "limit"),
        (SearchRequest, {"sources": [{"type": "images"}]}, "sources"),
        (RetrievalRequest, {"url": "http://127.0.0.1/private"}, "url"),
        (RetrievalRequest, {"formats": ["rawHtml"]}, "formats"),
    ],
)
def test_acquisition_requests_reject_reserved_provider_parameter_overrides(
    request_type, parameters: dict[str, object], reserved: str
) -> None:  # type: ignore[no-untyped-def]
    values = {"request_id": "reserved-override", "parameters": parameters}
    if request_type is SearchRequest:
        values["query"] = "approved public science"
    else:
        values["uri"] = "https://public.example/report"

    with pytest.raises(ValidationError, match=reserved):
        request_type(**values)

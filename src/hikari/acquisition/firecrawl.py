"""Credential- and authorization-gated Firecrawl v2 acquisition adapter."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from hikari.acquisition.base import (
    AcquisitionDenied,
    AcquisitionProvider,
    AcquisitionProviderError,
)
from hikari.acquisition.models import (
    AcquisitionBudget,
    AcquisitionEvent,
    AcquisitionMode,
    RetrievalRequest,
    RetrievedArtifact,
    SearchCandidate,
    SearchRequest,
    SearchResponse,
)


Transport = Callable[[str, str, dict[str, str], dict[str, Any], float], dict[str, Any]]
_SENSITIVE = re.compile(
    r"(?:api[_-]?key|access[_-]?token|authorization|password|passwd|secret|credential)\s*[:=]",
    re.I,
)
_JOB_ID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


@dataclass(frozen=True)
class FirecrawlConfig:
    api_key: str | None = field(repr=False)
    api_url: str = "https://api.firecrawl.dev/v2"
    external_transfer_authorized: bool = False
    timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        if self.external_transfer_authorized and not self.api_key:
            raise ValueError("Firecrawl credential is required for authorized live use")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout must be positive")


class FirecrawlProvider(AcquisitionProvider):
    evidence_route = "firecrawl"

    def __init__(
        self,
        config: FirecrawlConfig,
        *,
        cache_root: Path,
        budget: AcquisitionBudget,
        transport: Transport | None = None,
    ) -> None:
        super().__init__(cache_root=cache_root, budget=budget)
        self.config = config
        self.transport = transport or _urllib_transport

    def search(self, request: SearchRequest) -> SearchResponse:
        self._authorize()
        if _SENSITIVE.search(request.query):
            raise AcquisitionDenied("search query appears to contain sensitive material")
        self.budget.begin_request("search")
        cache_payload = request.model_dump(mode="json")
        cache_key = self.cache.key("firecrawl-search", cache_payload)
        cached = self.cache.get_json(cache_key)
        if cached is not None:
            response = SearchResponse.model_validate(cached)
            self.budget.add_results(len(response.candidates))
            self.cache.record(
                AcquisitionEvent(
                    request_id=request.request_id,
                    operation="search",
                    provider="firecrawl-v2",
                    mode=AcquisitionMode.LIVE,
                    request_parameters={"query": request.query, "limit": request.limit},
                    provider_status="live_cache",
                    cache_hit=True,
                    result_count=len(response.candidates),
                    provider_metadata=response.provider_metadata,
                )
            )
            return response
        payload = {
            **request.parameters,
            "query": request.query,
            "limit": request.limit,
            "sources": [{"type": source} for source in request.source_types],
        }
        raw = self._post("/search", request.request_id, payload)
        data = raw.get("data", {})
        rows = data.get("web", []) if isinstance(data, dict) else data
        if not isinstance(rows, list):
            rows = []
        candidates = tuple(
            SearchCandidate(
                uri=str(row.get("url", "")),
                title=str(row.get("title", "")),
                snippet=str(row.get("description", "")),
                source_category="web",
                provider_metadata={
                    key: value
                    for key, value in row.items()
                    if key not in {"url", "title", "description", "markdown", "html"}
                },
            )
            for row in rows[: request.limit]
            if isinstance(row, dict) and row.get("url")
        )
        self.budget.add_results(len(candidates))
        response = SearchResponse(
            request_id=request.request_id,
            query=request.query,
            mode=AcquisitionMode.LIVE,
            provider="firecrawl-v2",
            candidates=candidates,
            provider_metadata={"job_id": raw.get("id")},
        )
        self.cache.put_json(cache_key, response.model_dump(mode="json"))
        self.cache.record(
            AcquisitionEvent(
                request_id=request.request_id,
                operation="search",
                provider="firecrawl-v2",
                mode=AcquisitionMode.LIVE,
                request_parameters={"query": request.query, "limit": request.limit},
                provider_status="live_success",
                result_count=len(candidates),
                provider_metadata=response.provider_metadata,
            )
        )
        return response

    def retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
        self._authorize()
        _require_public_http_uri(request.uri)
        self.budget.begin_request("retrieval")
        cache_payload = request.model_dump(mode="json")
        cache_key = self.cache.key("firecrawl-retrieve", cache_payload)
        cached = self.cache.get_json(cache_key)
        if cached is not None:
            result = RetrievedArtifact.model_validate(cached)
            self.budget.add_bytes(len(result.content))
            self.cache.record(
                AcquisitionEvent(
                    request_id=request.request_id,
                    operation="retrieve",
                    provider="firecrawl-v2",
                    mode=AcquisitionMode.LIVE,
                    request_parameters={"uri": request.uri, "formats": list(request.formats)},
                    provider_status="live_cache",
                    cache_hit=True,
                    content_hash=result.content_hash,
                    provider_metadata=result.provider_metadata,
                )
            )
            return result
        payload = {
            **request.parameters,
            "url": request.uri,
            "formats": list(request.formats),
        }
        raw = self._post("/scrape", request.request_id, payload)
        data = raw.get("data", {})
        if not isinstance(data, dict):
            raise AcquisitionProviderError("Firecrawl scrape response has no data object")
        content_value = data.get("markdown") or data.get("html") or data.get("rawHtml")
        if not isinstance(content_value, str):
            raise AcquisitionProviderError("Firecrawl scrape response has no requested content")
        content = content_value.encode("utf-8")
        self.budget.add_bytes(len(content))
        digest = hashlib.sha256(content).hexdigest()
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        result = RetrievedArtifact(
            request_id=request.request_id,
            uri=request.uri,
            mode=AcquisitionMode.LIVE,
            provider="firecrawl-v2",
            media_type="text/markdown" if data.get("markdown") else "text/html",
            content=content,
            content_hash=digest,
            provider_metadata=metadata,
        )
        self.cache.put_json(cache_key, result.model_dump(mode="json"))
        self.cache.record(
            AcquisitionEvent(
                request_id=request.request_id,
                operation="retrieve",
                provider="firecrawl-v2",
                mode=AcquisitionMode.LIVE,
                request_parameters={"uri": request.uri, "formats": list(request.formats)},
                provider_status="live_success",
                content_hash=digest,
                provider_metadata=metadata,
            )
        )
        return result

    def map(self, *, request_id: str, uri: str, limit: int = 100) -> tuple[str, ...]:
        self._authorize()
        _require_public_http_uri(uri)
        self.budget.begin_request()
        raw = self._post("/map", request_id, {"url": uri, "limit": limit})
        links = raw.get("links") or raw.get("data", {}).get("links", [])
        values = tuple(str(link.get("url") if isinstance(link, dict) else link) for link in links[:limit])
        self.budget.add_results(len(values))
        return values

    def start_crawl(
        self, *, request_id: str, uri: str, limit: int
    ) -> dict[str, Any]:
        self._authorize()
        _require_public_http_uri(uri)
        self.budget.begin_request()
        result = self._post(
            "/crawl",
            request_id,
            {"url": uri, "limit": limit, "scrapeOptions": {"formats": ["markdown"]}},
        )
        job_id = result.get("id")
        if not isinstance(job_id, str) or _JOB_ID.fullmatch(job_id) is None:
            raise AcquisitionProviderError("Firecrawl crawl response has no valid job id")
        self.cache.record(
            AcquisitionEvent(
                request_id=request_id,
                operation="crawl_start",
                provider="firecrawl-v2",
                mode=AcquisitionMode.LIVE,
                request_parameters={"uri": uri, "limit": limit},
                provider_status="crawl_started",
                provider_metadata={"job_id": job_id},
            )
        )
        return result

    def get_crawl_status(
        self, *, request_id: str, job_id: str
    ) -> dict[str, Any]:
        self._authorize()
        if _JOB_ID.fullmatch(job_id) is None:
            raise AcquisitionDenied("invalid Firecrawl crawl job identifier")
        self.budget.begin_request()
        result = self._request("GET", f"/crawl/{job_id}", request_id, {})
        status = result.get("status")
        if status not in {"scraping", "completed", "failed", "cancelled"}:
            raise AcquisitionProviderError("Firecrawl crawl status response is invalid")
        data = result.get("data", [])
        if not isinstance(data, list):
            raise AcquisitionProviderError("Firecrawl crawl status data is invalid")
        if status == "completed":
            self.budget.add_results(len(data))
            self.budget.add_bytes(
                sum(
                    len(str(item.get("markdown", "")).encode("utf-8"))
                    for item in data
                    if isinstance(item, dict)
                )
            )
        self.cache.record(
            AcquisitionEvent(
                request_id=request_id,
                operation="crawl_status",
                provider="firecrawl-v2",
                mode=AcquisitionMode.LIVE,
                request_parameters={"job_id": job_id},
                provider_status=f"crawl_{status}",
                result_count=len(data),
                provider_metadata={
                    "job_id": job_id,
                    "total": result.get("total"),
                    "completed": result.get("completed"),
                    "credits_used": result.get("creditsUsed"),
                    "next": result.get("next"),
                },
            )
        )
        return result

    def wait_for_crawl(
        self,
        *,
        request_id: str,
        job_id: str,
        max_polls: int,
        poll_interval_seconds: float = 2.0,
    ) -> dict[str, Any]:
        if max_polls < 1:
            raise ValueError("max_polls must be positive")
        if poll_interval_seconds < 0:
            raise ValueError("poll interval cannot be negative")
        for index in range(max_polls):
            status = self.get_crawl_status(
                request_id=f"{request_id}-{index + 1}", job_id=job_id
            )
            state = status["status"]
            if state == "completed":
                return status
            if state in {"failed", "cancelled"}:
                raise AcquisitionProviderError(
                    f"Firecrawl crawl job {state}: {job_id}"
                )
            if index + 1 < max_polls and poll_interval_seconds:
                time.sleep(poll_interval_seconds)
        raise AcquisitionProviderError(
            f"Firecrawl crawl polling exhausted after {max_polls} polls"
        )

    def _authorize(self) -> None:
        if not self.config.external_transfer_authorized:
            raise AcquisitionDenied("external transfer to Firecrawl is not authorized")

    def _post(
        self, endpoint: str, request_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return self._request("POST", endpoint, request_id, payload)

    def _request(
        self,
        method: str,
        endpoint: str,
        request_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
            "x-request-id": request_id,
        }
        try:
            result = self.transport(
                method,
                self.config.api_url.rstrip("/") + endpoint,
                headers,
                payload,
                self.config.timeout_seconds,
            )
        except AcquisitionProviderError:
            raise
        except Exception as exc:
            raise AcquisitionProviderError(
                f"Firecrawl request failed: {type(exc).__name__}"
            ) from exc
        if result.get("success") is False:
            raise AcquisitionProviderError(
                f"Firecrawl request failed: {result.get('code') or 'provider_error'}"
            )
        return result


def _require_public_http_uri(uri: str) -> None:
    parsed = urlparse(uri)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AcquisitionDenied("live acquisition requires a public HTTP(S) URI")
    hostname = parsed.hostname.lower()
    if hostname == "localhost" or hostname.endswith(".local"):
        raise AcquisitionDenied("live acquisition requires a public HTTP(S) URI")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return
    if not address.is_global:
        raise AcquisitionDenied("live acquisition requires a public HTTP(S) URI")


def _urllib_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8") if method != "GET" else None,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            value = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise AcquisitionProviderError(f"Firecrawl HTTP status {exc.code}") from exc
    if not isinstance(value, dict):
        raise AcquisitionProviderError("Firecrawl returned a non-object response")
    return value


__all__ = ["FirecrawlConfig", "FirecrawlProvider"]

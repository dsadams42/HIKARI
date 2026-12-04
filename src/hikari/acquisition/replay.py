"""Deterministic cached provider for reproducible acquisition experiments."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

from hikari.acquisition.base import AcquisitionNotFound, AcquisitionProvider
from hikari.acquisition.models import (
    AcquisitionBudget,
    AcquisitionEvent,
    AcquisitionMode,
    RetrievalRequest,
    RetrievedArtifact,
    SearchCandidate,
    SearchRequest,
    SearchResponse,
    SearchTerminologySuggestion,
)


class ReplayAcquisitionProvider(AcquisitionProvider):
    evidence_route = "replay"

    def __init__(
        self, fixture: Path, *, cache_root: Path, budget: AcquisitionBudget
    ) -> None:
        super().__init__(cache_root=cache_root, budget=budget)
        payload = json.loads(fixture.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("replay fixture root must be an object")
        self.fixture = payload
        self._content_uris: dict[str, str] = {}

    def search(self, request: SearchRequest) -> SearchResponse:
        self.budget.begin_request("search")
        parameters = request.cache_parameters()
        key = self.cache.key("search", parameters)
        cached = self.cache.get_json(key)
        if cached is not None:
            response = SearchResponse.model_validate(cached)
            cache_hit = True
        else:
            rows = self.fixture.get("searches", {}).get(request.query, [])
            if request.publisher_domains:
                scoped_rows = []
                for row in rows:
                    host = (urlsplit(row["uri"]).hostname or "").lower()
                    if any(host == domain or host.endswith("." + domain) for domain in request.publisher_domains):
                        scoped_rows.append(row)
                rows = scoped_rows
            candidates = tuple(SearchCandidate.model_validate(row) for row in rows[: request.limit])
            response = SearchResponse(
                request_id=request.request_id,
                query=request.query,
                mode=AcquisitionMode.REPLAY,
                provider="replay",
                candidates=candidates,
                provider_metadata={"fixture": True},
                terminology_suggestions=(
                    tuple(SearchTerminologySuggestion.model_validate(item) for item in
                          self.fixture.get("terminology_suggestions", {}).get(request.query, []))
                    if request.terminology_seeds else ()
                ),
            )
            self.cache.put_json(key, response.model_dump(mode="json"))
            cache_hit = False
        self.budget.add_results(len(response.candidates))
        self.cache.record(
            AcquisitionEvent(
                request_id=request.request_id,
                operation="search",
                provider="replay",
                mode=AcquisitionMode.REPLAY,
                request_parameters=parameters,
                provider_status="cached_replay_fixture",
                cache_hit=cache_hit,
                result_count=len(response.candidates),
            )
        )
        return response

    def retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
        self.budget.begin_request("retrieval")
        parameters = request.model_dump(mode="json")
        errors = self.fixture.get("errors", {})
        if request.uri in errors:
            message = str(errors[request.uri])
            self.cache.record(
                AcquisitionEvent(
                    request_id=request.request_id,
                    operation="retrieve",
                    provider="replay",
                    mode=AcquisitionMode.REPLAY,
                    request_parameters=parameters,
                    provider_status="fixture_error",
                    error=message,
                )
            )
            raise AcquisitionNotFound(message)
        document = self.fixture.get("documents", {}).get(request.uri)
        if not isinstance(document, dict):
            raise AcquisitionNotFound(f"replay fixture has no document for {request.uri}")
        content = str(document.get("content", "")).encode("utf-8")
        self.budget.add_bytes(len(content))
        digest = hashlib.sha256(content).hexdigest()
        duplicate = self._content_uris.get(digest)
        self._content_uris.setdefault(digest, request.uri)
        metadata = dict(document.get("provider_metadata", {}))
        result = RetrievedArtifact(
            request_id=request.request_id,
            uri=request.uri,
            mode=AcquisitionMode.REPLAY,
            provider="replay",
            media_type=str(document.get("media_type", "application/octet-stream")),
            content=content,
            content_hash=digest,
            provider_metadata=metadata,
            duplicate_of_uri=duplicate,
        )
        self.cache.record(
            AcquisitionEvent(
                request_id=request.request_id,
                operation="retrieve",
                provider="replay",
                mode=AcquisitionMode.REPLAY,
                request_parameters=parameters,
                provider_status="cached_replay_fixture",
                content_hash=digest,
                provider_metadata=metadata,
            )
        )
        return result


__all__ = ["ReplayAcquisitionProvider"]

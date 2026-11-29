"""Operator-initiated evidence exploration for a scientific intake session."""

from __future__ import annotations

import json
from typing import Any

from hikari.acquisition.base import AcquisitionError, AcquisitionProvider
from hikari.acquisition.codex_web import CodexWebSearchProvider
from hikari.acquisition.models import RetrievalRequest, SearchRequest
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import IntakeResource
from hikari.inventory.catalog import public_uri_key


_EXTENSIONS = {
    "application/pdf": "pdf", "text/html": "html", "text/markdown": "md",
    "text/plain": "txt", "application/json": "json", "text/csv": "csv", "text/tab-separated-values": "tsv",
}


def explore_intake(
    engine: Elicitation, session_id: str, *, query: str, provider: AcquisitionProvider,
    authorized: bool = False,
) -> dict[str, Any]:
    session = engine.load(session_id)
    if isinstance(provider, CodexWebSearchProvider):
        if not (authorized and session.intent.allow_live_evidence and provider.config.allowed_domains):
            raise ValueError("Live exploration requires an enabled workflow, explicit authorization, and approved domains.")
    elif not isinstance(provider, ReplayAcquisitionProvider):
        raise ValueError("Use a replay provider or the authorized Codex web adapter for exploration.")
    remaining = session.intent.limits.max_resources - len(session.resources)
    if remaining < 1:
        raise ValueError("The intake has no remaining resource slots.")
    if not query.strip() or len(query) > 500:
        raise ValueError("Supply a bounded query that the operator has reviewed.")
    search = provider.search(SearchRequest(
        request_id=f"{session_id}-explore-{session.revision}", query=query.strip(), limit=3,
    ))
    captured = []
    for index, candidate in enumerate(search.candidates[:min(2, remaining - 1)], 1):
        if public_uri_key(candidate.uri) is None:
            continue
        try:
            artifact = provider.retrieve(RetrievalRequest(
                request_id=f"{search.request_id}-{index}", uri=candidate.uri,
            ))
        except AcquisitionError as exc:
            captured.append({"source_uri": candidate.uri, "error": type(exc).__name__})
            continue
        media_type = artifact.media_type.partition(";")[0].lower()
        file_name = f"exploration-{session.revision}-{index}.{_EXTENSIONS.get(media_type, 'bin')}"
        if any(item.sha256 == artifact.content_hash for item in session.resources):
            captured.append({"source_uri": artifact.uri, "sha256": artifact.content_hash, "duplicate": True})
            continue
        if not artifact.content:
            captured.append({"source_uri": artifact.uri, "status": "empty"})
            continue
        session = engine.attach(session_id, IntakeResource(
            name=file_name, roles=("exploratory_evidence",),
        ), artifact.content)
        captured.append({
            "source_uri": artifact.uri, "sha256": artifact.content_hash,
            "resource_id": session.resources[-1].resource_id, "retrieved_at": artifact.retrieved_at.isoformat(),
            "snapshot_fidelity": artifact.provider_metadata.get("snapshot_fidelity", search.mode.value),
        })
    summary = {
        "provider": search.provider, "mode": search.mode.value, "query": search.query,
        "candidates": [{"source_uri": item.uri, "title": item.title} for item in search.candidates
                       if public_uri_key(item.uri) is not None],
        "captured": captured, "acquisition_requests": provider.budget.requests,
    }
    session = engine.attach(session_id, IntakeResource(
        name=f"exploration-summary-{session.revision}.json", roles=("exploratory_evidence",),
    ), json.dumps(summary, ensure_ascii=False).encode())
    return {**summary, "summary_resource_id": session.resources[-1].resource_id}

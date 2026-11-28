"""Turn one coverage gap into a bounded, evidence-backed acquisition handoff."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from hikari.acquisition.base import AcquisitionError, AcquisitionProvider
from hikari.acquisition.models import RetrievalRequest
from hikari.discovery.service import (
    DiscoveryAcquisitionError,
    DiscoveryObjective,
    RankedSource,
    ScientificDiscoveryService,
    SearchProbePolicy,
)
from hikari.evidence.models import ArtifactType
from hikari.evidence.parsing import EvidenceParseError, parse_evidence
from hikari.evidence.store import ArtifactStore
from hikari.inventory.catalog import CatalogInputs, SourceExport, public_uri_key
from hikari.inventory.coverage import CoverageTarget


def _term(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold().replace("_", " ")))


def _resource(uri: str, catalog: CatalogInputs) -> dict[str, Any] | None:
    key = public_uri_key(uri)
    if key is None or public_uri_key(uri, ignore_trailing_slash=True) in catalog.holdings:
        return None
    probe = catalog.probes.get(key)
    verified = (
        probe is not None and probe.status == "verified"
        and probe.status_code is not None and 200 <= probe.status_code < 300
        and probe.final_url is not None and public_uri_key(probe.final_url) == key
    )
    return {
        "uri": uri,
        "status": "metadata_probe_verified" if verified else
                  "metadata_probe_unconfirmed" if probe else "listed_unprobed",
        "content_length": probe.content_length if verified and probe else None,
        "checked_at": probe.model_dump(mode="json")["checked_at"] if probe else None,
    }


def _source_details(record: SourceExport | None, catalog: CatalogInputs, attribute: str) -> dict[str, Any]:
    if record is None:
        return {"source_registry": None, "catalog_evidence": [], "resources": [], "attribute_indications": []}
    source = record.model_dump(mode="json", exclude={"evidence", "download_urls", "attributes"})
    for key in ("primary_url", "documentation_url", "license_url"):
        if source[key] and public_uri_key(source[key]) is None:
            source[key] = None
    matched = [item.model_dump(mode="json") for item in record.attributes if _term(item.name) == attribute]
    source["matching_attributes"] = matched
    return {
        "source_registry": source,
        "catalog_evidence": [
            item.model_dump(mode="json") for item in record.evidence if public_uri_key(item.supporting_url)
        ],
        "resources": [resource for uri in record.download_urls if (resource := _resource(uri, catalog))],
        "attribute_indications": ["registered_attribute"] if matched else [],
    }


def _capture(
    source: RankedSource,
    *,
    index: int,
    attribute: str,
    provider: AcquisitionProvider,
    store: ArtifactStore,
    resource_uris: set[str],
) -> dict[str, Any]:
    result: dict[str, Any] = {"evidence": [], "artifact": None, "parse_warnings": []}
    try:
        retrieved = provider.retrieve(RetrievalRequest(request_id=f"inventory-retrieve-{index}", uri=source.uri))
    except AcquisitionError as exc:
        return {**result, "retrieval_status": "failed", "failure_type": type(exc).__name__}
    canonical = public_uri_key(retrieved.uri)
    if canonical != public_uri_key(source.uri) or canonical in resource_uris:
        return {**result, "retrieval_status": "unexpected_uri"}
    fidelity = retrieved.provider_metadata.get(
        "snapshot_fidelity", "replay_fixture" if retrieved.mode.value == "replay" else "provider_supplied",
    )
    artifact = store.put_bytes(
        retrieved.content, source_uri=retrieved.uri, artifact_type=ArtifactType.DOCUMENT,
        media_type=retrieved.media_type, metadata={
            "provider": retrieved.provider, "acquisition_mode": retrieved.mode.value,
            "provider_retrieved_at": retrieved.retrieved_at.isoformat(), "snapshot_fidelity": fidelity,
        },
    )
    result["artifact"] = artifact.model_dump(mode="json")
    try:
        parsed = parse_evidence(artifact, retrieved.content)
    except EvidenceParseError:
        return {**result, "retrieval_status": "saved_unparsed"}
    result["parse_warnings"] = parsed.warnings
    result["parse_classification"] = parsed.classification.value
    result["retrieval_status"] = "parsed" if parsed.fragments else "parsed_without_fragments"
    matches = [item for item in parsed.fragments if f" {attribute} " in f" {_term(item.content)} "]
    selected = matches[:3] or parsed.fragments[:1]
    result["evidence"] = [
        {"fragment_id": item.fragment_id, "text": item.content[:1200],
         "location": item.location.model_dump(mode="json"), "excerpt_truncated": len(item.content) > 1200}
        for item in selected
    ]
    result["matched_retrieved_text"] = bool(matches)
    return result


def build_acquisition_brief(
    target: CoverageTarget, *, provider: AcquisitionProvider, catalog: CatalogInputs,
    archive: Path, mode: str, source_limit: int = 3,
) -> dict[str, Any]:
    if not 1 <= source_limit <= 3:
        raise ValueError("Brief source limit must be between one and three.")
    attribute = _term(target.attribute)
    if not attribute or not _term(target.area_label):
        raise ValueError("Provide searchable coverage attribute and area labels.")
    store = ArtifactStore(archive / "artifacts")
    service = ScientificDiscoveryService(provider)
    objective = DiscoveryObjective(
        scientific_need="Find documentation for a gap in an existing scientific inventory.",
        terminology=(target.attribute,), geographic_constraints=(target.area_label,),
        required_attributes=(target.attribute,), max_queries=3, max_selected_sources=source_limit,
    )
    policy = SearchProbePolicy(query_templates=(
        "{terminology} {geography} official report",
        "{terminology} {geography} dataset",
        "{terminology} {geography} data dictionary",
    ))
    search_failure = None
    try:
        discovery = service.discover(objective, probe_policy=policy)
    except DiscoveryAcquisitionError as exc:
        discovery, search_failure = exc.result, type(exc.cause).__name__
    catalog_by_uri = {}
    resource_uris = set()
    for record in catalog.sources:
        for uri in (record.primary_url, record.documentation_url):
            if uri and (key := public_uri_key(uri, ignore_trailing_slash=True)):
                catalog_by_uri.setdefault(key, record)
        resource_uris.update(key for uri in record.download_urls if (key := public_uri_key(uri)))
    excluded_holdings = []
    excluded_resources = []
    skipped_unsafe = 0
    candidates = []
    seen = set()
    for source in discovery.ranked_candidates:
        key = public_uri_key(source.uri, ignore_trailing_slash=True)
        if key is None:
            skipped_unsafe += 1
            continue
        if key in catalog.holdings:
            excluded_holdings.append(source.uri)
            continue
        if public_uri_key(source.uri) in resource_uris:
            excluded_resources.append(source.uri)
            continue
        if key in seen or source.relevance_score <= 0 or len(candidates) >= source_limit:
            continue
        seen.add(key)
        details = _source_details(catalog_by_uri.get(key), catalog, attribute)
        capture = _capture(
            source, index=len(candidates) + 1, attribute=attribute, provider=provider,
            store=store, resource_uris=resource_uris,
        )
        matched = capture.pop("matched_retrieved_text", False)
        if matched:
            details["attribute_indications"].append("retrieved_text_mention")
        candidates.append({
            "uri": source.uri, "title": source.title, "search_relevance": source.relevance_score,
            **details, **capture,
        })
    has_evidence = any(candidate["evidence"] for candidate in candidates)
    state = (
        "awaiting_review" if has_evidence else
        "incomplete" if candidates or search_failure else "no_candidates"
    )
    return {
        "gap": target.model_dump(mode="json"),
        "state": state,
        "acquisition_mode": mode,
        "queries": discovery.queries,
        "search_failure": search_failure,
        "requests": provider.budget.requests,
        "results_seen": provider.budget.results,
        "excluded_holding_uris": excluded_holdings,
        "excluded_resource_uris": excluded_resources,
        "unsafe_uris_skipped": skipped_unsafe,
        "imported_input_sha256": catalog.digests,
        "candidates": candidates,
        "next_steps": [
            "Review the evidence for attribute availability, geographic overlap, and matching granularity.",
            "Confirm the access route, license and use restrictions before approving a bounded sample.",
            "Validate coverage and joining keys from the sample and preserve its source provenance.",
        ],
    }

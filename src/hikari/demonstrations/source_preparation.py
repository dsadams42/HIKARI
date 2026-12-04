"""Prepare portable source packets and persist bounded live source reviews."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from hikari.acquisition.base import AcquisitionProvider
from hikari.demonstrations.models import DatasetPartition
from hikari.demonstrations.source_review import (
    HistoricalSourceReview,
    HistoricalSourceReviewer,
)
from hikari.demonstrations.sources import (
    HistoricalClaimLink,
    HistoricalSource,
    HistoricalSourcePacket,
    HistoricalSourceStatus,
    load_source_packet,
)
from hikari.evidence.store import ArtifactStore


class SourcePreparationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourcePreparationReport(SourcePreparationModel):
    demonstration_count: int
    output_rows_with_sources: int
    indexed_output_rows: int
    unique_source_count: int
    claim_count: int
    format_counts: dict[str, int]
    packet_paths: tuple[str, ...]
    warnings: tuple[str, ...] = ()


class SourceReviewRunReport(SourcePreparationModel):
    demonstration_count: int
    reviewed_source_count: int
    failed_source_count: int
    replacement_candidate_count: int
    review_paths: tuple[str, ...]


def _identifier(prefix: str, material: str) -> str:
    return f"{prefix}-{hashlib.sha256(material.encode('utf-8')).hexdigest()[:20]}"


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _source_urls(row: dict[str, str]) -> tuple[str, ...]:
    urls: list[str] = []
    for name, raw in row.items():
        if "source_url" not in name.casefold() or not raw:
            continue
        for value in re.findall(r"https?://[^\s;]+", raw):
            normalized = value.rstrip(".,")
            if normalized not in urls:
                urls.append(normalized)
    return tuple(urls)


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return [
            {str(key): str(value or "") for key, value in row.items()}
            for row in csv.DictReader(handle)
        ]


def _read_structured_evidence(folder: Path) -> dict[str, Any] | None:
    path = folder / "evidence" / "raw-harvest-evidence.json"
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _facility_name(entry: dict[str, Any]) -> str:
    location = entry.get("location")
    return str(location.get("facility_name", "")) if isinstance(location, dict) else ""


def _structured_entries(
    raw: dict[str, Any], uri: str, facility_name: str
) -> tuple[dict[str, Any], ...]:
    values: list[dict[str, Any]] = []
    for group in ("occupancy_leads", "component_leads", "allocated_component_leads"):
        entries = raw.get(group, [])
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("source_url") != uri:
                continue
            values.append(entry)
    exact = [
        entry
        for entry in values
        if _facility_name(entry).casefold() == facility_name.casefold()
    ]
    return tuple(exact or values)


def _claim(
    *,
    observation_id: str,
    field_name: str,
    reported_value: Any,
    unit: str | None,
    quote: str | None,
    source_id: str,
    row: dict[str, str],
) -> HistoricalClaimLink:
    material = json.dumps(
        [observation_id, field_name, reported_value, unit, quote, source_id],
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    return HistoricalClaimLink(
        claim_id=_identifier("claim", material),
        observation_id=observation_id,
        field_name=field_name,
        reported_value=reported_value,
        unit=unit,
        supporting_quote=quote or None,
        excerpt=quote or None,
        source_id=source_id,
        metadata={
            key: row[key]
            for key in ("facility_name", "evidence_role", "qaqc_status", "recommended_action")
            if row.get(key)
        },
    )


def _generic_claim(row: dict[str, str], uri: str, source_id: str) -> HistoricalClaimLink:
    observation_id = row.get("item_id") or row.get("row_id") or _identifier("row", uri)
    value = (
        row.get("value")
        or row.get("count")
        or row.get("facility_name")
        or observation_id
    )
    return _claim(
        observation_id=observation_id,
        field_name="historical_observation",
        reported_value=value,
        unit=row.get("unit") or None,
        quote=None,
        source_id=source_id,
        row=row,
    )


def _structured_claims(
    row: dict[str, str], uri: str, source_id: str, raw: dict[str, Any]
) -> tuple[HistoricalClaimLink, ...]:
    observation_id = row.get("item_id") or row.get("row_id") or _identifier("row", uri)
    results: list[HistoricalClaimLink] = []
    for entry in _structured_entries(raw, uri, row.get("facility_name", "")):
        quote = str(entry.get("evidence_quote") or "") or None
        occupancy = entry.get("occupancy_data", [])
        if isinstance(occupancy, list):
            for datum in occupancy:
                if not isinstance(datum, dict):
                    continue
                group = str(datum.get("group_type") or "occupancy")
                results.append(
                    _claim(
                        observation_id=observation_id,
                        field_name=f"count_{group}",
                        reported_value=datum.get("count"),
                        unit="people",
                        quote=quote,
                        source_id=source_id,
                        row=row,
                    )
                )
        components = entry.get("component_data", [])
        if isinstance(components, list):
            for datum in components:
                if not isinstance(datum, dict) or not datum.get("component_type"):
                    continue
                results.append(
                    _claim(
                        observation_id=observation_id,
                        field_name=str(datum["component_type"]),
                        reported_value=datum.get("value"),
                        unit=str(datum.get("unit")) if datum.get("unit") is not None else None,
                        quote=quote,
                        source_id=source_id,
                        row=row,
                    )
                )
    return tuple(results) or (_generic_claim(row, uri, source_id),)


def _existing_sources(folder: Path) -> dict[str, HistoricalSource]:
    try:
        packet = load_source_packet(folder)
    except ValueError:
        return {}
    return {source.cited_uri: source for source in packet.sources} if packet else {}


def _prepare_folder(
    folder: Path, *, format_hint: Literal["auto", "generic", "structured"]
) -> tuple[HistoricalSourcePacket, int, int, str]:
    rows = _read_rows(folder / "output.csv")
    raw = _read_structured_evidence(folder)
    selected_format = (
        "structured" if format_hint == "auto" and raw is not None else format_hint
    )
    if selected_format == "auto":
        selected_format = "generic"
    existing = _existing_sources(folder)
    sources: dict[str, HistoricalSource] = {}
    claims: dict[str, HistoricalClaimLink] = {}
    sourced_rows = 0
    indexed_rows = 0
    for row in rows:
        urls = _source_urls(row)
        if not urls:
            continue
        sourced_rows += 1
        row_claims = 0
        for uri in urls:
            source_id = _identifier("source", uri)
            source = existing.get(uri) or HistoricalSource(
                source_id=source_id,
                cited_uri=uri,
                provider="historical-citation",
                fidelity="normalized_source",
                status="cited",
            )
            sources[source.source_id] = source
            prepared = (
                _structured_claims(row, uri, source.source_id, raw)
                if selected_format == "structured" and raw is not None
                else (_generic_claim(row, uri, source.source_id),)
            )
            for claim in prepared:
                claims[claim.claim_id] = claim
                row_claims += 1
        if row_claims:
            indexed_rows += 1
    return (
        HistoricalSourcePacket(
            sources=tuple(sorted(sources.values(), key=lambda item: item.source_id)),
            claims=tuple(sorted(claims.values(), key=lambda item: item.claim_id)),
        ),
        sourced_rows,
        indexed_rows,
        selected_format,
    )


def _write_packet(folder: Path, packet: HistoricalSourcePacket) -> tuple[Path, Path]:
    evidence = folder / "evidence"
    manifest_path = evidence / "source-manifest.json"
    index_path = evidence / "source-evidence-index.json"
    _write_json(
        manifest_path,
        {
            "schema_version": packet.schema_version,
            "sources": [
                source.model_dump(mode="json", exclude_none=True, exclude={"artifact_id"})
                for source in packet.sources
            ],
        },
    )
    _write_json(
        index_path,
        {
            "schema_version": packet.schema_version,
            "claims": [claim.model_dump(mode="json", exclude_none=True) for claim in packet.claims],
        },
    )
    return manifest_path, index_path


def prepare_source_packets(
    root: Path,
    *,
    format_hint: Literal["auto", "generic", "structured"] = "auto",
) -> SourcePreparationReport:
    root = root.resolve(strict=True)
    folders = sorted(
        folder
        for folder in root.iterdir()
        if folder.is_dir()
        and (folder / "input.json").is_file()
        and (folder / "output.csv").is_file()
    )
    paths: list[str] = []
    total_rows = 0
    indexed_rows = 0
    unique_uris: set[str] = set()
    claim_count = 0
    formats: Counter[str] = Counter()
    warnings: list[str] = []
    for folder in folders:
        packet, sourced, indexed, selected_format = _prepare_folder(
            folder, format_hint=format_hint
        )
        manifest_path, index_path = _write_packet(folder, packet)
        paths.extend((str(manifest_path), str(index_path)))
        total_rows += sourced
        indexed_rows += indexed
        unique_uris.update(source.cited_uri for source in packet.sources)
        claim_count += len(packet.claims)
        formats[selected_format] += 1
        if sourced != indexed:
            warnings.append(f"{folder.name}: indexed {indexed} of {sourced} sourced rows")
    return SourcePreparationReport(
        demonstration_count=len(folders),
        output_rows_with_sources=total_rows,
        indexed_output_rows=indexed_rows,
        unique_source_count=len(unique_uris),
        claim_count=claim_count,
        format_counts=dict(sorted(formats.items())),
        packet_paths=tuple(paths),
        warnings=tuple(warnings),
    )


def _extension(media_type: str | None) -> str:
    return {
        "text/markdown": ".md",
        "text/html": ".html",
        "application/pdf": ".pdf",
        "application/json": ".json",
    }.get(media_type or "", ".bin")


def _excerpt(content: bytes, quote: str | None, limit: int = 1600) -> str | None:
    if not quote:
        return None
    text = content.decode("utf-8", errors="replace")
    position = text.casefold().find(quote.casefold())
    if position < 0:
        return None
    start = max(0, position - 400)
    return text[start : start + limit]


def _hydrate_packet(
    folder: Path,
    packet: HistoricalSourcePacket,
    review: HistoricalSourceReview,
    store: ArtifactStore,
) -> HistoricalSourcePacket:
    rechecks = {item.source_id: item for item in review.rechecks}
    quote_reviews = {
        item.claim_id: item
        for recheck in review.rechecks
        for item in recheck.quote_reviews
    }
    sources: list[HistoricalSource] = []
    content_by_source: dict[str, bytes] = {}
    for source in packet.sources:
        recheck = rechecks.get(source.source_id)
        if recheck is None or recheck.content_artifact_id is None:
            sources.append(source)
            continue
        content = store.read_bytes(recheck.content_artifact_id)
        relative = Path("source_artifacts") / source.source_id / (
            "current-review" + _extension(recheck.media_type)
        )
        destination = folder / "evidence" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        content_by_source[source.source_id] = content
        sources.append(
            source.model_copy(
                update={
                    "snapshot_path": relative.as_posix(),
                    "content_hash": recheck.content_hash,
                    "media_type": recheck.media_type,
                    "retrieved_at": recheck.reviewed_at,
                    "provider": recheck.provider,
                    "fidelity": recheck.fidelity,
                    "status": HistoricalSourceStatus.HUMAN_REVIEW_REQUIRED,
                    "artifact_id": None,
                }
            )
        )
    claims = []
    for claim in packet.claims:
        result = quote_reviews.get(claim.claim_id)
        claims.append(
            claim.model_copy(
                update={
                    "quote_located": result.quote_located if result else claim.quote_located,
                    "review_status": result.review_status if result else claim.review_status,
                    "excerpt": (
                        _excerpt(content_by_source.get(claim.source_id, b""), claim.supporting_quote)
                        or claim.excerpt
                    ),
                }
            )
        )
    return packet.model_copy(update={"sources": tuple(sources), "claims": tuple(claims)})


def review_prepared_sources(
    root: Path,
    workspace: Path,
    provider: AcquisitionProvider,
    *,
    allow_search: bool = True,
) -> SourceReviewRunReport:
    root = root.resolve(strict=True)
    store = ArtifactStore(workspace.resolve() / "historical-source-review" / "artifacts")
    review_paths: list[str] = []
    reviewed = 0
    failed = 0
    candidates = 0
    demonstrations = 0
    retrieval_cache = {}
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        packet = load_source_packet(folder)
        if packet is None:
            continue
        demonstrations += 1
        result = HistoricalSourceReviewer(
            provider,
            store,
            partition=DatasetPartition.ADAPTATION,
            retrieval_cache=retrieval_cache,
        ).review(packet, allow_search=allow_search)
        hydrated = _hydrate_packet(folder, packet, result, store)
        _write_packet(folder, hydrated)
        path = folder / "evidence" / "source-review.json"
        _write_json(path, result.model_dump(mode="json"))
        review_paths.append(str(path))
        reviewed += sum(item.content_artifact_id is not None for item in result.rechecks)
        failed += sum(item.content_artifact_id is None for item in result.rechecks)
        candidates += len(result.replacement_candidates)
    return SourceReviewRunReport(
        demonstration_count=demonstrations,
        reviewed_source_count=reviewed,
        failed_source_count=failed,
        replacement_candidate_count=candidates,
        review_paths=tuple(review_paths),
    )


__all__ = [
    "SourcePreparationReport",
    "SourceReviewRunReport",
    "prepare_source_packets",
    "review_prepared_sources",
]

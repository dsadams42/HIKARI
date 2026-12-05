"""Prepare portable source packets and persist bounded live source reviews."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict

from hikari.acquisition.base import AcquisitionProvider
from hikari.core.redaction import is_sensitive_key, redact_text
from hikari.demonstrations.models import DatasetPartition
from hikari.demonstrations.sources import (
    HistoricalCandidateClaim,
    HistoricalCitationScope,
    HistoricalSource,
    HistoricalSourcePacket,
    HistoricalSourceStatus,
    SourceFidelity,
    load_source_packet,
    require_public_http_uri,
)
from hikari.demonstrations.tabular_products import PRODUCT_FILENAMES, as_csv
from hikari.evidence.store import ArtifactStore

if TYPE_CHECKING:
    from hikari.demonstrations.source_review import HistoricalSourceReview


class SourcePreparationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourcePreparationReport(SourcePreparationModel):
    demonstration_count: int
    output_rows_with_sources: int
    indexed_output_rows: int
    unique_source_count: int
    claim_count: int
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
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
            stream.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)



URL_PATTERN = re.compile(r"https?://[^\s<>\"']+")
URL_TRAILING_PUNCTUATION = ".,;:!?)]}"
URL_CONTAINER_PUNCTUATION = " \t\r\n[]{}(),;:\"'"


def _source_urls(row: dict[str, str]) -> tuple[str, ...]:
    urls: list[str] = []
    for field, raw in row.items():
        if not raw or is_sensitive_key(field) or redact_text(raw) != raw:
            continue
        for value in URL_PATTERN.findall(raw):
            normalized = value.rstrip(URL_TRAILING_PUNCTUATION)
            try:
                normalized = require_public_http_uri(normalized)
            except ValueError:
                continue
            if normalized not in urls:
                urls.append(normalized)
    return tuple(urls)


def _contains_only_urls(value: str) -> bool:
    if not value.strip():
        return False
    remainder = URL_PATTERN.sub("", value)
    return not remainder.strip(URL_CONTAINER_PUNCTUATION)


def _read_rows(path: Path) -> list[dict[str, str]]:
    text = as_csv(path.read_bytes(), path.suffix[1:])
    return [{str(key): str(value or "") for key, value in row.items()}
            for row in csv.DictReader(io.StringIO(text, newline=""))]


def _observation_id(row_index: int, row: dict[str, str]) -> str:
    material = json.dumps(
        [row_index, sorted(row.items())],
        ensure_ascii=False,
        sort_keys=True,
    )
    return _identifier("observation", material)


def _candidate_claims(
    row: dict[str, str], row_index: int, observation_id: str
) -> tuple[HistoricalCandidateClaim, ...]:
    claims: list[HistoricalCandidateClaim] = []
    for field_name, raw_value in row.items():
        value = raw_value.strip()
        if not value or _contains_only_urls(value) or is_sensitive_key(field_name) or redact_text(value) != value:
            continue
        material = json.dumps(
            [observation_id, field_name, value],
            ensure_ascii=False,
            sort_keys=True,
        )
        claims.append(
            HistoricalCandidateClaim(
                claim_id=_identifier("claim", material),
                observation_id=observation_id,
                row_index=row_index,
                field_name=field_name,
                reported_value=value,
                value_type="string",
            )
        )
    return tuple(claims)


def _existing_packet(folder: Path) -> HistoricalSourcePacket | None:
    manifest = folder / "evidence" / "source-manifest.json"
    if manifest.is_file():
        payload = json.loads(manifest.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and payload.get("schema_version") == 1:
            return None
    return load_source_packet(folder)


def _prepare_folder(folder: Path, product: Path) -> tuple[HistoricalSourcePacket, int, int]:
    rows = _read_rows(product)
    existing_packet = _existing_packet(folder)
    existing = (
        {source.cited_uri: source for source in existing_packet.sources}
        if existing_packet
        else {}
    )
    sources: dict[str, HistoricalSource] = {}
    claims: dict[str, HistoricalCandidateClaim] = {}
    scopes: list[HistoricalCitationScope] = []
    sourced_rows = 0
    indexed_rows = 0
    for row_index, row in enumerate(rows):
        urls = _source_urls(row)
        if not urls:
            continue
        sourced_rows += 1
        row_sources: list[str] = []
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
            row_sources.append(source.source_id)
        observation_id = _observation_id(row_index, row)
        row_claims = _candidate_claims(row, row_index, observation_id)
        for claim in row_claims:
            claims[claim.claim_id] = claim
        if row_claims:
            scopes.append(
                HistoricalCitationScope(
                    scope_id=_identifier("scope", observation_id),
                    observation_id=observation_id,
                    claim_ids=tuple(claim.claim_id for claim in row_claims),
                    source_ids=tuple(row_sources),
                )
            )
            indexed_rows += 1
    allowed_pairs = {
        (claim_id, source_id)
        for scope in scopes
        for claim_id in scope.claim_ids
        for source_id in scope.source_ids
    }
    preserved_links = (
        tuple(
            link
            for link in existing_packet.evidence_links
            if (link.claim_id, link.source_id) in allowed_pairs
        )
        if existing_packet
        else ()
    )
    return (
        HistoricalSourcePacket(
            sources=tuple(sorted(sources.values(), key=lambda item: item.source_id)),
            claims=tuple(sorted(claims.values(), key=lambda item: item.claim_id)),
            citation_scopes=tuple(scopes),
            evidence_links=preserved_links,
        ),
        sourced_rows,
        indexed_rows,
    )


def write_source_packet(
    folder: Path, packet: HistoricalSourcePacket
) -> tuple[Path, Path]:
    evidence = folder / "evidence"
    manifest_path = evidence / "source-manifest.json"
    index_path = evidence / "source-evidence-index.json"
    _write_json(
        index_path,
        {
            "schema_version": packet.schema_version,
            "claims": [claim.model_dump(mode="json", exclude_none=True) for claim in packet.claims],
            "citation_scopes": [
                scope.model_dump(mode="json", exclude_none=True)
                for scope in packet.citation_scopes
            ],
            "evidence_links": [
                link.model_dump(mode="json", exclude_none=True)
                for link in packet.evidence_links
            ],
        },
    )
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
    return manifest_path, index_path


def prepare_source_packets(root: Path) -> SourcePreparationReport:
    root = root.resolve(strict=True)
    folders = sorted(
        folder
        for folder in root.iterdir()
        if folder.is_dir()
        and (folder / "input.json").is_file()
    )
    pairs = []
    for folder in folders:
        products = [folder / name for name in PRODUCT_FILENAMES if (folder / name).is_file()]
        if not products:
            continue
        if len(products) != 1:
            raise ValueError(f"Choose one historical product for source preparation in {folder.name}.")
        pairs.append((folder, products[0]))
    paths: list[str] = []
    total_rows = 0
    indexed_rows = 0
    unique_uris: set[str] = set()
    claim_count = 0
    warnings: list[str] = []
    for folder, product in pairs:
        packet, sourced, indexed = _prepare_folder(folder, product)
        manifest_path, index_path = write_source_packet(folder, packet)
        paths.extend((str(manifest_path), str(index_path)))
        total_rows += sourced
        indexed_rows += indexed
        unique_uris.update(source.cited_uri for source in packet.sources)
        claim_count += len(packet.claims)
        if sourced != indexed:
            warnings.append(f"{folder.name}: indexed {indexed} of {sourced} sourced rows")
    return SourcePreparationReport(
        demonstration_count=len(pairs),
        output_rows_with_sources=total_rows,
        indexed_output_rows=indexed_rows,
        unique_source_count=len(unique_uris),
        claim_count=claim_count,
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
    sources: list[HistoricalSource] = []
    changed_sources: set[str] = set()
    for source in packet.sources:
        recheck = rechecks.get(source.source_id)
        if (recheck is None or recheck.content_artifact_id is None
                or (source.snapshot_path is not None and (
                    source.fidelity is SourceFidelity.ORIGINAL_BYTES or source.status is HistoricalSourceStatus.ARCHIVED
                ))):
            sources.append(source)
            continue
        content = store.read_bytes(recheck.content_artifact_id)
        if source.content_hash != recheck.content_hash:
            changed_sources.add(source.source_id)
        relative = Path("source_artifacts") / source.source_id / (
            f"review-{recheck.content_hash}" + _extension(recheck.media_type)
        )
        destination = folder / "evidence" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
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
    return packet.model_copy(update={
        "sources": tuple(sources),
        "evidence_links": tuple(link for link in packet.evidence_links if link.source_id not in changed_sources),
    })


def review_prepared_sources(
    root: Path,
    workspace: Path,
    provider: AcquisitionProvider,
    *,
    allow_search: bool = True,
    assert_scope: Callable[[], None] = lambda: None,
) -> SourceReviewRunReport:
    from hikari.demonstrations.source_review import HistoricalSourceReviewer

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
            assert_scope=assert_scope,
        ).review(packet, allow_search=allow_search)
        assert_scope()
        hydrated = _hydrate_packet(folder, packet, result, store)
        if tuple(source.content_hash for source in packet.sources) != tuple(
            source.content_hash for source in hydrated.sources
        ):
            (folder / "evidence" / "source-linking.json").unlink(missing_ok=True)
        write_source_packet(folder, hydrated)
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
    "write_source_packet",
]

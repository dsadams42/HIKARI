"""Read-only interoperability with source registries, holdings, and HTTP probes."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter

from hikari.inventory.tables import read_json


def public_uri_key(uri: str, *, ignore_trailing_slash: bool = False) -> str | None:
    if len(uri) > 2048 or any(char.isspace() or not char.isprintable() for char in uri) or "\\" in uri:
        return None
    try:
        parts = urlsplit(uri)
        host = (parts.hostname or "").rstrip(".").lower()
        port = parts.port
        query_fields = parse_qsl(parts.query, max_num_fields=64)
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or parts.username is not None or not host:
        return None
    if port not in (None, 80 if parts.scheme == "http" else 443):
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host or host.endswith((".localhost", ".local", ".internal", ".test", ".home.arpa")):
            return None
    else:
        if not address.is_global:
            return None
    sensitive = {"key", "api_key", "apikey", "token", "access_token", "password", "signature", "sig", "credential"}
    if any(name.lower() in sensitive or name.lower().startswith(("x-amz-", "x-goog-"))
           for name, _ in query_fields):
        return None
    path = parts.path or "/"
    if ignore_trailing_slash:
        path = path.rstrip("/")
    authority = f"[{host}]" if ":" in host else host
    return urlunsplit((parts.scheme, authority, path, parts.query, ""))


class CatalogModel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, str_strip_whitespace=True, hide_input_in_errors=True)


class SourceAttribute(CatalogModel):
    name: str = Field(min_length=1, max_length=300)
    description: str | None = None


class CatalogEvidence(CatalogModel):
    evidence_id: str
    supporting_url: str
    claim: str | None = None
    verification_status: str = "unverified"


class SourceRecord(CatalogModel):
    source_id: str = Field(min_length=1)
    primary_url: str
    documentation_url: str | None = None
    download_urls: tuple[str, ...] = Field(default=(), max_length=50)


class SourceExport(SourceRecord):
    name: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    attributes: tuple[SourceAttribute, ...] = Field(default=(), max_length=500)
    geographic_coverage: str | None = None
    temporal_coverage: str | None = None
    spatial_granularity: str | None = None
    formats: tuple[str, ...] = ()
    crs: str | None = None
    license_name: str | None = None
    license_url: str | None = None
    access_methods: tuple[str, ...] = ()
    estimated_size_bytes: int | None = Field(default=None, ge=0)
    validation_status: str = "unverified"
    evidence: tuple[CatalogEvidence, ...] = Field(default=(), max_length=100)


class Holding(CatalogModel):
    source_id: str
    research_directive: str


class HoldingEntry(CatalogModel):
    source: SourceRecord
    holding: Holding


class HoldingsExport(CatalogModel):
    version: Literal[1]
    entries: tuple[HoldingEntry, ...] = Field(max_length=5000)


class ResourceProbe(CatalogModel):
    requested_url: str
    final_url: str | None = None
    status: Literal["verified", "redirect_refused", "failed"]
    status_code: int | None = None
    content_length: int | None = Field(default=None, ge=0)
    checked_at: AwareDatetime


@dataclass(frozen=True)
class CatalogInputs:
    sources: tuple[SourceExport, ...]
    holdings: frozenset[str]
    probes: dict[str, ResourceProbe]
    digests: dict[str, list[str]]


def load_catalog(
    sources: list[Path], holdings: Path | None, probes: list[Path],
) -> CatalogInputs:
    if len(sources) > 10 or len(probes) > 10:
        raise ValueError("Provide at most ten source exports and ten probe reports.")
    records = []
    held_urls = set()
    probe_records: dict[str, ResourceProbe] = {}
    digests: dict[str, list[str]] = {"source_exports": [], "holdings": [], "probe_reports": []}
    source_list = TypeAdapter(Annotated[list[SourceExport], Field(max_length=5000)])
    for path in sources:
        payload, digest = read_json(path)
        records.extend(source_list.validate_python(payload if isinstance(payload, list) else [payload]))
        digests["source_exports"].append(digest)
    if holdings is not None:
        payload, digest = read_json(holdings)
        digests["holdings"].append(digest)
        for entry in HoldingsExport.model_validate(payload).entries:
            if entry.holding.source_id != entry.source.source_id:
                raise ValueError("Holding and source identifiers must match.")
            if entry.holding.research_directive == "exclude_rediscovery":
                uris = (entry.source.primary_url, entry.source.documentation_url, *entry.source.download_urls)
                held_urls.update(key for uri in uris if uri and (key := public_uri_key(uri, ignore_trailing_slash=True)))
    for path in probes:
        payload, digest = read_json(path)
        digests["probe_reports"].append(digest)
        if isinstance(payload, dict) and "probe" in payload:
            payload = payload["probe"]
        probe = ResourceProbe.model_validate(payload)
        key = public_uri_key(probe.requested_url)
        if key is not None and (key not in probe_records or probe.checked_at > probe_records[key].checked_at):
            probe_records[key] = probe
    return CatalogInputs(tuple(records), frozenset(held_urls), probe_records, digests)

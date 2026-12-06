"""Project preserved treatment artifacts into a treatment-neutral review input."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit


def read(path: Path, default=None):
    return json.loads(path.read_bytes()) if path.is_file() else default


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def text(value) -> str | None:
    if isinstance(value, str):
        return " ".join(value.split()) or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def page_identity(url: str | None) -> tuple[str, str, str]:
    parsed = urlsplit(url or "")
    return parsed.netloc.casefold(), parsed.path.rstrip("/"), parsed.query


def select(context: dict, *keys: str) -> str | None:
    return next((item for key in keys if (item := text(context.get(key)))), None)


def labels(context: dict, *keys: str) -> str | None:
    return ", ".join(dict.fromkeys(item for key in keys if (item := text(context.get(key))))) or None


def scalar_facts(context: dict) -> list[dict]:
    return [{"key": key, "value": value} for key, value in context.items()
            if isinstance(value, (str, int, float, bool))]


def cite(url, quote, *, source_id=None):
    return {"source_url": url, "quote": quote, "source_id": source_id}


def operational(state: str | None, has_claims=False) -> str:
    if state in {"completed", "succeeded", "complete", "success"}:
        return "completed"
    if state in {"partial", "incomplete", "exhausted", "budget_exhausted"} or has_claims:
        return "partial"
    if state in {"failed", "interrupted", "cancelled", "error"}:
        return "failed"
    if state in {"blocked", "pending", "unavailable", "unavailable_initialization", "not_dispatched", "not_run"}:
        return "deferred"
    return "unknown"


def read_table(connection, table: str, key: str) -> dict:
    column = {
        "source_artifacts": "artifact_id",
        "evidence_fragments": "fragment_id",
        "entities": "entity_id",
    }[table]
    if column != key:
        raise ValueError(f"Unexpected key for {table}")
    sql = f"SELECT {column}, content_json FROM {table}"
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return {identifier: json.loads(body) for identifier, body in connection.execute(sql)}
    return {}


def quote_location(location: dict) -> str:
    return ", ".join(f"{key} {value}" for key, value in location.items() if value is not None) or "preserved source fragment"


def source_chunk(url, locator, excerpt, sha, identifier=None) -> dict:
    return {"source_url": url, "locator": locator, "excerpt": excerpt,
            "original_sha256": sha, "source_id": identifier}


def _inside(root: Path, relative: str) -> Path | None:
    path = (root / relative).resolve()
    return path if path.is_relative_to(root.resolve()) else None


def hikari_cell(directory: Path) -> dict:
    execution = directory / "execution" if (directory / "execution").is_dir() else directory
    status_path = directory / "status.json"
    status = read(status_path, {})
    summary = read(execution / "summary.json", {})
    artifacts, fragments, entities = {}, {}, {}
    database = execution / "work" / "hikari.sqlite3"
    if database.is_file():
        with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as connection:
            artifacts = read_table(connection, "source_artifacts", "artifact_id")
            fragments = read_table(connection, "evidence_fragments", "fragment_id")
            entities = read_table(connection, "entities", "entity_id")
    evidence, issues = {}, []
    for artifact_id, artifact in artifacts.items():
        uri = artifact.get("source_uri")
        sha = artifact.get("content_hash")
        path = _inside(execution / "work" / "artifacts", artifact.get("local_path") or "")
        if not (uri and sha and path and path.is_file() and digest(path.read_bytes()) == sha):
            issues.append({"artifact_id": artifact_id, "source_url": uri, "status": "missing_or_unverified_original"})
            continue
        evidence[artifact_id] = (uri, sha)
    sources = []
    captured_fragments = {}
    for identifier, fragment in fragments.items():
        entry = evidence.get(fragment.get("artifact_id"))
        excerpt = text(fragment.get("content"))
        if entry and excerpt:
            url, sha = entry
            chunk = source_chunk(url, quote_location(fragment.get("location", {})), excerpt, sha, identifier)
            sources.append(chunk)
            captured_fragments[identifier] = chunk
    if not sources:
        for artifact_id, (url, sha) in evidence.items():
            artifact = artifacts[artifact_id]
            path = _inside(execution / "work" / "artifacts", artifact["local_path"])
            if path is not None:
                parsed = parse_document(path, artifact.get("media_type") or "")
                sources.extend(source_chunk(url, locator, excerpt, sha) for locator, excerpt in parsed)
    claims, abstentions, inventory = [], [], []
    observations = read(execution / "observations-for-review.json", {"observations": []})["observations"]
    for row in observations:
        observation = row["observation"]
        context = observation.get("scientific_context") or {}
        temporal = observation.get("temporal_context") or {}
        geography = observation.get("geographic_context") or {}
        extensions = observation.get("extensions") or {}
        identity = extensions.get("table_search_identity") or {}
        entity = entities.get(observation.get("entity_id"), {})
        entity_name = text(identity.get("label")) or next(iter(entity.get("labels", ())), None)
        uncertainty = observation.get("uncertainty") or {}
        identifier = observation["observation_id"]
        inventory.append({
            "raw_id": identifier, "validator_outcomes": observation.get("validator_outcomes", []),
            "processing_stage": observation.get("review_status"), "attribute_id": observation.get("attribute_id"),
            "evidence_fragment_ids": [item["fragment_id"] for item in row.get("evidence", [])],
        })
        if observation.get("value") is None and observation.get("missing_reason"):
            abstentions.append({"raw_id": identifier, "requirement_id": "facility_population",
                                "reason": observation["missing_reason"]})
            continue
        evidence_refs = row.get("evidence", [])
        supporting = text(extensions.get("supporting_quote"))
        references = []
        if supporting:
            matching = [item for item in evidence_refs
                        if supporting in captured_fragments.get(item["fragment_id"], {}).get("excerpt", "")]
            use_refs = matching or evidence_refs
            references = [cite(item["source_uri"], supporting, source_id=item["fragment_id"]) for item in use_refs[:1]]
        elif evidence_refs:
            linked = [captured_fragments[item["fragment_id"]] for item in evidence_refs
                      if item["fragment_id"] in captured_fragments]
            references = [cite(x["source_url"], x["excerpt"], source_id=x["source_id"]) for x in linked[:2]]
        claims.append({
            "raw_id": identifier, "requirement_id": "facility_population", "value": observation.get("value"),
            "unit": text(observation.get("unit")), "entity": text(entity_name),
            "time": labels(temporal, "reference_period", "period", "observation_date", "incident_date",
                           "reference_date", "date", "period_start", "period_end", "start_date", "end_date"),
            "geography": labels(geography, "municipality", "locality", "city", "country"),
            "scope": select(context, "scope", "population_scope", "reporting_scope", "quantity", "measurement_scope"),
            "qualifier": select(uncertainty, "qualifier", "operator", "kind", "type")
                         or select(context, "qualifier", "qualifiers", "bound"),
            "counted_unit": select(context, "counted_unit", "counted_object"),
            "measurement_type": select(context, "measurement_type", "measure_type", "measure", "quantity"),
            "measured_population": select(context, "measured_population", "population", "population_scope", "group_type"),
            "temporal_context": scalar_facts(temporal),
            "scientific_context": scalar_facts(context), "citations": references,
        })
    state = status.get("state") or summary.get("state")
    return {"state": state or "not_dispatched", "operational_completion": operational(state, bool(claims)),
            "claims": claims, "abstentions": abstentions, "sources": sources,
            "inventory": inventory, "source_issues": issues, "usage": summary}


class _VisibleHTML(HTMLParser):
    blocked = frozenset({"script", "style", "noscript", "svg", "template", "nav", "footer"})
    breaks = frozenset({"title", "p", "h1", "h2", "h3", "h4", "article", "div", "section", "li", "br", "tr"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.suppressed = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.blocked:
            self.suppressed.append(tag)
        if not self.suppressed and tag in self.breaks:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.suppressed and self.suppressed[-1] == tag:
            self.suppressed.pop()
        if not self.suppressed and tag in self.breaks:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.suppressed:
            self.parts.append(data)


def parse_document(path: Path, media_type: str) -> list[tuple[str, str]]:
    raw = path.read_bytes()
    if len(raw) > 20_000_000:
        return []
    if raw.startswith(b"%PDF-"):
        try:
            result = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, timeout=35, check=True)
        except (OSError, subprocess.SubprocessError):
            return []
        pages = result.stdout.decode("utf-8", errors="replace").split("\f")
        return [(f"page {index}; PDF layout extraction", passage)
                for index, page in enumerate(pages, 1) for passage in _segments(page)]
    charset = re.search(r"charset=([\w.-]+)", media_type, re.I)
    try:
        decoded = raw.decode(charset.group(1) if charset else "utf-8", errors="replace")
    except LookupError:
        decoded = raw.decode("utf-8", errors="replace")
    if "html" in media_type or re.search(r"<(?:!doctype html|html)\b", decoded[:600], re.I):
        html = _VisibleHTML()
        html.feed(decoded)
        decoded = "".join(html.parts)
    elif not (media_type.startswith("text/") or any(x in media_type for x in ("json", "xml", "csv"))):
        return []
    return [(f"visible text segment {i}", passage) for i, passage in enumerate(_segments(decoded), 1)]


def _segments(content: str):
    """Keep paragraph/line order and separate bounded overlapping source windows."""
    paragraphs = [item for raw in content.splitlines() if (item := text(raw))]
    block = []
    length = 0
    for paragraph in paragraphs:
        if block and length + len(paragraph) > 1500:
            yield " ".join(block)
            block = block[-1:] if len(block[-1]) <= 420 else []
            length = sum(len(item) + 1 for item in block)
        if len(paragraph) > 2600:
            for start in range(0, len(paragraph), 1200):
                yield paragraph[max(0, start - 120):start + 1350]
        else:
            block.append(paragraph)
            length += len(paragraph) + 1
    if block:
        yield " ".join(block)


def _capture_sources(directory: Path, manifest_path: Path) -> tuple[list[dict], list[dict]]:
    manifest = read(manifest_path, {})
    entries = manifest if isinstance(manifest, list) else (
        manifest.get("sources") or manifest.get("entries") or manifest.get("captures") or []
    )
    sources, issues = [], []
    for row in entries:
        path_value = row.get("path") or row.get("file") or row.get("local_path") or row.get("body_path")
        sha = row.get("sha256") or row.get("content_sha256") or row.get("byte_sha256")
        source_url = row.get("source_url") or row.get("url") or row.get("uri")
        path = _inside(directory, path_value) if path_value else None
        if path and not path.is_file():
            path = _inside(manifest_path.parent, path_value)
        if not (source_url and sha and path and path.is_file() and digest(path.read_bytes()) == sha):
            issues.append({"source_url": source_url, "status": row.get("status") or "missing_or_unverified_original"})
            continue
        media_type = row.get("content_type") or row.get("media_type") or ""
        parts = parse_document(path, media_type)
        if not parts:
            issues.append({"source_url": source_url, "status": "original_unparsed"})
        sources.extend(source_chunk(source_url, locator, excerpt, sha) for locator, excerpt in parts)
    return sources, issues


def _native_discovery_candidates(directory: Path, receipt: dict) -> tuple[list[dict], list[dict]]:
    claims, inventory = [], []
    for call in receipt.get("call_diagnostics", []):
        if call.get("web_enabled") is not True or not call.get("receipt_dir"):
            continue
        result_path = _inside(directory, call["receipt_dir"] + "/native-model-output")
        if result_path is None:
            continue
        outcome = read(result_path, {})
        for row in outcome.get("candidates", []):
            quotes = row.get("quotes") or []
            entity = row.get("facility_name_native") or row.get("source_facility_name")
            fields = row.get("structured_component_data") or []
            for index, datum in enumerate(fields):
                indexes = datum.get("supporting_quote_indexes") or []
                citations = [cite(row.get("source_url"), quotes[i]["text"])
                             for i in indexes if isinstance(i, int) and 0 <= i < len(quotes)]
                identifier = f"{row.get('candidate_id', 'discovery')}-{index}"
                inventory.append({"raw_id": identifier, "processing_stage": "discovery_candidate_only",
                                  "validator_outcomes": []})
                claims.append({
                    "raw_id": identifier, "requirement_id": "facility_population", "entity": entity,
                    "geography": labels(row, "source_locality", "source_country"),
                    "value": datum.get("value"), "unit": text(datum.get("unit")),
                    "scope": text(datum.get("geography_level")), "qualifier": text(datum.get("qualifier")),
                    "measurement_type": text(datum.get("component_type")), "time": text(datum.get("period_label")),
                    "scientific_context": scalar_facts({key: datum[key] for key in
                        ("time_basis", "source_value_text", "normalization_method") if key in datum}),
                    "citations": citations,
                })
    return claims, inventory


def native_cell(directory: Path) -> dict:
    receipt = read(directory / "receipt.json", {})
    run_id = receipt.get("run_id")
    relative_leads = receipt.get("lead_path") or f"lead_runs/{run_id}.json"
    leads_path = _inside(directory, relative_leads)
    payload = read(leads_path, {}) if leads_path else {}
    sources, issues = [], []
    capture_path = receipt.get("source_capture_manifest")
    if isinstance(capture_path, str) and (manifest := _inside(directory, capture_path)):
        sources, issues = _capture_sources(directory, manifest)
    claims, inventory = [], []
    for prefix, data_key in (("occupancy", "occupancy_data"), ("component", "component_data"),
                             ("allocated_component", "allocated_component_data")):
        for lead_index, lead in enumerate(payload.get(prefix + "_leads", [])):
            allocated = prefix == "allocated_component"
            direct = prefix == "occupancy"
            location = lead.get("location") or lead.get("facility_location") or {}
            identity = lead.get("facility_identity_claim") or {}
            entity = select(location, "facility_name", "facility_name_native") or select(identity, "source_facility_name")
            geography = labels(location, "city_or_region", "country")
            references = ([cite(lead.get("facility_source_url"), lead.get("facility_evidence_quote")),
                           cite(lead.get("regional_source_url"), lead.get("regional_evidence_quote"))]
                          if allocated else [cite(lead.get("source_url"), lead.get("evidence_quote"))])
            for index, datum in enumerate([lead] if allocated else lead.get(data_key, [])):
                raw_id = f"{prefix}-{lead_index}-{index}"
                kind = "event attendance" if direct else text(datum.get("component_type"))
                population = text(datum.get("group_type"))
                scope = population or labels(datum, "geography_level", "denominator_scope")
                qualifier = select(datum, "qualifier")
                if not qualifier and "approximate_count" in lead.get("review_flags", []):
                    qualifier = "approximately"
                value = datum.get("count") if direct else datum.get("allocated_value" if allocated else "value")
                unit = "people" if direct else select(datum, "unit")
                inventory.append({"raw_id": raw_id, "processing_stage": "submitted_native_lead",
                                  "native_lead_index": lead_index, "native_measurement_index": index,
                                  "validator_outcomes": lead.get("review_flags", [])})
                claims.append({
                    "raw_id": raw_id, "requirement_id": "facility_population", "entity": entity,
                    "geography": geography, "value": value, "unit": unit,
                    "counted_unit": population if direct else None, "scope": scope,
                    "measurement_type": kind, "measured_population": population, "qualifier": qualifier,
                    "time": labels(lead, "incident_date", "incident_time") or select(datum, "period_label"),
                    "temporal_context": scalar_facts({key: datum[key] for key in ("time_basis", "period_label")
                                                      if key in datum}),
                    "scientific_context": scalar_facts({key: datum[key] for key in ("source_value_text", "geography_level")
                                                        if key in datum}),
                    "citations": references,
                })
    if not claims:
        claims, inventory = _native_discovery_candidates(directory, receipt)
    state = receipt.get("status") or receipt.get("state")
    if receipt.get("validation_valid") is False and state == "completed":
        state = "partial" if claims else "failed"
    return {"state": state or "not_dispatched", "operational_completion": operational(state, bool(claims)),
            "claims": claims, "abstentions": [], "sources": sources, "inventory": inventory,
            "source_issues": issues, "usage": receipt}


def _file_evidence(inputs: Path, source: dict) -> tuple[Path | None, str | None]:
    try:
        evidence_path = _inside(inputs, source["evidence_file"])
        publisher_path = _inside(inputs, source["publisher_file"])
        if not (evidence_path and publisher_path and evidence_path.is_file() and publisher_path.is_file()):
            return None, "missing_frozen_source"
        if digest(evidence_path.read_bytes()) != source["evidence_sha256"]:
            return None, "evidence_digest_mismatch"
        if digest(publisher_path.read_bytes()) != source["publisher_sha256"]:
            return None, "publisher_digest_mismatch"
    except (KeyError, OSError):
        return None, "publisher_or_evidence_unavailable"
    return evidence_path, None


def _displacement_sources(case: dict, inputs: Path) -> tuple[list[dict], list[dict], dict]:
    result, issues = [], []
    references = {}
    sources = list(case["sources"])
    if case.get("reference_geography"):
        sources.append(case["reference_geography"])
    for source in sources:
        url, sha, locator = (source[key] for key in ("source_uri", "publisher_sha256", "source_locator"))
        identifier = source.get("source_id")
        path, reason = _file_evidence(inputs, source)
        if not path:
            issues.append({"source_url": url, "status": reason})
            continue
        if path.suffix != ".geojson":
            excerpt = text(path.read_text(encoding="utf-8"))
            if excerpt:
                result.append(source_chunk(url, locator, excerpt, sha, identifier))
            continue
        geographic = read(path, {})
        for index, feature in enumerate(geographic.get("features", [])):
            geometry = feature.get("geometry") or {}
            properties = feature.get("properties") or {}
            identifier = str(properties.get("OBJECTID", feature.get("id", index)))
            kind = text(geometry.get("type"))
            if not kind:
                continue
            reference = references[identifier] = {
                "type": kind, "geometry": geometry, "properties": properties, "source_url": url,
            }
            # Record a reproducible source geometry profile and keep exact coordinates in the pinned file.
            line = f"Feature {identifier}: {kind}; properties {json.dumps(reference['properties'], ensure_ascii=False, sort_keys=True)}"
            source_location = f"{locator}; GeoJSON feature {index + 1}"
            result.append(source_chunk(url, source_location, line, sha, f"geojson-{identifier}"))
    return result, issues, references


def _date_time(context: dict) -> str | None:
    return labels(context, "reference_period", "reporting_period", "observation_date", "incident_date", "report_date",
                  "reference_date", "date", "reference_start", "reference_end", "period_start", "period_end", "period")


def displacement_cell(directory: Path, case: dict, inputs: Path) -> dict:
    result = read(directory / "review-input.json", {})
    summary = read(directory / "summary.json", {})
    sources, issues, geometry_reference = _displacement_sources(case, inputs)
    source_by_id = {row.get("source_id"): row for row in sources}
    products = {key: result.get(key) or [] for key in ("population", "geography", "relationships", "linked_spatial")}
    claims, abstentions, inventory = [], [], []
    claims_by_id = {}
    for row in result.get("claims", []):
        attribute = (row.get("attribute") or row.get("field") or "").casefold()
        context = row.get("context") or {}
        scientific = context.get("scientific_context") or {}
        temporal = context.get("temporal_context") or {}
        geographic = context.get("geographic_context") or {}
        uncertainty = context.get("uncertainty") or {}
        record = row["claim_id"]
        cited = [cite(item.get("source_uri") or item.get("source_url"), item.get("quote"),
                      source_id=item.get("source_id")) for item in row.get("citations", [])]
        entity = (select(geographic, "site_name", "place", "shelter_name", "feature_name", "reporting_area")
                  or select(scientific, "site_name", "shelter_name", "entity_name", "feature_name")
                  or text(row.get("entity")))
        target = "displacement_population"
        if any(key in attribute for key in ("latitude", "longitude", "coordinates", "geometry", "location_point")):
            inventory.append({"raw_id": record, "attribute": attribute, "processing_stage": row.get("status"),
                              "validator_outcomes": row.get("validation"), "projection": "coordinate_checked_with_geography"})
            continue
        if not (any(token in attribute for token in ("population", "count", "total", "evacuee",
                                                     "resident", "household", "people", "individual", "person"))
                or (row.get("value") is None and context.get("missing_reason"))):
            inventory.append({"raw_id": record, "attribute": attribute, "processing_stage": row.get("status"),
                              "validator_outcomes": row.get("validation"), "projection": "supporting_nonmeasure_field"})
            continue
        inventory.append({"raw_id": record, "attribute": attribute, "processing_stage": row.get("status"),
                          "validator_outcomes": row.get("validation")})
        if row.get("value") is None and context.get("missing_reason"):
            abstentions.append({"raw_id": record, "requirement_id": target, "reason": context["missing_reason"]})
            continue
        item = {
            "raw_id": record, "requirement_id": target, "entity": entity, "value": row.get("value"),
            "unit": text(row.get("unit")), "time": _date_time(temporal),
            "scope": select(scientific, "scope", "reporting_scope", "population_scope", "measurement_scope", "quantity"),
            "geography": select(geographic, "place", "reporting_area", "site_name"),
            "qualifier": select(uncertainty, "qualifier", "operator", "kind", "type")
                         or select(scientific, "qualifier", "qualifiers", "bound"),
            "counted_unit": select(scientific, "counted_unit", "counted_object"),
            "measurement_type": select(scientific, "measurement_type", "measure_kind", "quantity") or attribute,
            "measured_population": select(scientific, "population", "population_definition", "cohort", "measured_population"),
            "temporal_context": scalar_facts(temporal), "scientific_context": scalar_facts(scientific),
            "citations": cited,
        }
        claims.append(item)
        claims_by_id[record] = item

    shape_failures = []
    geometry_by_id = {}
    valid_geometry_ids = set()
    matched_publisher_geometry = []
    for index, row in enumerate(products["geography"]):
        from shapely.geometry import shape
        identifier = select(row, "reference_id", "feature_id", "geometry_id", "site_id", "id") or f"feature-{index}"
        name = select(row, "name", "site_name", "entity", "entity_id", "label", "reference_feature") or identifier
        geometry = row.get("geometry") or {}
        kind = text(geometry.get("type")) if isinstance(geometry, dict) else None
        try:
            parsed = shape(geometry)
            minx, miny, maxx, maxy = parsed.bounds
            valid = not (parsed.is_empty or not parsed.is_valid or minx < -180 or maxx > 180 or miny < -90 or maxy > 90)
        except (ValueError, IndexError, KeyError, TypeError):
            valid = False
        if not valid:
            shape_failures.append(identifier)
        else:
            valid_geometry_ids.add(identifier)
        source = source_by_id.get(f"geojson-{identifier}")
        if valid and identifier in geometry_reference and parsed.equals(shape(geometry_reference[identifier]["geometry"])):
            matched_publisher_geometry.append(identifier)
        citations = [] if source is None else [cite(source["source_url"], source["excerpt"],
                                                     source_id=source["source_id"])]
        if not citations:
            refs = row.get("citations") or row.get("evidence") or []
            if isinstance(refs, list):
                citations = [cite(item.get("source_uri") or item.get("source_url"), item.get("quote"),
                                  source_id=item.get("source_id")) for item in refs if isinstance(item, dict)]
        if kind:
            claim = {"raw_id": f"geometry-{identifier}", "requirement_id": "displacement_geography",
                     "value": kind.casefold(), "entity": name, "scope": select(row, "role", "location_role",
                     "geography_type", "feature_role", "scope"), "time": _date_time(row) or select(row, "vintage"),
                     "scientific_context": scalar_facts({"geometry_valid_coordinates": valid}),
                     "citations": citations}
            claims.append(claim)
            geometry_by_id[identifier] = claim

    resolved_links = 0
    orphan_links = 0
    for index, row in enumerate(products["relationships"]):
        identifier = select(row, "relationship_id", "link_id", "id") or f"relationship-{index}"
        observation_id = select(row, "observation_id", "population_record_id", "record_id")
        geometry_id = select(row, "reference_id", "feature_id", "geometry_id", "site_id")
        state = select(row, "status", "relationship_status")
        if state in {"resolved", "matched", "linked", "supported", "exact"}:
            resolved_links += 1
            observed = claims_by_id.get(observation_id, {})
            location = geometry_by_id.get(geometry_id, {})
            if not (observation_id and geometry_id and geometry_id in valid_geometry_ids):
                orphan_links += 1
            claims.append({
                "raw_id": identifier, "requirement_id": "displacement_relationship", "value": True,
                "entity": observed.get("entity") or location.get("entity"),
                "scope": observed.get("scope") or location.get("scope"),
                "time": observed.get("time"), "citations": observed.get("citations", []) + location.get("citations", []),
                "scientific_context": scalar_facts({k: row[k] for k in
                    ("reason", "grain_status", "temporal_status", "scope_status", "geometry_status") if k in row}),
            })
        elif (reason := select(row, "reason", "missing_reason")) and not geometry_id:
            abstentions.append({"raw_id": identifier, "requirement_id": "displacement_relationship", "reason": reason})

    state = result.get("operational_outcome") or summary.get("outcome")
    return {"state": state or "not_dispatched", "operational_completion": operational(state, bool(claims)),
            "claims": claims, "abstentions": abstentions, "sources": sources, "source_issues": issues,
            "inventory": inventory, "usage": result.get("usage") or summary.get("usage") or {},
            "product_diagnostics": {
                "row_counts": {key: len(rows) for key, rows in products.items()},
                "resolved_relationship_rows": resolved_links, "resolved_relationships_missing_valid_geographic_ids": orphan_links,
                "empty_or_invalid_geometry_ids": shape_failures,
                "verified_reference_geometry_matches": matched_publisher_geometry,
                "named_draft_deliverables": list(result.get("products") or {}),
                "execution_kind": summary.get("execution_kind"),
                "acquisition_autonomy": summary.get("acquisition_autonomy"),
                "review_input_present": bool(result),
            }}

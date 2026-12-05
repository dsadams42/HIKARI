"""Prepare a separate Houston historical treatment from publisher PDF page 1."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from hikari.application.services import EvidenceInput
from hikari.compiler.models import ScientificTask
from hikari.projects.loader import load_project_package, package_digest
from hikari.projects.models import ProjectPackage

from run_harvey_continuity import read_case, read_json, write_json


DATE = re.compile(r"\bAugust\s+30\s*,?\s*2017\b", re.IGNORECASE)
VENUE = re.compile(r"\bGeorge\s+R\.?\s+Brown\s+Convention\s+Center\b", re.IGNORECASE)
ADDRESS = re.compile(r"\b1001\s+(?:Avenida|Ave\.?)\s+de\s+las\s+Americas\b", re.IGNORECASE)
COUNT = re.compile(r"\bcount\s+has\s+now\s+gotten\s+up\s+(?:to\s+)?10,000\s+individuals\b", re.IGNORECASE)
SHORT_VENUE = re.compile(r"\bhere\s+at\s+the\s+(George\s+R\.?\s+Brown)\b", re.IGNORECASE)
VARIANT_ID = "historical-harvey-houston-2017-publisher-page"
FALLBACK_ID = "historical-harvey-houston-2017-indexed-heading"
TRANSCRIPTION = Path(__file__).with_name("harvey-publisher-index-transcription.json")
CITY_HOSTS = frozenset({"www.houstontx.gov", "houstontx.gov", "preflight.houstontx.gov"})
MINUTES_PATH = "/citysec/agenda/2017/20170829.pdf"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def publisher_span(page: bytes) -> tuple[bytes, dict[str, re.Match[str]]]:
    """Retain the complete contiguous prefix from the dated heading through the assertion."""
    text = page.decode("utf-8", errors="strict")
    matches = {name: pattern.search(text) for name, pattern in {
        "date": DATE, "full_venue": VENUE, "address": ADDRESS, "reported_count": COUNT, "venue_alias": SHORT_VENUE,
    }.items()}
    if any(match is None for match in matches.values()):
        missing = ", ".join(name for name, match in matches.items() if match is None)
        raise ValueError(f"The PDF page does not verify the expected historical markers: {missing}.")
    count_end = matches["reported_count"].end()
    if any(match.end() > count_end for name, match in matches.items() if name != "reported_count"):
        raise ValueError("Dated facility identity must precede or accompany the reported numerical assertion.")
    line_end = text.find("\n", count_end)
    if line_end == -1:
        line_end = len(text)
    excerpt = text[:line_end].encode("utf-8")
    if not page.startswith(excerpt) or len(excerpt) > 8000:
        raise ValueError("The original dated span must be a bounded contiguous prefix of page 1.")
    return excerpt, matches


def fragment_anchors(excerpt: bytes, matches: dict[str, re.Match[str]]) -> tuple[dict[int, str], dict[str, list[str]]]:
    text = excerpt.decode("utf-8")
    position = 0
    ranges = []
    for line in text.splitlines(keepends=True):
        if line.strip():
            ranges.append((position, position + len(line)))
        position += len(line)
    overrides: dict[int, str] = {}
    anchor_ids: dict[str, list[str]] = {}
    digest = sha256(excerpt)
    for anchor, match in matches.items():
        identifiers = []
        for index, (start, end) in enumerate(ranges):
            if start < match.end() and end > match.start():
                identifiers.append(overrides.setdefault(index, f"fragment-harvey-{digest[:16]}-{index + 1}"))
        if not identifiers:
            raise ValueError(f"The extracted text has no auditable line for {anchor}.")
        anchor_ids[anchor] = identifiers
    return overrides, anchor_ids


def public_alias(
    package: ProjectPackage, aliases: tuple[str, str], semantic_type: str, anchors: dict[str, list[str]],
) -> ProjectPackage:
    if package.entity_resolution_candidates:
        raise ValueError("Resolve any previous identity candidates before binding this development alias.")
    full, short = aliases
    evidence_ids = tuple(dict.fromkeys(
        ident for anchor in ("date", "full_venue", "address", "venue_alias") for ident in anchors[anchor]
    ))
    return ProjectPackage.model_validate({
        **package.model_dump(),
        "package_version": package.package_version + "-publisher",
        "entity_resolution_candidates": [{
            "entity": {
                "entity_id": "houston-grb-harvey-shelter-reference",
                "semantic_type": semantic_type, "labels": [full],
            },
            "aliases": [short] if short != full else [], "evidence_fragment_ids": evidence_ids,
        }],
    })


def prepare(
    publisher_pdf: Path, acquisition_receipt: Path, package: ProjectPackage, output: Path, *,
    semantic_type: str | None = None,
) -> dict:
    receipt = read_json(acquisition_receipt)
    uri = urlsplit(receipt["uri"])
    if (uri.scheme != "https" or uri.hostname not in CITY_HOSTS or uri.path != MINUTES_PATH
            or receipt.get("provider") != "direct-http" or receipt.get("mode", "live") != "live"):
        raise ValueError("Use the byte-preserving direct acquisition receipt from the City of Houston publisher.")
    source = publisher_pdf.read_bytes()
    if (not source.startswith(b"%PDF-")
            or receipt.get("content_hash", receipt.get("sha256")) != sha256(source)
            or receipt.get("bytes", len(source)) != len(source) or len(source) > 20_000_000):
        raise ValueError("Publisher PDF bytes must match the receipt and the bounded file limit.")
    extraction = ["pdftotext", "-f", "1", "-l", "1", "-layout", "-enc", "UTF-8", "-nopgbrk"]
    page = subprocess.run([*extraction, str(publisher_pdf), "-"], capture_output=True, check=True, timeout=30).stdout
    excerpt, markers = publisher_span(page)
    overrides, anchors = fragment_anchors(excerpt, markers)
    names = (" ".join(markers["full_venue"].group().split()), " ".join(markers["venue_alias"].group(1).split()))
    prepared = public_alias(package, names, semantic_type, anchors) if semantic_type is not None else package
    source_uri = uri._replace(fragment="page=1").geturl()
    task, _ = read_case()
    task = task.model_copy(update={"task_id": VARIANT_ID})
    evidence = EvidenceInput(
        source_uri=source_uri, content=excerpt, media_type="text/plain",
        publisher="Houston City Secretary", language="en", fragment_id_overrides=overrides,
        metadata={
            "source_locator": "City Council minutes, page 1, dated meeting header and Mayor's report",
            "source_page": 1, "evidence_fidelity": "bounded_exact_publisher_pdf_text",
            "publisher_pdf_sha256": sha256(source), "publisher_page_text_sha256": sha256(page),
            "page_text_byte_start": 0, "page_text_byte_end": len(excerpt),
        },
    )
    output.mkdir(parents=True)
    for name, content in (("council-minutes.pdf", source), ("publisher-page-1.txt", page), ("bounded-evidence.txt", excerpt)):
        (output / name).write_bytes(content)
    write_json(output / "case.json", {
        "task": task.model_dump(mode="json"),
        "source": evidence.model_dump(mode="json", exclude={"content"}),
    })
    write_json(output / "candidate.json", prepared.model_dump(mode="json"))
    result = {
        "publisher_uri": source_uri, "pdf_sha256": sha256(source),
        "page_1_sha256": sha256(page), "bounded_evidence_sha256": sha256(excerpt),
        "bounded_page_extraction": extraction, "selected_byte_range": [0, len(excerpt)],
        "date_venue_address_and_count_verified": True, "excerpt_fragment_anchors": anchors,
        "original_candidate_sha256": package_digest(package), "prepared_candidate_sha256": package_digest(prepared),
        "identity_alias": {
            "full_publisher_name": names[0], "report_alias": names[1], "semantic_type": semantic_type,
            "basis": "The same dated report identifies the public civic venue in its heading and by an abbreviated name in the count.",
            "explicit_geometry_or_historical_footprint": False,
        } if semantic_type is not None else None,
    }
    write_json(output / "preparation-receipt.json", result)
    return result


def prepare_indexed(
    package: ProjectPackage, output: Path, *, semantic_type: str | None = None, transcription: Path = TRANSCRIPTION,
) -> dict:
    """Preserve the reviewer-transcribed heading independently from the original count excerpt."""
    index = read_json(transcription)
    heading = index["dated_heading"].encode("utf-8")
    task, original = read_case()
    task = task.model_copy(update={"task_id": FALLBACK_ID})
    if (len(original) != 1 or original[0].source_uri != index["source_uri"]
            or not DATE.search(heading.decode()) or not COUNT.search(original[0].content.decode())):
        raise ValueError("The indexed and original passages must identify the same source page and retain the reported count.")
    abbreviated = SHORT_VENUE.search(original[0].content.decode())
    if abbreviated is None or not heading.decode().startswith(abbreviated.group(1) + ","):
        raise ValueError("The indexed heading and the report must share the exact publisher venue name.")
    shared_name = abbreviated.group(1)
    heading_id = "fragment-harvey-indexed-heading-" + sha256(heading)[:16]
    count_id = "fragment-harvey-original-count-" + sha256(original[0].content)[:16]
    evidence = (
        EvidenceInput(source_uri=index["source_uri"], media_type="text/plain", content=heading,
                      publisher="Houston City Secretary", language="en", fragment_id_overrides={0: heading_id},
                      metadata={"source_locator": index["heading_locator"],
                                "evidence_fidelity": index["source_representation"]}),
        original[0].model_copy(update={"fragment_id_overrides": {0: count_id}}),
    )
    prepared = public_alias(package, (shared_name, shared_name), semantic_type, {
        "date": [heading_id], "full_venue": [heading_id], "address": [], "venue_alias": [count_id],
    }) if semantic_type is not None else package
    names = ("indexed-heading.txt", "original-count-excerpt.txt")
    output.mkdir(parents=True)
    for path, item in zip(names, evidence, strict=True):
        (output / path).write_bytes(item.content)
    write_json(output / "case.json", {
        "task": task.model_dump(mode="json"),
        "indexed_sources": [
            {"file": path, "sha256": sha256(item.content), "source": item.model_dump(mode="json", exclude={"content"})}
            for path, item in zip(names, evidence, strict=True)
        ],
    })
    write_json(output / "candidate.json", prepared.model_dump(mode="json"))
    result = {
        "publisher_uri": index["source_uri"], "source_representation": index["source_representation"],
        "publisher_pdf_sha256": None,
        "passage_sha256": {name: sha256(item.content) for name, item in zip(names, evidence, strict=True)},
        "dated_heading_and_count_are_separate_passages": True,
        "original_candidate_sha256": package_digest(package), "prepared_candidate_sha256": package_digest(prepared),
        "identity_alias": {
            "same_publisher_name": shared_name, "semantic_type": semantic_type,
            "evidence_fragment_ids": [heading_id, count_id],
            "basis": "Only exact naming correspondence within the public document heading and report is supplied.",
            "explicit_geometry_or_historical_footprint": False,
        } if semantic_type is not None else None,
    }
    write_json(output / "preparation-receipt.json", result)
    return result


def load_prepared_case(directory: Path) -> tuple[ScientificTask, tuple[EvidenceInput, ...]]:
    manifest = read_json(directory / "case.json")
    receipt = read_json(directory / "preparation-receipt.json")
    if "indexed_sources" in manifest:
        evidence = []
        for item in manifest["indexed_sources"]:
            name = item["file"]
            if name not in {"indexed-heading.txt", "original-count-excerpt.txt"}:
                raise ValueError("Unknown indexed evidence filename.")
            content = (directory / name).read_bytes()
            if sha256(content) != item["sha256"] or item["sha256"] != receipt["passage_sha256"].get(name):
                raise ValueError("The indexed passage does not match its recorded contents.")
            evidence.append(EvidenceInput.model_validate({**item["source"], "content": content}))
        return ScientificTask.model_validate(manifest["task"]), tuple(evidence)
    for name, key in (("council-minutes.pdf", "pdf_sha256"), ("publisher-page-1.txt", "page_1_sha256"),
                      ("bounded-evidence.txt", "bounded_evidence_sha256")):
        if sha256((directory / name).read_bytes()) != receipt[key]:
            raise ValueError(f"Prepared evidence {name} no longer matches the publisher evidence receipt.")
    evidence = EvidenceInput.model_validate({**manifest["source"], "content": (directory / "bounded-evidence.txt").read_bytes()})
    return ScientificTask.model_validate(manifest["task"]), (evidence,)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pdf", type=Path)
    source.add_argument("--indexed-fallback", action="store_true", help="Use the scoped publisher index transcript.")
    parser.add_argument("--acquisition-receipt", type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--identity-semantic-type", help="Bind the exact venue alias to this previously observed semantic type.")
    args = parser.parse_args()
    package = load_project_package(args.candidate)
    if args.indexed_fallback:
        if args.acquisition_receipt is not None:
            parser.error("The indexed route uses the archived transcript, without a publisher acquisition receipt.")
        result = prepare_indexed(package, args.output, semantic_type=args.identity_semantic_type)
    else:
        if args.acquisition_receipt is None:
            parser.error("The publisher PDF route requires --acquisition-receipt.")
        result = prepare(args.pdf, args.acquisition_receipt, package, args.output,
                         semantic_type=args.identity_semantic_type)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()

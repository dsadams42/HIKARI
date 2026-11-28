"""Project package loading, stable hashing, and comparison."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from hikari.projects.models import ProjectPackage


def load_project_package(path: Path) -> ProjectPackage:
    """Load a JSON or YAML project package and validate the complete contract."""

    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data: Any = json.loads(text)
    elif path.suffix.lower() in {".yaml", ".yml"}:
        data = yaml.safe_load(text)
    else:
        raise ValueError("project packages must be JSON or YAML")
    if not isinstance(data, dict):
        raise ValueError("project package root must be an object")
    return ProjectPackage.model_validate(data)


def package_digest(package: ProjectPackage) -> str:
    """Return a stable SHA-256 digest of all executable package content."""

    return package_content_digest(package_document(package))


def package_document(package: ProjectPackage) -> dict[str, Any]:
    """Serialize optional new policy only when present, preserving legacy digests."""
    document = package.model_dump(mode="json")
    for field in ("location_resolution_policy", "search_probe_policy"):
        if document[field] is None:
            del document[field]
    validation = document["validation_policy"]
    if validation is not None and not validation["quote_requirements"]:
        del validation["quote_requirements"]
    coverage = document["coverage_objective"]
    if coverage is not None and not coverage["entity_evidence_alternatives"]:
        del coverage["entity_evidence_alternatives"]
    return document


def package_content_digest(content: dict[str, Any]) -> str:
    """Hash the exact stored package document without materializing new defaults."""

    canonical = json.dumps(
        content,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


@dataclass(frozen=True)
class PackageComparison:
    left_digest: str
    right_digest: str
    same_project: bool
    changed_sections: tuple[str, ...]


def compare_packages(left: ProjectPackage, right: ProjectPackage) -> PackageComparison:
    left_data = left.model_dump(mode="json")
    right_data = right.model_dump(mode="json")
    sections = tuple(
        sorted(
            key
            for key in set(left_data) | set(right_data)
            if left_data.get(key) != right_data.get(key)
        )
    )
    return PackageComparison(
        left_digest=package_digest(left),
        right_digest=package_digest(right),
        same_project=left.project_id == right.project_id,
        changed_sections=sections,
    )

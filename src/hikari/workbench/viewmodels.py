"""Pure workbench projections with no Streamlit dependencies."""

from __future__ import annotations

import json
import os
import shutil
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from hikari.core.capability_registry import default_capability_registry
from hikari.multilingual.catalog import ModelCatalog, ModelStore
from hikari.persistence.database import Database
from hikari.persistence.repository import ScientificRepository
from hikari.review.service import ReviewService


def project_summary(project: Path) -> dict[str, Any]:
    demonstrations = tuple((project / "demonstrations").glob("example_*"))
    packages = tuple(project.glob("adaptation*/project-package.json"))
    database_path = project / "execution" / "hikari.sqlite3"
    observations = 0
    if database_path.is_file():
        observations = ScientificRepository(Database(database_path)).observation_count()
    return {
        "project_id": project.name,
        "demonstrations": len(demonstrations),
        "packages": len(packages),
        "observations": observations,
    }


def observation_rows(repository: ScientificRepository) -> list[dict[str, Any]]:
    review = ReviewService(repository)
    return [
        {
            "observation_id": item.observation_id,
            "entity_id": item.entity_id,
            "attribute": item.attribute_id,
            "value": json.dumps(item.value, ensure_ascii=False, sort_keys=True),
            "unit": item.unit,
            "evidence_count": len(item.evidence_fragment_ids),
            "review_status": review.status(item.observation_id).value,
        }
        for item in repository.list_observations()
        if repository.entity_normalization_output_id(item.observation_id) is None
    ]


def multilingual_observation(
    repository: ScientificRepository,
    observation_id: str,
    *,
    catalog: ModelCatalog | None = None,
) -> dict[str, Any]:
    """Project multilingual lineage without exposing managed filesystem paths."""

    observation = repository.get_observation(observation_id)
    fragments = []
    for fragment_id in observation.evidence_fragment_ids:
        fragment = repository.get_fragment(fragment_id)
        artifact = repository.get_artifact(fragment.artifact_id)
        fragments.append(
            {
                "fragment_id": fragment.fragment_id,
                "artifact_id": artifact.artifact_id,
                "source_uri": artifact.source_uri,
                "content_hash": artifact.content_hash,
                "location": fragment.location.model_dump(mode="json"),
                "original_text": fragment.content,
                "authoritative_source": True,
            }
        )
    catalog_by_digest = {
        item.model_digest: item for item in (catalog.entries if catalog else ())
    }
    translations = []
    requires_review = False
    for translation_id in observation.translation_record_ids:
        item = repository.get_translation(translation_id)
        entry = catalog_by_digest.get(item.model_digest)
        failed = tuple(
            check.model_dump(mode="json")
            for check in item.preservation_checks
            if not check.passed
        )
        requires_review = requires_review or item.review_required or bool(failed)
        translations.append(
            {
                "translation_id": item.translation_id,
                "fragment_id": item.fragment_id,
                "literal_text": item.literal_text,
                "derived": True,
                "source_language": item.source_language,
                "target_language": item.target_language,
                "route": list(item.route),
                "provider_id": item.provider_id,
                "provider_version": item.provider_version,
                "request_id": item.request_id,
                "runtime_ms": item.runtime_ms,
                "model_id": item.model_id,
                "model_digest": item.model_digest,
                "license": (
                    item.provider_metadata.get("license")
                    or (entry.license if entry is not None else None)
                ),
                "upstream_revision": (
                    item.provider_metadata.get("upstream_revision")
                    or (entry.upstream_revision if entry is not None else None)
                ),
                "disposition": item.disposition.value,
                "failed_checks": list(failed),
                "warnings": list(item.warnings),
                "review_required": item.review_required,
            }
        )
    interpretations = []
    for interpretation_id in observation.translation_interpretation_ids:
        item = repository.get_translation_interpretation(interpretation_id)
        requires_review = requires_review or item.review_required
        interpretations.append(
            {
                "interpretation_id": item.interpretation_id,
                "translation_id": item.translation_id,
                "interpreted_text": item.interpreted_text,
                "derived": True,
                "backend_id": item.backend_id,
                "model_id": item.model_id,
                "glossary_refs": list(item.glossary_refs),
                "alternatives": list(item.alternatives),
                "warnings": list(item.warnings),
                "review_required": item.review_required,
            }
        )
    return {
        "observation_id": observation_id,
        "fragments": fragments,
        "translations": translations,
        "interpretations": interpretations,
        "requires_review": requires_review,
    }


def multilingual_diagnostics(
    workspace: Path,
    *,
    catalog_path: Path | None = None,
    model_store: Path | None = None,
) -> dict[str, Any]:
    """Return safe local-provider diagnostics without credentials or model paths."""

    catalog_path = catalog_path or (
        Path(__file__).resolve().parents[1] / "multilingual" / "catalog.json"
    )
    model_store = model_store or workspace.resolve() / "translation-models"
    try:
        catalog = ModelCatalog.from_path(catalog_path)
        installed = ModelStore(model_store, catalog).installed_models()
        entries = len(catalog.entries)
        error = None
    except (OSError, TypeError, ValueError, KeyError) as exc:
        installed = ()
        entries = 0
        error = type(exc).__name__
    return {
        "lingua_available": find_spec("lingua") is not None,
        "ctranslate2_available": find_spec("ctranslate2") is not None,
        "sentencepiece_available": find_spec("sentencepiece") is not None,
        "catalog_entries": entries,
        "installed_models": [
            {
                "entry_id": item.entry.entry_id,
                "model_id": item.entry.model_id,
                "route": list(item.entry.route),
                "license": item.entry.license,
                "model_digest": item.model_digest,
            }
            for item in installed
        ],
        "error_type": error,
    }


def diagnostics(workspace: Path) -> dict[str, Any]:
    capabilities = default_capability_registry().definitions()
    return {
        "workspace": str(workspace.resolve()),
        "codex_available": shutil.which("codex") is not None,
        "codex_web_available": shutil.which("codex") is not None,
        "codex_web_authorized": os.environ.get("HIKARI_AUTHORIZE_CODEX_WEB") == "1",
        "firecrawl_credential_present": bool(os.environ.get("FIRECRAWL_API_KEY")),
        "firecrawl_authorized": os.environ.get("HIKARI_AUTHORIZE_FIRECRAWL") == "1",
        "implemented_capabilities": sum(
            item.status.value == "implemented" for item in capabilities
        ),
        "registered_capabilities": len(capabilities),
        "multilingual": multilingual_diagnostics(workspace),
    }


__all__ = [
    "diagnostics",
    "multilingual_diagnostics",
    "multilingual_observation",
    "observation_rows",
    "project_summary",
]

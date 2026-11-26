"""Pure workbench projections with no Streamlit dependencies."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from hikari.core.capability_registry import default_capability_registry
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
    }


__all__ = ["diagnostics", "observation_rows", "project_summary"]

"""Filesystem-safe helpers shared by workbench pages."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
from pathlib import Path
from typing import Any

from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.backends.mock import MockReasoningBackend
from hikari.demonstrations.ingestion import ingest_collection
from hikari.demonstrations.models import DatasetPartition, DemonstrationCollection
from hikari.initialization.models import ProjectInitializationRequest


PROJECT_ROOT = Path(__file__).resolve().parents[3]
_IDENTIFIER = re.compile(r"^[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*$")


def workbench_root() -> Path:
    configured = os.environ.get("HIKARI_WORKBENCH_ROOT")
    root = Path(configured).resolve() if configured else (PROJECT_ROOT / "runs" / "workbench").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def project_root(project_id: str) -> Path:
    if _IDENTIFIER.fullmatch(project_id) is None:
        raise ValueError(
            "project identifier must start with a letter and contain only lowercase "
            "letters, numbers, hyphens, or underscores"
        )
    root = workbench_root()
    path = (root / "projects" / project_id).resolve()
    if not path.is_relative_to(root):
        raise ValueError("project path escapes the workbench root")
    path.mkdir(parents=True, exist_ok=True)
    return path


def list_projects() -> tuple[str, ...]:
    root = workbench_root() / "projects"
    if not root.exists():
        return ()
    return tuple(sorted(item.name for item in root.iterdir() if item.is_dir()))


def save_demonstration_pair(
    project_id: str,
    *,
    input_content: bytes,
    output_content: bytes,
    supplementary_context: str = "",
) -> DemonstrationCollection:
    root = project_root(project_id)
    demonstrations = root / "demonstrations"
    existing = sorted(demonstrations.glob("example_*"))
    pair = demonstrations / f"example_{len(existing) + 1:03d}"
    pair.mkdir(parents=True, exist_ok=False)
    (pair / "input.json").write_bytes(input_content)
    (pair / "output.csv").write_bytes(output_content)
    if supplementary_context.strip():
        (demonstrations / "project_context.md").write_text(
            supplementary_context.strip() + "\n", encoding="utf-8"
        )
    return ingest_collection(
        demonstrations,
        root / "ingestion",
        project_id=project_id,
        partition=DatasetPartition.ADAPTATION,
    )


def ingest_project(project_id: str) -> DemonstrationCollection:
    root = project_root(project_id)
    return ingest_collection(
        root / "demonstrations",
        root / "ingestion",
        project_id=project_id,
        partition=DatasetPartition.ADAPTATION,
    )


def save_initialization_request(
    request: ProjectInitializationRequest,
    *,
    supporting_materials: tuple[tuple[str, bytes], ...] = (),
) -> Path:
    root = project_root(request.project_id)
    destination = root / "initialization-request.json"
    destination.write_text(
        json.dumps(request.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    if supporting_materials:
        material_root = root / "supporting-materials"
        material_root.mkdir(parents=True, exist_ok=True)
        for filename, content in supporting_materials:
            safe_name = Path(filename).name
            if safe_name in {"", ".", ".."}:
                raise ValueError("supporting material has no safe filename")
            (material_root / safe_name).write_bytes(content)
    return destination


def codex_backend(
    workspace: Path,
    *,
    authorized: bool,
    model: str | None = None,
    timeout_seconds: float = 180.0,
) -> CodexCliBackend:
    if not authorized:
        raise ValueError("external transfer must be explicitly authorized")
    executable = shutil.which("codex")
    if executable is None:
        raise ValueError("Codex CLI is not available")
    return CodexCliBackend(
        CodexCliConfig(
            executable=executable,
            scratch_root=workspace / "codex-scratch",
            timeout_seconds=timeout_seconds,
            external_transfer_authorized=True,
            model=model or None,
        )
    )


def offline_backend() -> MockReasoningBackend:
    return MockReasoningBackend({"observations": []})


def package_paths(project_id: str) -> tuple[Path, ...]:
    root = project_root(project_id)
    return tuple(
        sorted(
            (
                *root.glob("adaptation*/project-package.json"),
                *root.glob("initialization*/project-package.json"),
            )
        )
    )


def media_type(filename: str) -> str:
    return mimetypes.guess_type(filename)[0] or "text/plain"


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON root must be an object: {path.name}")
    return value


__all__ = [
    "PROJECT_ROOT",
    "codex_backend",
    "ingest_project",
    "list_projects",
    "media_type",
    "offline_backend",
    "package_paths",
    "project_root",
    "read_json",
    "save_demonstration_pair",
    "save_initialization_request",
    "workbench_root",
]

"""Restricted runtime workspace materialization for experimental inputs."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict


class IsolationViolation(PermissionError):
    pass


class AccessAuditEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    requested_path: str
    allowed: bool
    reason: str


class RestrictedRuntimeWorkspace:
    """Copies only authorized inputs and exposes path-checked runtime access."""

    def __init__(self, source_root: Path, runtime_root: Path) -> None:
        self.source_root = source_root.resolve(strict=True)
        self.runtime_root = runtime_root.resolve()
        self.runtime_root.mkdir(parents=True, exist_ok=True)
        self.access_audit: list[AccessAuditEntry] = []

    def materialize(self, runtime_view: dict[str, Any]) -> tuple[Path, ...]:
        materialized: list[Path] = []
        for item in runtime_view.get("items", []):
            reference = item.get("input_reference")
            if reference is None:
                continue
            source = self.source_root / str(reference)
            self._reject_links(source, boundary=self.source_root)
            resolved_source = source.resolve(strict=True)
            if not _is_within(resolved_source, self.source_root):
                raise IsolationViolation("input resolves outside authorized input root")
            destination = self.runtime_root / "inputs" / str(item["item_id"]) / source.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            if resolved_source.is_dir():
                self._reject_tree_links(resolved_source)
                shutil.copytree(resolved_source, destination)
            else:
                shutil.copy2(resolved_source, destination)
            materialized.append(destination)
        return tuple(materialized)

    def resolve(self, requested_path: str) -> Path:
        requested = Path(requested_path)
        candidate = requested if requested.is_absolute() else self.runtime_root / requested
        resolved = candidate.resolve()
        if not _is_within(resolved, self.runtime_root):
            self.access_audit.append(
                AccessAuditEntry(
                    requested_path=requested_path,
                    allowed=False,
                    reason="outside runtime workspace",
                )
            )
            raise IsolationViolation("path is outside runtime workspace")
        try:
            self._reject_links(candidate, boundary=self.runtime_root)
        except IsolationViolation as exc:
            self.access_audit.append(
                AccessAuditEntry(
                    requested_path=requested_path,
                    allowed=False,
                    reason=str(exc),
                )
            )
            raise
        self.access_audit.append(
            AccessAuditEntry(
                requested_path=requested_path,
                allowed=True,
                reason="within runtime workspace",
            )
        )
        return resolved

    @staticmethod
    def _reject_links(path: Path, *, boundary: Path) -> None:
        current = path
        while _is_within_lexical(current, boundary):
            if current.exists() and _is_link_or_reparse(current):
                raise IsolationViolation("link or reparse point is not an authorized input")
            if current == boundary:
                break
            current = current.parent

    @staticmethod
    def _reject_tree_links(root: Path) -> None:
        for path in root.rglob("*"):
            if _is_link_or_reparse(path):
                raise IsolationViolation("link or reparse point is not an authorized input")


def _is_link_or_reparse(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction and is_junction())


def _is_within(path: Path, boundary: Path) -> bool:
    try:
        path.relative_to(boundary)
        return True
    except ValueError:
        return False


def _is_within_lexical(path: Path, boundary: Path) -> bool:
    try:
        path.absolute().relative_to(boundary.absolute())
        return True
    except ValueError:
        return False


__all__ = [
    "AccessAuditEntry",
    "IsolationViolation",
    "RestrictedRuntimeWorkspace",
]

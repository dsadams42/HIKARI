"""Licensed, checksum-pinned local translation model catalog and store."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.multilingual.models import LanguageTag


class CatalogModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelCatalogEntry(CatalogModel):
    entry_id: str = Field(pattern=IDENTIFIER_PATTERN)
    provider: Literal["ctranslate2"]
    model_id: str = Field(min_length=1)
    upstream_revision: str = Field(min_length=1)
    source_language: LanguageTag
    target_language: LanguageTag
    license: str = Field(min_length=1)
    artifact_url: HttpUrl
    archive_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    model_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(gt=0)
    required_files: tuple[str, ...] = Field(min_length=1)
    source_tokenizer: str = Field(min_length=1)
    target_tokenizer: str = Field(min_length=1)
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_model_files(self) -> ModelCatalogEntry:
        required = set(self.required_files)
        for name in (*self.required_files, self.source_tokenizer, self.target_tokenizer):
            candidate = Path(name)
            if candidate.is_absolute() or ".." in candidate.parts or candidate.as_posix() in {"", "."}:
                raise ValueError("model file paths must be safe relative paths")
        if self.source_tokenizer not in required or self.target_tokenizer not in required:
            raise ValueError("tokenizer files must be declared in required_files")
        return self

    @property
    def route(self) -> tuple[str, str]:
        return (self.source_language, self.target_language)


class InstalledModel(CatalogModel):
    entry: ModelCatalogEntry
    path: Path
    model_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    installed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ModelCatalog:
    def __init__(self, entries: tuple[ModelCatalogEntry, ...]) -> None:
        identifiers = [item.entry_id for item in entries]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("model catalog entry identifiers must be unique")
        routes = [item.route for item in entries]
        if len(routes) != len(set(routes)):
            raise ValueError("model catalog routes must be unique")
        self.entries = entries
        self._by_id = {item.entry_id: item for item in entries}

    @classmethod
    def from_path(cls, path: Path) -> ModelCatalog:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or not isinstance(value.get("entries"), list):
            raise ValueError("model catalog must contain an entries array")
        return cls(tuple(ModelCatalogEntry.model_validate(item) for item in value["entries"]))

    def get(self, entry_id: str) -> ModelCatalogEntry:
        try:
            return self._by_id[entry_id]
        except KeyError as exc:
            raise KeyError(f"unknown model catalog entry: {entry_id}") from exc


def directory_digest(path: Path) -> str:
    digest = hashlib.sha256()
    for item in sorted(candidate for candidate in path.rglob("*") if candidate.is_file()):
        digest.update(item.relative_to(path).as_posix().encode("utf-8"))
        digest.update(item.read_bytes())
    return digest.hexdigest()


class ModelStore:
    def __init__(
        self,
        root: Path,
        catalog: ModelCatalog,
        *,
        downloader: Callable[[str, Path], object] | None = None,
    ) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.catalog = catalog
        self.downloader = downloader or self._download
        self._manifest_path = self.root / "installed.json"

    @staticmethod
    def _download(url: str, destination: Path) -> object:
        return urllib.request.urlretrieve(url, destination)

    def _validate_directory(self, entry: ModelCatalogEntry, path: Path) -> str:
        for name in entry.required_files:
            candidate = (path / name).resolve()
            if path.resolve() not in candidate.parents or not candidate.is_file():
                raise ValueError(f"required model file is missing: {name}")
        actual = directory_digest(path)
        if actual != entry.model_digest:
            raise ValueError(
                f"model digest mismatch for {entry.entry_id}: expected {entry.model_digest}, got {actual}"
            )
        return actual

    def register_local(self, entry_id: str, path: Path) -> InstalledModel:
        entry = self.catalog.get(entry_id)
        source = path.resolve(strict=True)
        temporary = Path(tempfile.mkdtemp(prefix=f"{entry_id}-", dir=self.root))
        staged = temporary / "model"
        try:
            shutil.copytree(source, staged)
            digest = self._validate_directory(entry, staged)
            destination = self.root / entry_id
            if destination.exists():
                existing = self.for_route(*entry.route)
                if existing is not None and existing.model_digest == digest:
                    return existing
                raise ValueError(f"model destination already exists: {entry_id}")
            os.replace(staged, destination)
            installed = InstalledModel(entry=entry, path=destination, model_digest=digest)
            self._record(installed)
            return installed
        finally:
            shutil.rmtree(temporary, ignore_errors=True)

    def install(self, entry_id: str, *, authorize_download: bool) -> InstalledModel:
        if not authorize_download:
            raise PermissionError("model download requires explicit authorization")
        entry = self.catalog.get(entry_id)
        temporary = Path(tempfile.mkdtemp(prefix=f"{entry_id}-", dir=self.root))
        archive = temporary / "model.zip"
        extracted = temporary / "model"
        try:
            self.downloader(str(entry.artifact_url), archive)
            actual_archive = hashlib.sha256(archive.read_bytes()).hexdigest()
            if actual_archive != entry.archive_sha256:
                raise ValueError("model archive digest mismatch")
            extracted.mkdir()
            with zipfile.ZipFile(archive) as handle:
                for member in handle.infolist():
                    target = (extracted / member.filename).resolve()
                    if extracted.resolve() not in target.parents:
                        raise ValueError("model archive path escapes the model directory")
                handle.extractall(extracted)
            digest = self._validate_directory(entry, extracted)
            destination = self.root / entry_id
            if destination.exists():
                raise ValueError(f"model destination already exists: {entry_id}")
            os.replace(extracted, destination)
            installed = InstalledModel(entry=entry, path=destination, model_digest=digest)
            self._record(installed)
            return installed
        finally:
            shutil.rmtree(temporary, ignore_errors=True)

    def _record(self, installed: InstalledModel) -> None:
        records = {item.entry.entry_id: item for item in self.installed_models()}
        records[installed.entry.entry_id] = installed
        temporary = self._manifest_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {"models": [item.model_dump(mode="json") for item in records.values()]},
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, self._manifest_path)

    def installed_models(self) -> tuple[InstalledModel, ...]:
        if not self._manifest_path.is_file():
            return ()
        value = json.loads(self._manifest_path.read_text(encoding="utf-8"))
        models = tuple(InstalledModel.model_validate(item) for item in value.get("models", []))
        validated: list[InstalledModel] = []
        for item in models:
            active_entry = self.catalog.get(item.entry.entry_id)
            if item.entry != active_entry:
                raise ValueError(
                    f"installed model metadata differs from active catalog: {item.entry.entry_id}"
                )
            expected_path = (self.root / active_entry.entry_id).resolve()
            actual_path = item.path.resolve()
            if actual_path != expected_path or not actual_path.is_dir():
                raise ValueError(f"installed model path is invalid: {active_entry.entry_id}")
            digest = self._validate_directory(active_entry, actual_path)
            if digest != item.model_digest:
                raise ValueError(f"installed model manifest digest mismatch: {active_entry.entry_id}")
            validated.append(item.model_copy(update={"path": actual_path}))
        return tuple(validated)

    def for_route(self, source_language: str, target_language: str) -> InstalledModel | None:
        return next(
            (
                item
                for item in self.installed_models()
                if item.entry.route == (source_language, target_language)
            ),
            None,
        )


__all__ = [
    "InstalledModel",
    "ModelCatalog",
    "ModelCatalogEntry",
    "ModelStore",
    "directory_digest",
]

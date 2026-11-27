"""Authorized, transactional installation of pinned M2M-100 models."""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from hikari.multilingual.catalog import InstalledModel, ModelCatalogEntry, ModelStore


class InstallModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class M2M100InstallPlan(InstallModel):
    entry_id: str
    model_id: str
    upstream_revision: str
    license: str
    download_bytes: int = Field(gt=0)
    temporary_bytes: int = Field(gt=0)
    final_bytes: int = Field(gt=0)
    already_installed: bool


SnapshotDownloader = Callable[[ModelCatalogEntry, Path], None]
ModelConverter = Callable[[Path, Path, ModelCatalogEntry], None]


class M2M100Installer:
    def __init__(
        self,
        store: ModelStore,
        entry_id: str,
        *,
        snapshot_downloader: SnapshotDownloader | None = None,
        converter: ModelConverter | None = None,
    ) -> None:
        self.store = store
        self.entry = store.catalog.get(entry_id)
        if self.entry.strategy != "transformers_m2m100":
            raise ValueError("M2M100Installer requires a transformers_m2m100 entry")
        self.snapshot_downloader = snapshot_downloader or self._download_snapshot
        self.converter = converter or self._convert

    def _installed(self) -> InstalledModel | None:
        return next(
            (
                model
                for model in self.store.installed_models()
                if model.entry.entry_id == self.entry.entry_id
            ),
            None,
        )

    def plan(self) -> M2M100InstallPlan:
        download = self.entry.size_bytes
        final = max(download // 2, 100_000_000)
        return M2M100InstallPlan(
            entry_id=self.entry.entry_id,
            model_id=self.entry.model_id,
            upstream_revision=self.entry.upstream_revision,
            license=self.entry.license,
            download_bytes=download,
            temporary_bytes=download * 2 + final,
            final_bytes=final,
            already_installed=self._installed() is not None,
        )

    def install(self, *, authorize_download: bool) -> InstalledModel:
        existing = self._installed()
        if existing is not None:
            return existing
        if not authorize_download:
            raise PermissionError("model download requires explicit authorization")

        temporary = Path(
            tempfile.mkdtemp(prefix="m2m100-install-", dir=self.store.root)
        )
        source = temporary / "snapshot"
        converted = temporary / "converted"
        try:
            self.snapshot_downloader(self.entry, source)
            self.converter(source, converted, self.entry)
            return self.store.register_local(self.entry.entry_id, converted)
        finally:
            shutil.rmtree(temporary, ignore_errors=True)

    @staticmethod
    def _download_snapshot(entry: ModelCatalogEntry, destination: Path) -> None:
        from huggingface_hub import snapshot_download

        snapshot_download(
            repo_id=entry.model_id,
            revision=entry.upstream_revision,
            local_dir=destination,
            allow_patterns=[
                "config.json",
                "generation_config.json",
                "pytorch_model.bin",
                "sentencepiece.bpe.model",
                "special_tokens_map.json",
                "tokenizer_config.json",
                "vocab.json",
            ],
        )

    @staticmethod
    def _convert(
        source: Path, destination: Path, entry: ModelCatalogEntry
    ) -> None:
        import ctranslate2

        copy_files = [
            name
            for name in entry.required_files
            if name not in {"model.bin", "config.json"}
        ]
        converter = ctranslate2.converters.TransformersConverter(
            str(source),
            copy_files=copy_files,
            trust_remote_code=False,
        )
        converter.convert(
            str(destination),
            quantization=entry.quantization or "int8",
            force=False,
        )


__all__ = ["M2M100InstallPlan", "M2M100Installer"]

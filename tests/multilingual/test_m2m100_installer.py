from __future__ import annotations

import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

from hikari.multilingual.catalog import ModelCatalog, ModelCatalogEntry, ModelStore
from hikari.multilingual.m2m100_installer import M2M100Installer


def _entry() -> ModelCatalogEntry:
    return ModelCatalogEntry(
        entry_id="m2m100-418m-int8",
        provider="ctranslate2",
        strategy="transformers_m2m100",
        model_id="facebook/m2m100_418M",
        upstream_revision="55c2e61bbf05dfb8d7abccdc3fae6fc8512fd636",
        supported_languages=("ar", "en", "es", "fr", "ru"),
        license="MIT",
        artifact_url="https://huggingface.co/facebook/m2m100_418M",
        model_digest=None,
        size_bytes=2_000_000_000,
        required_files=(
            "model.bin",
            "config.json",
            "tokenizer_config.json",
            "sentencepiece.bpe.model",
            "vocab.json",
        ),
        tokenizer_config="tokenizer_config.json",
        quantization="int8",
    )


def test_installer_requires_authorization_and_reports_resource_plan(tmp_path: Path) -> None:
    calls: list[str] = []
    store = ModelStore(tmp_path / "models", ModelCatalog((_entry(),)))
    installer = M2M100Installer(
        store,
        "m2m100-418m-int8",
        snapshot_downloader=lambda _entry, _path: calls.append("download"),
        converter=lambda _source, _output, _entry: calls.append("convert"),
    )

    plan = installer.plan()
    assert plan.download_bytes == 2_000_000_000
    assert plan.temporary_bytes >= plan.download_bytes * 2
    assert plan.final_bytes > 0
    assert plan.already_installed is False
    with pytest.raises(PermissionError, match="explicit authorization"):
        installer.install(authorize_download=False)
    assert calls == []


def test_snapshot_download_is_pinned_and_allowlisted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, object]] = []

    def snapshot_download(**kwargs: object) -> None:
        calls.append(kwargs)

    monkeypatch.setitem(
        sys.modules,
        "huggingface_hub",
        SimpleNamespace(snapshot_download=snapshot_download),
    )

    M2M100Installer._download_snapshot(_entry(), tmp_path / "snapshot")

    assert calls == [
        {
            "repo_id": "facebook/m2m100_418M",
            "revision": "55c2e61bbf05dfb8d7abccdc3fae6fc8512fd636",
            "local_dir": tmp_path / "snapshot",
            "allow_patterns": [
                "config.json",
                "generation_config.json",
                "pytorch_model.bin",
                "sentencepiece.bpe.model",
                "special_tokens_map.json",
                "tokenizer_config.json",
                "vocab.json",
            ],
        }
    ]


def test_installer_stages_converts_activates_and_reuses_valid_model(
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, Path]] = []
    store = ModelStore(tmp_path / "models", ModelCatalog((_entry(),)))

    def download(_entry: ModelCatalogEntry, destination: Path) -> None:
        calls.append(("download", destination))
        destination.mkdir(parents=True)
        (destination / "pytorch_model.bin").write_bytes(b"upstream")

    def convert(_source: Path, destination: Path, _entry: ModelCatalogEntry) -> None:
        calls.append(("convert", destination))
        destination.mkdir(parents=True)
        for name, value in {
            "model.bin": b"converted",
            "config.json": b"{}",
            "tokenizer_config.json": b"{}",
            "sentencepiece.bpe.model": b"spm",
            "vocab.json": b"{}",
        }.items():
            (destination / name).write_bytes(value)

    installer = M2M100Installer(
        store,
        "m2m100-418m-int8",
        snapshot_downloader=download,
        converter=convert,
    )
    installed = installer.install(authorize_download=True)

    assert installed.path == (tmp_path / "models" / "m2m100-418m-int8").resolve()
    assert len(installed.model_digest) == 64
    assert store.for_route("ru", "en") == installed
    assert [name for name, _ in calls] == ["download", "convert"]
    calls.clear()

    assert installer.install(authorize_download=False) == installed
    assert installer.plan().already_installed is True
    assert calls == []


def test_failed_conversion_never_activates_partial_model(tmp_path: Path) -> None:
    store = ModelStore(tmp_path / "models", ModelCatalog((_entry(),)))

    def fail(_source: Path, destination: Path, _entry: ModelCatalogEntry) -> None:
        destination.mkdir(parents=True)
        (destination / "model.bin").write_bytes(b"partial")
        raise RuntimeError("conversion failed")

    installer = M2M100Installer(
        store,
        "m2m100-418m-int8",
        snapshot_downloader=lambda _entry, path: path.mkdir(parents=True),
        converter=fail,
    )

    with pytest.raises(RuntimeError, match="conversion failed"):
        installer.install(authorize_download=True)
    assert store.installed_models() == ()
    assert not (tmp_path / "models" / "m2m100-418m-int8").exists()
    assert not tuple((tmp_path / "models").glob("m2m100-install-*"))

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from hikari.multilingual.catalog import ModelCatalog, ModelCatalogEntry, ModelStore


def _model_directory(path: Path) -> str:
    path.mkdir(parents=True)
    (path / "model.bin").write_bytes(b"model")
    (path / "config.json").write_text("{}", encoding="utf-8")
    (path / "source.spm").write_bytes(b"source-tokenizer")
    (path / "target.spm").write_bytes(b"target-tokenizer")
    digest = hashlib.sha256()
    for item in sorted(path.iterdir()):
        digest.update(item.name.encode())
        digest.update(item.read_bytes())
    return digest.hexdigest()


def _entry(model_digest: str, *, archive_sha256: str = "a" * 64) -> ModelCatalogEntry:
    return ModelCatalogEntry(
        entry_id="opus-es-en-ct2",
        provider="ctranslate2",
        model_id="Helsinki-NLP/opus-mt-es-en",
        upstream_revision="pinned-revision",
        source_language="es",
        target_language="en",
        license="CC-BY-4.0",
        artifact_url="https://models.example.test/opus-es-en.zip",
        archive_sha256=archive_sha256,
        model_digest=model_digest,
        size_bytes=100,
        required_files=("model.bin", "config.json", "source.spm", "target.spm"),
        source_tokenizer="source.spm",
        target_tokenizer="target.spm",
    )


def test_catalog_requires_license_revision_digest_and_language_route() -> None:
    with pytest.raises(ValidationError):
        ModelCatalogEntry.model_validate(
            {
                "entry_id": "bad",
                "provider": "ctranslate2",
                "model_id": "model",
                "source_language": "es",
                "target_language": "en",
            }
        )


def test_register_local_copies_and_verifies_immutable_model(tmp_path: Path) -> None:
    source = tmp_path / "source-model"
    model_digest = _model_directory(source)
    catalog = ModelCatalog((_entry(model_digest),))
    store = ModelStore(tmp_path / "store", catalog)

    installed = store.register_local("opus-es-en-ct2", source)

    assert installed.model_digest == model_digest
    assert installed.path.parent == (tmp_path / "store").resolve()
    assert store.for_route("es", "en") == installed


def test_register_local_rejects_wrong_digest_and_missing_files(tmp_path: Path) -> None:
    source = tmp_path / "source-model"
    _model_directory(source)
    store = ModelStore(tmp_path / "store", ModelCatalog((_entry("f" * 64),)))

    with pytest.raises(ValueError, match="digest"):
        store.register_local("opus-es-en-ct2", source)
    assert not any((tmp_path / "store").glob("opus-es-en-ct2*"))


def test_install_requires_authorization_and_rejects_corrupt_archive(tmp_path: Path) -> None:
    archive = tmp_path / "model.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("model.bin", b"model")
    archive_digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    entry = _entry("f" * 64, archive_sha256=archive_digest)
    store = ModelStore(
        tmp_path / "store",
        ModelCatalog((entry,)),
        downloader=lambda _url, destination: destination.write_bytes(archive.read_bytes()),
    )

    with pytest.raises(PermissionError):
        store.install(entry.entry_id, authorize_download=False)
    with pytest.raises(ValueError, match="required model file"):
        store.install(entry.entry_id, authorize_download=True)
    assert not list((tmp_path / "store").glob("*.tmp"))


def test_catalog_loads_packaged_shape(tmp_path: Path) -> None:
    source = tmp_path / "source-model"
    digest = _model_directory(source)
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps({"entries": [_entry(digest).model_dump(mode="json")]}))
    catalog = ModelCatalog.from_path(path)
    assert catalog.get("opus-es-en-ct2").route == ("es", "en")


def test_catalog_rejects_unsafe_or_undeclared_tokenizer_paths() -> None:
    data = _entry("a" * 64).model_dump(mode="json")
    data["source_tokenizer"] = "../source.spm"
    with pytest.raises(ValidationError, match="safe relative"):
        ModelCatalogEntry.model_validate(data)
    data = _entry("a" * 64).model_dump(mode="json")
    data["required_files"].remove("source.spm")
    with pytest.raises(ValidationError, match="required_files"):
        ModelCatalogEntry.model_validate(data)


def test_installed_model_is_revalidated_against_disk_and_active_catalog(tmp_path: Path) -> None:
    source = tmp_path / "source-model"
    digest = _model_directory(source)
    store = ModelStore(tmp_path / "store", ModelCatalog((_entry(digest),)))
    installed = store.register_local("opus-es-en-ct2", source)
    (installed.path / "model.bin").write_bytes(b"tampered")

    with pytest.raises(ValueError, match="digest mismatch"):
        store.installed_models()


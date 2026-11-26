from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from hikari.multilingual.catalog import InstalledModel, ModelCatalogEntry
from hikari.multilingual.ctranslate2_provider import CTranslate2TranslationProvider
from hikari.multilingual.models import TranslationRequest


@dataclass
class _Translation:
    hypotheses: list[list[str]]


class _Translator:
    def translate_batch(self, batch: list[list[str]]) -> list[_Translation]:
        assert batch == [["valor", "7"]]
        return [_Translation(hypotheses=[["reported", "value", "7"]])]


class _Tokenizer:
    def encode(self, text: str, *, out_type: type[str]) -> list[str]:
        assert out_type is str
        return text.split()

    def decode(self, tokens: list[str]) -> str:
        return " ".join(tokens)


def _installed(tmp_path: Path) -> InstalledModel:
    (tmp_path / "model.bin").write_bytes(b"model")
    (tmp_path / "source.spm").write_bytes(b"source")
    (tmp_path / "target.spm").write_bytes(b"target")
    entry = ModelCatalogEntry(
        entry_id="fixture-es-en",
        provider="ctranslate2",
        model_id="fixture/es-en",
        upstream_revision="revision-1",
        source_language="es",
        target_language="en",
        license="CC-BY-4.0",
        artifact_url="https://example.test/model.zip",
        archive_sha256="a" * 64,
        model_digest="b" * 64,
        size_bytes=1,
        required_files=("model.bin", "source.spm", "target.spm"),
        source_tokenizer="source.spm",
        target_tokenizer="target.spm",
    )
    return InstalledModel(entry=entry, path=tmp_path, model_digest="b" * 64)


def test_ctranslate2_provider_translates_with_explicit_model_metadata(tmp_path: Path) -> None:
    installed = _installed(tmp_path)
    provider = CTranslate2TranslationProvider(
        (installed,),
        translator_factory=lambda _path: _Translator(),
        tokenizer_factory=lambda _path: _Tokenizer(),
    )
    request = TranslationRequest(
        request_id="request-1",
        fragment_id="fragment-1",
        source_text="valor 7",
        source_language="es",
        target_language="en",
    )

    result = provider.translate(request)

    assert result.translated_text == "reported value 7"
    assert result.route == ("es", "en")
    assert result.model_id == installed.entry.model_id
    assert result.model_digest == installed.model_digest


def test_ctranslate2_provider_rejects_unsupported_route(tmp_path: Path) -> None:
    provider = CTranslate2TranslationProvider(
        (_installed(tmp_path),),
        translator_factory=lambda _path: _Translator(),
        tokenizer_factory=lambda _path: _Tokenizer(),
    )
    request = TranslationRequest(
        request_id="request-2",
        fragment_id="fragment-2",
        source_text="значение 7",
        source_language="ru",
        target_language="en",
    )
    assert not provider.supports("ru", "en")
    with pytest.raises(ValueError, match="unsupported translation route"):
        provider.translate(request)


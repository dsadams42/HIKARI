from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from hikari.multilingual.catalog import InstalledModel, ModelCatalogEntry
from hikari.multilingual.ctranslate2_provider import CTranslate2TranslationProvider
from hikari.multilingual.language_map import m2m100_language_code
from hikari.multilingual.models import TranslationRequest


@dataclass
class _Translation:
    hypotheses: list[list[str]]


class _Tokenizer:
    def __init__(self) -> None:
        self.src_lang = ""
        self.language_ids = {"en": 100, "fr": 101}

    def get_lang_id(self, language: str) -> int:
        return self.language_ids[language]

    def encode(self, text: str) -> list[int]:
        return list(range(len(text.split())))

    def convert_ids_to_tokens(self, ids: list[int]) -> list[str]:
        language_tokens = {100: "__en__", 101: "__fr__"}
        return [language_tokens.get(item, f"source-{item}") for item in ids]

    def convert_tokens_to_ids(self, tokens: list[str]) -> list[int]:
        return [int(token.removeprefix("translated-")) for token in tokens if token.startswith("translated-")]

    def decode(self, ids: list[int], *, skip_special_tokens: bool) -> str:
        assert skip_special_tokens is True
        return " ".join(f"translated-{item}" for item in ids)


class _Translator:
    def __init__(self) -> None:
        self.calls: list[tuple[list[list[str]], list[list[str]]]] = []

    def translate_batch(
        self,
        batch: list[list[str]],
        *,
        target_prefix: list[list[str]],
    ) -> list[_Translation]:
        self.calls.append((batch, target_prefix))
        return [
            _Translation(
                hypotheses=[
                    [target_prefix[0][0], *[token.replace("source", "translated") for token in batch[0]]]
                ]
            )
        ]


def _installed(tmp_path: Path) -> InstalledModel:
    for name, content in {
        "model.bin": b"model",
        "config.json": b"{}",
        "tokenizer_config.json": b"{}",
        "sentencepiece.bpe.model": b"spm",
        "vocab.json": b"{}",
    }.items():
        (tmp_path / name).write_bytes(content)
    entry = ModelCatalogEntry(
        entry_id="m2m100-fixture",
        provider="ctranslate2",
        strategy="transformers_m2m100",
        model_id="facebook/m2m100_418M",
        upstream_revision="55c2e61bbf05dfb8d7abccdc3fae6fc8512fd636",
        supported_languages=("ar", "en", "es", "fr", "ru"),
        license="MIT",
        artifact_url="https://huggingface.co/facebook/m2m100_418M",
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
    return InstalledModel(entry=entry, path=tmp_path, model_digest="c" * 64)


def _request(text: str, source: str = "ru", target: str = "en", limit: int = 100_000) -> TranslationRequest:
    return TranslationRequest(
        request_id="request-1",
        fragment_id="fragment-1",
        source_text=text,
        source_language=source,
        target_language=target,
        max_output_characters=limit,
    )


def test_language_mapping_is_explicit_and_never_approximates() -> None:
    assert m2m100_language_code("ru") == "ru"
    assert m2m100_language_code("zh") == "zh"
    with pytest.raises(ValueError, match="unsupported M2M-100 language tag"):
        m2m100_language_code("ru-RU")
    with pytest.raises(ValueError, match="unsupported M2M-100 language tag"):
        m2m100_language_code("zzz")


def test_default_runtime_uses_portable_cpu_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str]] = []

    def translator(path: str, *, device: str) -> object:
        calls.append((path, device))
        return object()

    monkeypatch.setitem(
        sys.modules,
        "ctranslate2",
        SimpleNamespace(Translator=translator),
    )

    CTranslate2TranslationProvider._default_translator(tmp_path)

    assert calls == [(str(tmp_path), "cpu")]


def test_many_to_many_provider_selects_languages_prefix_and_reuses_runtime(tmp_path: Path) -> None:
    tokenizer = _Tokenizer()
    translator = _Translator()
    factory_calls: list[str] = []
    provider = CTranslate2TranslationProvider(
        (_installed(tmp_path),),
        translator_factory=lambda _path: factory_calls.append("translator") or translator,
        m2m_tokenizer_factory=lambda _path: factory_calls.append("tokenizer") or tokenizer,
    )

    first = provider.translate(_request("значение семь"))
    second = provider.translate(_request("valor siete", source="es", target="fr"))

    assert first.translated_text == "translated-0 translated-1"
    assert first.route == ("ru", "en")
    assert first.metadata["strategy"] == "transformers_m2m100"
    assert second.route == ("es", "fr")
    assert factory_calls == ["translator", "tokenizer"]
    assert translator.calls[0][1] == [["__en__"]]
    assert translator.calls[1][1] == [["__fr__"]]
    assert tokenizer.src_lang == "es"


def test_many_to_many_provider_segments_and_reassembles_in_order(tmp_path: Path) -> None:
    translator = _Translator()
    provider = CTranslate2TranslationProvider(
        (_installed(tmp_path),),
        translator_factory=lambda _path: translator,
        m2m_tokenizer_factory=lambda _path: _Tokenizer(),
        max_segment_characters=12,
    )

    result = provider.translate(_request("one two three four five six"))

    assert len(translator.calls) == 3
    assert result.translated_text == "translated-0 translated-1\ntranslated-0 translated-1\ntranslated-0 translated-1"
    assert result.metadata["segment_count"] == 3


def test_many_to_many_provider_abstains_from_same_or_unmapped_languages(tmp_path: Path) -> None:
    provider = CTranslate2TranslationProvider(
        (_installed(tmp_path),),
        translator_factory=lambda _path: _Translator(),
        m2m_tokenizer_factory=lambda _path: _Tokenizer(),
    )

    assert provider.supports("ru", "en")
    assert not provider.supports("ru", "ru")
    assert not provider.supports("ru-RU", "en")
    with pytest.raises(ValueError, match="unsupported translation route"):
        provider.translate(_request("текст", source="ru-RU"))


def test_many_to_many_provider_rejects_empty_and_oversize_output(tmp_path: Path) -> None:
    class EmptyTranslator(_Translator):
        def translate_batch(self, *args: object, **kwargs: object) -> list[_Translation]:
            return [_Translation(hypotheses=[[]])]

    empty = CTranslate2TranslationProvider(
        (_installed(tmp_path),),
        translator_factory=lambda _path: EmptyTranslator(),
        m2m_tokenizer_factory=lambda _path: _Tokenizer(),
    )
    with pytest.raises(ValueError, match="empty translation"):
        empty.translate(_request("один два"))

    provider = CTranslate2TranslationProvider(
        (_installed(tmp_path),),
        translator_factory=lambda _path: _Translator(),
        m2m_tokenizer_factory=lambda _path: _Tokenizer(),
    )
    with pytest.raises(ValueError, match="configured output limit"):
        provider.translate(_request("один два", limit=5))

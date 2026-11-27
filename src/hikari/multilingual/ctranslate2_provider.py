"""CTranslate2 translation provider using explicitly installed model routes."""

from __future__ import annotations

import time
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from typing import Any

from hikari.multilingual.catalog import InstalledModel
from hikari.multilingual.language_map import m2m100_language_code
from hikari.multilingual.models import TranslationRequest, TranslationResult


class CTranslate2TranslationProvider:
    provider_id = "ctranslate2"

    def __init__(
        self,
        models: tuple[InstalledModel, ...],
        *,
        translator_factory: Callable[[Path], Any] | None = None,
        tokenizer_factory: Callable[[Path], Any] | None = None,
        m2m_tokenizer_factory: Callable[[Path], Any] | None = None,
        max_segment_characters: int = 1_000,
    ) -> None:
        if max_segment_characters < 1:
            raise ValueError("max_segment_characters must be positive")
        routes = [route for item in models for route in item.entry.routes()]
        if len(routes) != len(set(routes)):
            raise ValueError("installed translation model routes must be unique")
        self.models = models
        self._translator_factory = translator_factory or self._default_translator
        self._tokenizer_factory = tokenizer_factory or self._default_tokenizer
        self._m2m_tokenizer_factory = (
            m2m_tokenizer_factory or self._default_m2m_tokenizer
        )
        self._max_segment_characters = max_segment_characters
        self._loaded: dict[str, tuple[Any, ...]] = {}

    @staticmethod
    def _default_translator(path: Path) -> Any:
        import ctranslate2

        return ctranslate2.Translator(str(path), device="auto")

    @staticmethod
    def _default_tokenizer(path: Path) -> Any:
        import sentencepiece

        return sentencepiece.SentencePieceProcessor(model_file=str(path))

    @staticmethod
    def _default_m2m_tokenizer(path: Path) -> Any:
        from transformers import M2M100Tokenizer

        return M2M100Tokenizer.from_pretrained(str(path), local_files_only=True)

    def _model_for_route(
        self, source_language: str, target_language: str
    ) -> InstalledModel | None:
        if source_language == target_language:
            return None
        for model in self.models:
            if not model.entry.supports_route(source_language, target_language):
                continue
            if model.entry.strategy == "transformers_m2m100":
                try:
                    m2m100_language_code(source_language)
                    m2m100_language_code(target_language)
                except ValueError:
                    continue
            return model
        return None

    def supports(self, source_language: str, target_language: str) -> bool:
        return self._model_for_route(source_language, target_language) is not None

    def _runtime(self, model: InstalledModel) -> tuple[Any, ...]:
        cached = self._loaded.get(model.model_digest)
        if cached is not None:
            return cached
        entry = model.entry
        root = model.path.resolve(strict=True)
        if entry.strategy == "transformers_m2m100":
            cached = (
                self._translator_factory(root),
                self._m2m_tokenizer_factory(root),
            )
        else:
            assert entry.source_tokenizer is not None
            assert entry.target_tokenizer is not None
            source_tokenizer = (root / entry.source_tokenizer).resolve(strict=True)
            target_tokenizer = (root / entry.target_tokenizer).resolve(strict=True)
            if root not in source_tokenizer.parents or root not in target_tokenizer.parents:
                raise ValueError("tokenizer path escapes the installed model directory")
            cached = (
                self._translator_factory(root),
                self._tokenizer_factory(source_tokenizer),
                self._tokenizer_factory(target_tokenizer),
            )
        self._loaded[model.model_digest] = cached
        return cached

    def _segments(self, text: str) -> tuple[str, ...]:
        segments: list[str] = []
        current = ""
        for word in text.split():
            if len(word) > self._max_segment_characters:
                if current:
                    segments.append(current)
                    current = ""
                segments.extend(
                    word[index : index + self._max_segment_characters]
                    for index in range(0, len(word), self._max_segment_characters)
                )
                continue
            candidate = word if not current else f"{current} {word}"
            if len(candidate) <= self._max_segment_characters:
                current = candidate
            else:
                segments.append(current)
                current = word
        if current:
            segments.append(current)
        return tuple(segments)

    @staticmethod
    def _translate_pair(runtime: tuple[Any, ...], text: str) -> str:
        translator, source_tokenizer, target_tokenizer = runtime
        source_tokens = source_tokenizer.encode(text, out_type=str)
        batches = translator.translate_batch([source_tokens])
        if not batches or not batches[0].hypotheses:
            raise ValueError("CTranslate2 returned no translation hypothesis")
        return target_tokenizer.decode(batches[0].hypotheses[0]).strip()

    @staticmethod
    def _translate_m2m(
        runtime: tuple[Any, ...],
        text: str,
        source_language: str,
        target_language: str,
    ) -> str:
        translator, tokenizer = runtime
        source_code = m2m100_language_code(source_language)
        target_code = m2m100_language_code(target_language)
        tokenizer.src_lang = source_code
        source_ids = tokenizer.encode(text)
        source_tokens = tokenizer.convert_ids_to_tokens(source_ids)
        target_id = tokenizer.get_lang_id(target_code)
        target_token = tokenizer.convert_ids_to_tokens([target_id])[0]
        batches = translator.translate_batch(
            [source_tokens], target_prefix=[[target_token]]
        )
        if not batches or not batches[0].hypotheses:
            raise ValueError("CTranslate2 returned no translation hypothesis")
        hypothesis = list(batches[0].hypotheses[0])
        if hypothesis and hypothesis[0] == target_token:
            hypothesis = hypothesis[1:]
        translated_ids = tokenizer.convert_tokens_to_ids(hypothesis)
        return tokenizer.decode(translated_ids, skip_special_tokens=True).strip()

    def translate(self, request: TranslationRequest) -> TranslationResult:
        route = (request.source_language, request.target_language)
        model = self._model_for_route(*route)
        if model is None:
            raise ValueError(f"unsupported translation route: {route}")
        started = time.perf_counter()
        runtime = self._runtime(model)
        segments = self._segments(request.source_text)
        if model.entry.strategy == "transformers_m2m100":
            translated_segments = tuple(
                self._translate_m2m(runtime, segment, *route) for segment in segments
            )
        else:
            translated_segments = tuple(
                self._translate_pair(runtime, segment) for segment in segments
            )
        translated = "\n".join(translated_segments).strip()
        if not translated:
            raise ValueError("CTranslate2 returned an empty translation")
        if len(translated) > request.max_output_characters:
            raise ValueError("translation exceeds configured output limit")
        return TranslationResult(
            translated_text=translated,
            provider_id=self.provider_id,
            provider_version=version("ctranslate2"),
            model_id=model.entry.model_id,
            model_digest=model.model_digest,
            route=route,
            runtime_ms=(time.perf_counter() - started) * 1000,
            metadata={
                "catalog_entry_id": model.entry.entry_id,
                "upstream_revision": model.entry.upstream_revision,
                "license": model.entry.license,
                "strategy": model.entry.strategy,
                "segment_count": len(segments),
            },
        )


__all__ = ["CTranslate2TranslationProvider"]

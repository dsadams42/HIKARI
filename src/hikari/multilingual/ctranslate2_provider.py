"""CTranslate2 translation provider using explicitly installed model routes."""

from __future__ import annotations

import time
from importlib.metadata import version
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hikari.multilingual.catalog import InstalledModel
from hikari.multilingual.models import TranslationRequest, TranslationResult


class CTranslate2TranslationProvider:
    provider_id = "ctranslate2"

    def __init__(
        self,
        models: tuple[InstalledModel, ...],
        *,
        translator_factory: Callable[[Path], Any] | None = None,
        tokenizer_factory: Callable[[Path], Any] | None = None,
    ) -> None:
        self.models = {item.entry.route: item for item in models}
        if len(self.models) != len(models):
            raise ValueError("installed translation model routes must be unique")
        self._translator_factory = translator_factory or self._default_translator
        self._tokenizer_factory = tokenizer_factory or self._default_tokenizer
        self._loaded: dict[str, tuple[Any, Any, Any]] = {}

    @staticmethod
    def _default_translator(path: Path) -> Any:
        import ctranslate2

        return ctranslate2.Translator(str(path), device="auto")

    @staticmethod
    def _default_tokenizer(path: Path) -> Any:
        import sentencepiece

        return sentencepiece.SentencePieceProcessor(model_file=str(path))

    def supports(self, source_language: str, target_language: str) -> bool:
        return (source_language, target_language) in self.models

    def _runtime(self, model: InstalledModel) -> tuple[Any, Any, Any]:
        cached = self._loaded.get(model.model_digest)
        if cached is None:
            entry = model.entry
            assert entry.source_tokenizer is not None
            assert entry.target_tokenizer is not None
            root = model.path.resolve(strict=True)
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

    def translate(self, request: TranslationRequest) -> TranslationResult:
        route = (request.source_language, request.target_language)
        model = self.models.get(route)
        if model is None:
            raise ValueError(f"unsupported translation route: {route}")
        translator, source_tokenizer, target_tokenizer = self._runtime(model)
        started = time.perf_counter()
        source_tokens = source_tokenizer.encode(request.source_text, out_type=str)
        batches = translator.translate_batch([source_tokens])
        if not batches or not batches[0].hypotheses:
            raise ValueError("CTranslate2 returned no translation hypothesis")
        translated = target_tokenizer.decode(batches[0].hypotheses[0]).strip()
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
            },
        )


__all__ = ["CTranslate2TranslationProvider"]

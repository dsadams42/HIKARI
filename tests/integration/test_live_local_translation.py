from __future__ import annotations

import os
from pathlib import Path

import pytest

from hikari.multilingual.catalog import ModelCatalog, ModelStore
from hikari.multilingual.ctranslate2_provider import CTranslate2TranslationProvider
from hikari.multilingual.models import TranslationRequest
from hikari.multilingual.preservation import validate_preservation


pytestmark = pytest.mark.skipif(
    os.getenv("HIKARI_RUN_LOCAL_TRANSLATION") != "1",
    reason="real local translation models are opt-in",
)


@pytest.fixture(scope="module")
def provider() -> tuple[CTranslate2TranslationProvider, str]:
    root = Path(os.environ["HIKARI_MODEL_STORE"])
    catalog = ModelCatalog.from_path(Path(os.environ["HIKARI_MODEL_CATALOG"]))
    installed = ModelStore(root, catalog).installed_models()
    assert len(installed) == 1
    return CTranslate2TranslationProvider(installed), installed[0].model_digest


@pytest.mark.parametrize(
    ("source_language", "target_language", "source_text"),
    [
        ("es", "en", "La estación S-17 registró 12 mg/L el 2026-11-26."),
        ("ru", "en", "Станция S-17 зарегистрировала 12 mg/L 2026-11-26."),
        ("ar", "en", "سجلت المحطة S-17 قيمة 12 mg/L بتاريخ 2026-11-26."),
        ("en", "fr", "Station S-17 recorded 12 mg/L on 2026-11-26."),
    ],
)
def test_pinned_general_model_translates_and_preserves_scientific_tokens(
    provider: tuple[CTranslate2TranslationProvider, str],
    source_language: str,
    target_language: str,
    source_text: str,
) -> None:
    runtime, installed_digest = provider
    result = runtime.translate(
        TranslationRequest(
            request_id=f"live-{source_language}-{target_language}",
            fragment_id=f"live-fragment-{source_language}",
            source_text=source_text,
            source_language=source_language,
            target_language=target_language,
        )
    )

    assert result.translated_text.strip()
    assert result.route == (source_language, target_language)
    assert result.model_id == "facebook/m2m100_418M"
    assert len(result.model_digest) == 64
    assert result.model_digest == installed_digest
    assert result.metadata["upstream_revision"] == (
        "55c2e61bbf05dfb8d7abccdc3fae6fc8512fd636"
    )
    checks = validate_preservation(
        source_text,
        result.translated_text,
        protected_terms=("S-17",),
    )
    assert checks
    assert all(check.passed for check in checks), (
        source_text,
        result.translated_text,
        checks,
    )

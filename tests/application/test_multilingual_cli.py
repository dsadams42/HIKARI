from __future__ import annotations

import json
from pathlib import Path

from hikari.cli import main
from hikari.multilingual.catalog import directory_digest
from hikari.multilingual.testing import FakeTranslationProvider


def _catalog(tmp_path: Path) -> tuple[Path, Path]:
    model = tmp_path / "approved-model"
    model.mkdir()
    (model / "model.bin").write_bytes(b"model")
    (model / "source.model").write_bytes(b"source")
    (model / "target.model").write_bytes(b"target")
    catalog = tmp_path / "catalog.json"
    catalog.write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "entry_id": "fixture-es-en",
                        "provider": "ctranslate2",
                        "model_id": "fixture/es-en",
                        "upstream_revision": "fixture-revision",
                        "source_language": "es",
                        "target_language": "en",
                        "license": "CC-BY-4.0",
                        "artifact_url": "https://example.test/es-en.zip",
                        "archive_sha256": "a" * 64,
                        "model_digest": directory_digest(model),
                        "size_bytes": 15,
                        "required_files": [
                            "model.bin",
                            "source.model",
                            "target.model",
                        ],
                        "source_tokenizer": "source.model",
                        "target_tokenizer": "target.model",
                        "limitations": ["Synthetic CLI fixture."],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return catalog, model


def test_cli_registers_and_lists_checksum_pinned_models(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    catalog, model = _catalog(tmp_path)
    workspace = tmp_path / "workspace"

    assert main(
        [
            "models",
            "register",
            "--workspace",
            str(workspace),
            "--catalog",
            str(catalog),
            "--entry-id",
            "fixture-es-en",
            "--path",
            str(model),
        ]
    ) == 0
    registered = json.loads(capsys.readouterr().out)
    assert registered["entry_id"] == "fixture-es-en"
    assert registered["license"] == "CC-BY-4.0"
    assert registered["model_digest"] == directory_digest(model)

    assert main(
        [
            "models",
            "list",
            "--workspace",
            str(workspace),
            "--catalog",
            str(catalog),
        ]
    ) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["models"][0]["installed"] is True
    assert listed["models"][0]["route"] == ["es", "en"]
    assert listed["models"][0]["license"] == "CC-BY-4.0"


def test_cli_model_install_requires_explicit_download_authorization(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    catalog, _ = _catalog(tmp_path)
    exit_code = main(
        [
            "models",
            "install",
            "--workspace",
            str(tmp_path / "workspace"),
            "--catalog",
            str(catalog),
            "--entry-id",
            "fixture-es-en",
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "explicit authorization" in captured.err
    assert "https://" not in captured.err


def test_translate_test_is_non_scientific_and_writes_no_workspace_database(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    workspace = tmp_path / "workspace"
    provider = FakeTranslationProvider({("es", "en"): "Value 12 mg/L."})

    assert main(
        [
            "translate-test",
            "--workspace",
            str(workspace),
            "--source-language",
            "es",
            "--target-language",
            "en",
            "--text",
            "Valor 12 mg/L.",
        ],
        translation_provider=provider,
    ) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["non_scientific_diagnostic"] is True
    assert payload["translated_text"] == "Value 12 mg/L."
    assert payload["provider"] == "fake-translator"
    assert not (workspace / "hikari.sqlite3").exists()
    assert provider.calls[0].metadata["diagnostic_only"] is True

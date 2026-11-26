from __future__ import annotations

import json
import subprocess
from pathlib import Path

from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.models import AcquisitionBudget, SearchRequest


def test_codex_web_builds_bounded_search_command_and_parses_metadata(
    tmp_path: Path,
) -> None:
    observed: dict[str, object] = {}

    def runner(
        args: list[str], input_text: str, timeout_seconds: float
    ) -> subprocess.CompletedProcess[str]:
        observed.update(args=args, prompt=input_text, timeout=timeout_seconds)
        schema_path = Path(args[args.index("--output-schema") + 1])
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        observed["schema"] = schema
        output_path = Path(args[args.index("--output-last-message") + 1])
        output_path.write_text(
            json.dumps(
                {
                    "candidates": [
                        {
                            "uri": "https://www.usgs.gov/programs/national-geospatial-program/national-map",
                            "title": "The National Map",
                            "snippet": "USGS provides public geospatial datasets.",
                            "source_category": "government scientific data",
                            "citation_text": "USGS describes The National Map.",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        events = (
            {"type": "thread.started", "thread_id": "thread-search"},
            {
                "type": "item.completed",
                "item": {
                    "type": "web_search",
                    "query": "site:usgs.gov public geospatial dataset",
                },
            },
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 20, "output_tokens": 12},
            },
        )
        return subprocess.CompletedProcess(
            args,
            0,
            "\n".join(json.dumps(item) for item in events),
            "provider diagnostic without secrets",
        )

    provider = CodexWebSearchProvider(
        CodexWebConfig(
            executable="codex",
            scratch_root=tmp_path / "scratch",
            timeout_seconds=60,
            external_transfer_authorized=True,
            backend_version="codex-cli-test",
            allowed_domains=("usgs.gov",),
        ),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=1, max_results=2, max_bytes=10_000),
        runner=runner,
    )

    response = provider.search(
        SearchRequest(
            request_id="codex-search-001",
            query="site:usgs.gov public geospatial dataset",
            limit=2,
        )
    )

    args = observed["args"]
    assert isinstance(args, list)
    assert args[:3] == ["codex", "--search", "exec"]
    assert ["--sandbox", "read-only"] == args[
        args.index("--sandbox") : args.index("--sandbox") + 2
    ]
    assert "--ephemeral" in args
    assert "shell_tool" in args and "browser_use" in args
    assert observed["schema"]["additionalProperties"] is False  # type: ignore[index]
    assert response.provider == "codex-web"
    assert response.candidates[0].uri.startswith("https://www.usgs.gov/")
    event = provider.cache.events()[0]
    assert event.provider_metadata["usage"]["input_tokens"] == 20
    assert event.provider_metadata["web_search_events"][0]["query"].startswith(
        "site:usgs.gov"
    )
    assert event.provider_metadata["stderr"]["content_redacted"] is True
    assert "provider diagnostic" not in event.model_dump_json()

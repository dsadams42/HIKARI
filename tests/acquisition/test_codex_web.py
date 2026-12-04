from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from hikari.acquisition.base import (
    AcquisitionBudgetExceeded,
    AcquisitionDenied,
    AcquisitionProviderError,
)
from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.models import (
    AcquisitionBudget,
    RetrievalRequest,
    SearchRequest,
)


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
            allowed_domains=("usgs.gov", "nist.gov"),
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
            publisher_domains=("usgs.gov",),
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
    assert "code_mode" in args
    assert "code_mode_host" not in args
    assert observed["schema"]["additionalProperties"] is False  # type: ignore[index]
    assert response.provider == "codex-web"
    assert response.candidates[0].uri.startswith("https://www.usgs.gov/")
    assert '"allowed_domains": ["usgs.gov"]' in observed["prompt"]
    assert '"nist.gov"' not in observed["prompt"]
    event = provider.cache.events()[0]
    assert event.request_parameters["publisher_domains"] == ["usgs.gov"]
    assert event.provider_metadata["usage"]["input_tokens"] == 20
    assert event.provider_metadata["web_search_events"][0]["query"].startswith(
        "site:usgs.gov"
    )
    assert event.provider_metadata["event_type_counts"] == {
        "item.completed": 1,
        "thread.started": 1,
        "turn.completed": 1,
    }
    assert event.provider_metadata["item_type_counts"] == {"web_search": 1}
    assert event.provider_metadata["stderr"]["content_redacted"] is True
    assert "provider diagnostic" not in event.model_dump_json()


def test_codex_web_can_return_cited_local_terms_in_the_seed_search(tmp_path):
    uri = "https://sports.example/report"
    title = "Zuschauerzahl im Stadion"
    observed = []

    def runner(args, input_text, timeout_seconds):
        observed.append(json.loads(input_text))
        output_path = Path(args[args.index("--output-last-message") + 1])
        output_path.write_text(json.dumps({
            "candidates": [{
                "uri": uri, "title": title, "snippet": "", "source_category": "official",
                "citation_text": title,
            }],
            "terminology_suggestions": [{
                "term": "Zuschauerzahl", "language": "de", "role": "target_measurement",
                "replaces": "attendance", "source_uri": uri, "excerpt": title,
            }],
        }), encoding="utf-8")
        return subprocess.CompletedProcess(
            args, 0, '{"type":"item.completed","item":{"type":"web_search"}}\n{"type":"turn.completed"}', "",
        )

    provider = CodexWebSearchProvider(
        CodexWebConfig(external_transfer_authorized=True, allowed_domains=("sports.example",)),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=1, max_results=3, max_bytes=1000), runner=runner,
    )

    response = provider.search(SearchRequest(
        request_id="local-vocabulary", query="stadium attendance Germany", terminology_seeds=("attendance",),
    ))

    assert observed[0]["terminology_seeds"] == ["attendance"]
    assert response.terminology_suggestions[0].source_uri == uri
    assert provider.cache.events()[0].request_parameters["terminology_seeds"] == ["attendance"]
    assert provider.budget.requests == 1


def test_codex_web_denies_unauthorized_and_sensitive_search_without_invocation(
    tmp_path: Path,
) -> None:
    invoked = False

    def runner(*args):  # type: ignore[no-untyped-def]
        nonlocal invoked
        invoked = True
        raise AssertionError("runner must not be called")

    denied = CodexWebSearchProvider(
        CodexWebConfig(external_transfer_authorized=False),
        cache_root=tmp_path / "denied",
        budget=AcquisitionBudget(max_requests=1, max_results=1, max_bytes=1000),
        runner=runner,
    )
    with pytest.raises(AcquisitionDenied, match="not authorized"):
        denied.search(SearchRequest(request_id="denied", query="public science"))

    authorized = CodexWebSearchProvider(
        CodexWebConfig(external_transfer_authorized=True),
        cache_root=tmp_path / "sensitive",
        budget=AcquisitionBudget(max_requests=1, max_results=1, max_bytes=1000),
        runner=runner,
    )
    with pytest.raises(AcquisitionDenied, match="sensitive"):
        authorized.search(
            SearchRequest(
                request_id="sensitive",
                query="api_key=do-not-transfer scientific report",
            )
        )
    assert invoked is False


def test_codex_web_search_cache_avoids_second_process_and_still_enforces_budget(
    tmp_path: Path,
) -> None:
    calls = 0

    def runner(
        args: list[str], input_text: str, timeout_seconds: float
    ) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        calls += 1
        output_path = Path(args[args.index("--output-last-message") + 1])
        output_path.write_text(
            json.dumps(
                {
                    "candidates": [
                        {
                            "uri": "https://www.usgs.gov/data/public-dataset",
                            "title": "Public dataset",
                            "snippet": "Public scientific data.",
                            "source_category": "government",
                            "citation_text": "USGS dataset documentation.",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(
            args,
            0,
            json.dumps({"type": "turn.completed", "usage": {}}),
            "",
        )

    provider = CodexWebSearchProvider(
        CodexWebConfig(external_transfer_authorized=True),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=2, max_results=2, max_bytes=1000),
        runner=runner,
    )
    request = SearchRequest(request_id="cached", query="public USGS dataset", limit=1)

    first = provider.search(request)
    second = provider.search(request)

    assert first == second
    assert calls == 1
    assert provider.cache.events()[1].cache_hit is True
    with pytest.raises(AcquisitionBudgetExceeded):
        provider.search(request)


def test_codex_web_retrieval_is_provisional_cached_and_budgeted(tmp_path: Path) -> None:
    calls = 0

    def runner(
        args: list[str], input_text: str, timeout_seconds: float
    ) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        calls += 1
        output_path = Path(args[args.index("--output-last-message") + 1])
        output_path.write_text(
            json.dumps(
                {
                    "uri": "https://www.usgs.gov/data/public-dataset",
                    "title": "Public dataset",
                    "content": "USGS documents a public geospatial dataset.",
                    "media_type": "text/markdown",
                    "completeness": "Model-mediated excerpt; page bytes were not preserved.",
                    "citations": [
                        {
                            "uri": "https://www.usgs.gov/data/public-dataset",
                            "title": "Public dataset",
                            "excerpt": "public geospatial dataset",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(
            args,
            0,
            json.dumps({"type": "turn.completed", "usage": {"output_tokens": 20}}),
            "",
        )

    provider = CodexWebSearchProvider(
        CodexWebConfig(
            external_transfer_authorized=True,
            allowed_domains=("usgs.gov",),
        ),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=2, max_results=1, max_bytes=1000),
        runner=runner,
    )
    request = RetrievalRequest(
        request_id="retrieve-codex",
        uri="https://www.usgs.gov/data/public-dataset",
    )

    first = provider.retrieve(request)
    second = provider.retrieve(request)

    assert first == second
    assert first.content.startswith(b"USGS documents")
    assert first.provider == "codex-web"
    assert first.provider_metadata["snapshot_fidelity"] == "model_mediated_provisional"
    assert first.provider_metadata["human_review_required"] is True
    assert calls == 1
    assert provider.cache.events()[1].cache_hit is True
    with pytest.raises(AcquisitionBudgetExceeded):
        provider.retrieve(request)


def test_codex_web_rejects_private_or_out_of_scope_results(tmp_path: Path) -> None:
    def runner(
        args: list[str], input_text: str, timeout_seconds: float
    ) -> subprocess.CompletedProcess[str]:
        output_path = Path(args[args.index("--output-last-message") + 1])
        output_path.write_text(
            json.dumps(
                {
                    "candidates": [
                        {
                            "uri": "http://127.0.0.1/private",
                            "title": "Private",
                            "snippet": "Private resource.",
                            "source_category": "unknown",
                            "citation_text": "private",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(
            args, 0, json.dumps({"type": "turn.completed", "usage": {}}), ""
        )

    provider = CodexWebSearchProvider(
        CodexWebConfig(
            external_transfer_authorized=True,
            allowed_domains=("usgs.gov",),
        ),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=2, max_results=2, max_bytes=1000),
        runner=runner,
    )
    with pytest.raises(AcquisitionDenied, match="public HTTP"):
        provider.search(SearchRequest(request_id="unsafe", query="public dataset"))
    with pytest.raises(AcquisitionDenied, match="public HTTP"):
        provider.retrieve(
            RetrievalRequest(request_id="unsafe-retrieve", uri="http://127.0.0.1/private")
        )


@pytest.mark.parametrize("returncode", [1, 2])
def test_codex_web_maps_process_failure_without_raw_stderr(
    tmp_path: Path, returncode: int
) -> None:
    provider = CodexWebSearchProvider(
        CodexWebConfig(external_transfer_authorized=True),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=1, max_results=1, max_bytes=1000),
        runner=lambda args, prompt, timeout: subprocess.CompletedProcess(
            args, returncode, "", "AUTH_TOKEN=secret-value"
        ),
    )
    with pytest.raises(AcquisitionProviderError, match="exited") as failure:
        provider.search(SearchRequest(request_id="failed", query="public science"))
    assert "secret-value" not in str(failure.value)


def test_codex_web_redacts_runtime_error_details_but_retains_code(tmp_path: Path) -> None:
    def runner(
        args: list[str], input_text: str, timeout_seconds: float
    ) -> subprocess.CompletedProcess[str]:
        output_path = Path(args[args.index("--output-last-message") + 1])
        output_path.write_text('{"candidates":[]}', encoding="utf-8")
        events = (
            {
                "type": "item.completed",
                "item": {
                    "type": "error",
                    "code": "web_search_unavailable",
                    "message": "provider diagnostic secret-value",
                },
            },
            {"type": "turn.completed", "usage": {}},
        )
        return subprocess.CompletedProcess(
            args, 0, "\n".join(json.dumps(item) for item in events), ""
        )

    provider = CodexWebSearchProvider(
        CodexWebConfig(external_transfer_authorized=True),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=1, max_results=1, max_bytes=1000),
        runner=runner,
    )
    with pytest.raises(AcquisitionProviderError, match="runtime error"):
        provider.search(SearchRequest(request_id="error-event", query="public science"))

    metadata = provider.cache.events()[0].provider_metadata
    assert provider.cache.events()[0].provider_status == "live_error"
    assert metadata["runtime_errors"][0]["code"] == "web_search_unavailable"
    assert metadata["runtime_errors"][0]["message"]["content_redacted"] is True
    assert "secret-value" not in json.dumps(metadata)

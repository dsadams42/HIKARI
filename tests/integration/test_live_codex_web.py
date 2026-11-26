from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.models import AcquisitionBudget, SearchRequest


@pytest.mark.skipif(
    os.environ.get("HIKARI_RUN_LIVE_CODEX_WEB") != "1",
    reason="live Codex web search is opt-in",
)
def test_live_codex_web_bounded_public_science_search(tmp_path: Path) -> None:
    executable = shutil.which("codex")
    if executable is None:
        pytest.skip("Codex CLI is not on PATH")
    provider = CodexWebSearchProvider(
        CodexWebConfig(
            executable=executable,
            scratch_root=tmp_path / "scratch",
            timeout_seconds=180,
            external_transfer_authorized=True,
            allowed_domains=("usgs.gov",),
        ),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=1, max_results=2, max_bytes=100_000),
    )

    result = provider.search(
        SearchRequest(
            request_id="live-codex-public-search",
            query="site:usgs.gov public land cover dataset",
            limit=2,
        )
    )

    assert result.provider == "codex-web"
    assert 1 <= len(result.candidates) <= 2
    assert all(item.uri.startswith("https://") for item in result.candidates)
    assert all(
        item.uri.split("/", 3)[2].lower().endswith("usgs.gov")
        for item in result.candidates
    )
    events = provider.cache.events()
    assert len(events) == 1
    assert events[0].provider == "codex-web"
    assert events[0].result_count == len(result.candidates)

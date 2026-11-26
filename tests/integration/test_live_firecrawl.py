from __future__ import annotations

import os
from pathlib import Path

import pytest

from hikari.acquisition.firecrawl import FirecrawlConfig, FirecrawlProvider
from hikari.acquisition.models import AcquisitionBudget, SearchRequest


@pytest.mark.skipif(
    not (
        os.environ.get("HIKARI_RUN_LIVE_FIRECRAWL") == "1"
        and os.environ.get("FIRECRAWL_API_KEY")
    ),
    reason="live Firecrawl is opt-in and requires an authorized credential",
)
def test_live_firecrawl_bounded_public_search(tmp_path: Path) -> None:
    provider = FirecrawlProvider(
        FirecrawlConfig(
            api_key=os.environ["FIRECRAWL_API_KEY"],
            api_url=os.environ.get("FIRECRAWL_API_URL", "https://api.firecrawl.dev/v2"),
            external_transfer_authorized=True,
            timeout_seconds=30,
        ),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=1, max_results=2, max_bytes=100_000),
    )

    result = provider.search(
        SearchRequest(
            request_id="live-public-search",
            query="site:usgs.gov public land cover dataset",
            limit=2,
        )
    )

    assert result.candidates
    assert all(candidate.uri.startswith("https://") for candidate in result.candidates)

"""Search public Census sources through the HIKARI live discovery path."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from hikari.acquisition.base import AcquisitionError
from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.models import AcquisitionBudget
from hikari.discovery.service import DiscoveryAcquisitionError, DiscoveryObjective, ScientificDiscoveryService, SearchProbePolicy


PUBLISHERS = ("census.gov", "www2.census.gov")
QUERIES = (
    "site:census.gov 2024 state cartographic boundary files Census 1:20,000,000 state boundaries download",
    "site:census.gov 2024 Household Pulse Survey Census Cycle 09 reporting geography state estimates technical documentation August September",
)
CURATED_GEOGRAPHY = "benchmarks/phase_vii/displacement/development/census-2024-states.geojson"


def execute(executable: str, workspace: Path, model: str) -> dict:
    budget = AcquisitionBudget(max_requests=3, max_results=8, max_bytes=64_000)
    provider = CodexWebSearchProvider(
        CodexWebConfig(
            executable=executable, scratch_root=workspace / "scratch", timeout_seconds=90,
            external_transfer_authorized=True, allowed_domains=PUBLISHERS, model=model,
            backend_version=subprocess.check_output([executable, "--version"], text=True, timeout=10).strip(),
        ),
        cache_root=workspace / "cache", budget=budget,
    )
    started = monotonic()
    service = ScientificDiscoveryService(provider)
    objective = DiscoveryObjective(
        scientific_need="Find current-vintage official public documentation for state reporting geography and a state boundary reference.",
        terminology=("state", "cartographic boundary", "Household Pulse Survey", "Cycle 09"),
        geographic_constraints=("United States",), temporal_constraints=("2024",),
        preferred_domains=PUBLISHERS, max_queries=2, max_selected_sources=1,
    )
    receipt = {
        "experiment": "2024 United States state reporting geography and boundary reference discovery",
        "route": "HIKARI ScientificDiscoveryService with CodexWebSearchProvider",
        "authority": "candidate resources pending scientific review",
        "allowed_candidate_domains": PUBLISHERS,
        "codex_cli_version": provider.backend_version,
        "model_requested": model,
        "limits": {"discovery_search_requests": 2, "retrieval_requests": 0, **budget.model_dump(mode="json")},
        "resource_roles": {
            "provider_candidates": "Live model-mediated search metadata filtered by the configured publisher allowlist.",
            "discovery_selection": "HIKARI's ranked candidate under the declared objective.",
            "curated_layer": {"path": CURATED_GEOGRAPHY, "acquisition": "separate local preparation", "used_in_probe": False},
        },
    }
    try:
        result = service.discover(objective, probe_policy=SearchProbePolicy(query_templates=QUERIES))
    except DiscoveryAcquisitionError as exc:
        result = exc.result
        receipt.update(outcome="provider_failure", error=str(exc.cause))
    except AcquisitionError as exc:
        result = None
        receipt.update(outcome="provider_failure", error=str(exc))
    else:
        receipt["outcome"] = "candidates_returned" if result.ranked_candidates else "no_candidates"
    if result is not None:
        # Summarize the candidate records without incorporating source prose into the public receipt.
        discovery = result.model_dump(mode="json", exclude={"ranked_candidates", "selected"})
        for key, candidates in (("ranked_candidates", result.ranked_candidates), ("selected", result.selected)):
            discovery[key] = [item.model_dump(mode="json", exclude={"snippet"}) for item in candidates]
        receipt["discovery"] = discovery
    events = provider.cache.events()
    receipt["provider_events"] = [event.model_dump(mode="json") for event in events]
    receipt["usage"] = {
        "provider_requests": provider.budget.requests, "results": provider.budget.results,
        "retrieved_bytes": provider.budget.bytes, "wall_seconds": round(monotonic() - started, 2),
        "logged_native_web_actions": sum(len(event.provider_metadata.get("web_search_events", [])) for event in events),
    }
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorize-public-search", action="store_true",
                        help="Authorize sending the two declared public-only queries to Codex web search.")
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.authorize_public_search:
        parser.error("The live provider requires --authorize-public-search.")
    executable = shutil.which("codex")
    if not executable:
        parser.error("Install the Codex CLI before running the live probe.")
    with TemporaryDirectory(prefix="hikari-geography-public-probe-") as temporary:
        receipt = execute(executable, Path(temporary), args.model)
    args.output.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"outcome": receipt["outcome"], "usage": receipt["usage"]}))

"""Project reviewed OASIS development cases to HIKARI task and replay inputs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from run_phase_vi_adaptation import write_summary

from hikari.compiler.models import ScientificTask
from hikari.discovery.service import DiscoveryObjective, ScientificDiscoveryService
from hikari.projects.loader import load_project_package


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    package = load_project_package(args.candidate)
    allowed = {variable.input_path for variable in package.task_variables}
    cases = json.loads(args.cases.read_bytes())
    args.output.mkdir(parents=True)
    for case in cases:
        task = ScientificTask.model_validate(case["task"])
        parameters = {key: value for key, value in task.parameters.items() if key in allowed}
        task = task.model_copy(update={"parameters": parameters})
        target = case["native"]
        measure = "attendance at a historical restaurant gathering" if target["count_method"] == "direct_count" else (
            "whole-property guest rooms and suites at opening"
        )
        objective = DiscoveryObjective(
            scientific_need=task.objective, terminology=(case["discovery"]["queries"][0],),
            geographic_constraints=(target["country"], target["locality"]),
            temporal_constraints=(case["task"]["parameters"]["reference_start"],
                                  case["task"]["parameters"]["reference_end"]),
            preferred_source_categories=("institutional_report",),
            preferred_domains=case["discovery"]["allowed_domains"],
            max_queries=1, max_selected_sources=1,
        )
        output = args.output / task.task_id
        output.mkdir()
        write_summary(output / "task.json", task.model_dump(mode="json"))
        write_summary(output / "objective.json", objective.model_dump(mode="json"))

        coverage = package.coverage_for_task(task.parameters)
        fields = () if coverage is None else tuple(dict.fromkeys((
            *coverage.required_attributes, *(field for item in coverage.entity_evidence_alternatives for field in item),
        )))
        queries = {}
        documents = {}
        sources = []
        for source in case["sources"]:
            title = source["locator"]
            uri = source["source_url"]
            excerpt = source["excerpt"]
            sources.append({
                "uri": uri, "title": title, "snippet": excerpt, "source_category": "institutional_report",
            })
            documents[uri] = {
                "media_type": "text/plain", "content": f"{title}\n{excerpt}",
                "provider_metadata": {"publisher": source["publisher"], "language": source["language"],
                                      "source_locator": title, "evidence_fidelity": "bounded_public_excerpt"},
            }
        for attrs in ((), *[(name,) for name in fields], fields):
            request = objective.model_copy(update={"required_attributes": attrs})
            policy = package.search_probe_policy
            variants = ScientificDiscoveryService._probe_queries(request, policy, ()) if policy else (
                ScientificDiscoveryService._queries(request)
            )
            queries.update(dict.fromkeys(variants, sources))
        write_summary(output / "replay.json", {"searches": queries, "documents": documents})
        write_summary(output / "case-scope.json", {
            "family": case["family"], "measure": measure, "allowed_task_parameters": sorted(allowed),
            "external_task_parameters_outside_observation_package": sorted(
                case["task"]["parameters"].keys() - parameters.keys()
            ),
            "sources": tuple(documents),
            "replay_limit": "One public source selected per round from the frozen candidate list.",
        })


if __name__ == "__main__":
    main()

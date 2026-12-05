"""Account for reported tokens and repeated structured context without exposing the context."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path


def encoded(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def measure(directory: Path) -> dict:
    usages: Counter[str] = Counter()
    stages: Counter[str] = Counter()
    request_sizes: dict[str, list[int]] = defaultdict(list)
    fingerprints: dict[str, dict[str, int]] = defaultdict(dict)
    matched = 0
    possible = sorted(directory.glob("[0-9][0-9]-request.json"))
    possible.extend(sorted(directory.glob("reasoning-request.json")))
    for path in possible:
        response_path = path.with_name(path.name.replace("-request.json", "-response.json"))
        if path.name == "reasoning-request.json":
            response_path = path.with_name("reasoning-result.json")
        if not response_path.is_file():
            continue
        request = json.loads(path.read_bytes())
        response = json.loads(response_path.read_bytes())
        matched += 1
        instructions = request["task_instructions"].lower()
        categories = {
            "extract": "Extract only scientific observations",
            "validate": "Assess whether the supplied untrusted evidence",
            "repair": "Propose one targeted revision",
            "artifact_formulation": "Propose a typed scientific artifact workflow",
        }
        stage = next((name for name, prefix in categories.items() if instructions.startswith(prefix.lower())), "other")
        stages[stage] += 1
        for name, value in (response.get("usage") or {}).items():
            if type(value) is int:
                usages[name] += value
        context = request.get("context", {})
        sections = {
            "whole_request": request,
            "project_knowledge": request.get("project_knowledge"),
            "repair_parent_package": context.get("current_package"),
            "supervision": context.get("demonstrations"),
            "model_tool_catalog": context.get("artifact_capabilities") or context.get("capability_catalog"),
            "evidence_fragments": context.get("evidence_fragments"),
        }
        for name, value in sections.items():
            if value in (None, {}, []):
                continue
            payload = encoded(value)
            size = len(payload)
            fingerprints[name][hashlib.sha256(payload).hexdigest()] = size
            request_sizes[name].append(size)
    sections = {}
    for name, sizes in sorted(request_sizes.items()):
        unique_bytes = sum(fingerprints[name].values())
        sections[name] = {
            "uses": len(sizes), "distinct_payloads": len(fingerprints[name]),
            "sum_canonical_utf8_bytes": sum(sizes), "sum_unique_utf8_bytes": unique_bytes,
            "exact_repeat_utf8_bytes": sum(sizes) - unique_bytes,
        }
    return {"recorded_request_response_pairs": matched, "classified_stages": dict(stages),
            "reported_usage": dict(usages), "structured_request_sections": sections}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", help="Public label=local receipt directory")
    args = parser.parse_args()
    summaries = {}
    for assignment in args.runs:
        label, directory = assignment.split("=", 1)
        summaries[label] = measure(Path(directory))
    print(json.dumps({
        "schema_version": 1, "accounting": "Reported backend tokens and canonical JSON byte lengths. Byte repetition is not billable token savings.",
        "runs": summaries,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

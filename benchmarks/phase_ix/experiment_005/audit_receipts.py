"""Verify Experiment 005 exposure and publish prompt fingerprints without raw prompts."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from run_study import ARMS, HERE, MODEL, Study, canonical_digest, digest, put, read, sources_and_case


def audit(study):
    phases = []
    common_prompts = set()
    fixture_names = {name for row in study.roster for name in row["entities"]}
    episode_ids = {row["episode"] for row in study.inventory}
    for arm in ARMS:
        for directory in sorted((study.configurations / arm).glob("attempt-*")):
            for path in sorted(directory.glob("*.request.json")):
                request = read(path)
                serialized = json.dumps(request, ensure_ascii=False)
                assert not any(name in serialized for name in fixture_names), "Fixture leaked into initialization"
                payload = request["context"].pop("supporting_materials")
                visible = {item["episode_id"] for item in payload}
                assert visible == (episode_ids if arm.startswith("t2") else set()), "Wrong supervision exposure"
                repair = request["context"].pop("prior_technical_failure", None)
                if directory.name == "attempt-1":
                    assert repair is None
                    common_prompts.add(canonical_digest(request))
                result_name = path.with_suffix(".result.json")
                result = read(result_name) if result_name.exists() else {}
                compiled_decision = directory / "compilation.json"
                compilation = read(compiled_decision) if compiled_decision.exists() else {}
                phases.append({
                    "arm": arm, "attempt": directory.name, "request_sha256": digest(path),
                    "response_sha256": digest(result_name) if result else None, "reasoning_status": result.get("status"),
                    "compiled": compilation.get("executable"), "visible_episode_ids": sorted(visible),
                    "compiler_gap_reasons": [item["reason"] for item in compilation.get("capability_gaps", [])],
                    "technical_repair": repair is not None, "model": result.get("backend_configuration", {}).get("model"),
                    "usage": result.get("usage"),
                })
    if phases:
        assert len(common_prompts) == 1, "Initialization prompts differ apart from the supervision payload"
    evidence_hashes = defaultdict(set)
    active_routes = defaultdict(set)
    no_raw_demonstrations = True
    production_ids = set()
    runtime_gate = defaultdict(Counter)
    for row in study.roster:
        corpus, _ = sources_and_case(row, study.authority)
        for path in (study.archive / "production" / row["id"]).glob("*/study-*/request.json"):
            spec = read(path)
            assert spec["task"]["task_id"] == row["id"]
            assert spec["demonstrations"] == []
            assert path.parent.name not in production_ids, "Duplicate production receipt identity"
            production_ids.add(path.parent.name)
            evidence_hashes[row["id"]].add(canonical_digest(spec["corpus"]))
            assert canonical_digest(spec["corpus"]) == canonical_digest(corpus.model_dump(mode="json"))
            snapshot = path.parent / "draft-observations.json"
            if snapshot.exists():
                gate = runtime_gate[f'{row["partition"]}/{spec["arm_id"][:2]}']
                for record in read(snapshot)["observations"]:
                    gate["numeric_drafts" if record["observation"]["value"] is not None else "null_drafts"] += 1
                    for validation in record["validation"]:
                        gate[validation["scientific_outcome"]] += 1
                    gate[f'review_status:{record["review_status"]}'] += 1
            for trace in (path.parent / "reasoning").glob("*.request.json"):
                request = read(trace)
                no_raw_demonstrations &= "historical_demonstrations" not in request["context"]
                active_routes[row["id"]].add(request["request_id"].split("-")[0])
    assert no_raw_demonstrations
    for path in (study.archive / "evaluator").glob("*/source-first/*.request.json"):
        payload = read(path)["context"]
        assert set(payload) == {"review_case"}, "A source-first reviewer saw submission information"
    for path in (study.archive / "evaluator").glob("*/submission-*/backend/*.request.json"):
        payload = read(path)["context"]
        assert set(payload) == {"review_case", "independent_reconstruction", "submitted_science"}
        submitted = payload["submitted_science"]
        assert submitted["submission_id"].startswith("submission-")
        assert not any(key in submitted for key in ("arm", "configuration", "package", "replicate"))
    put(HERE / "initialization-and-repair.json", {
        "common_prompt_without_supervision_sha256": next(iter(common_prompts), None),
        "model": MODEL, "codex_cli": study.cli_version, "attempts": phases,
        "matched_production_corpus_checks": {case: len(values) == 1 for case, values in evidence_hashes.items()},
        "trace_operations_by_cluster": {case: sorted(values) for case, values in active_routes.items()},
        "distinct_fresh_production_receipts": len(production_ids),
        "draft_runtime_gate_counts": {arm: dict(counts) for arm, counts in runtime_gate.items()},
        "no_raw_demonstrations_in_production_requests": no_raw_demonstrations,
        "source_first_payload_checked": True, "opaque_submission_payload_checked": True,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--prepared", type=Path, required=True)
    args = parser.parse_args()
    study = Study(args.archive.resolve(), args.prepared.resolve())
    study.validate()
    audit(study)


if __name__ == "__main__":
    main()

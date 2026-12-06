"""Recover reviews skipped after a structured bound collided with the scalar projection."""

from __future__ import annotations

import argparse
import subprocess
from collections import Counter
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from hikari.evaluation.scientific_review import IndependentScientificEvaluator

from run_study import ARMS, HERE, Meter, Study, TracedBackend, canonical_digest, digest, observations, put, read, sources_and_case

EXPLICIT_BOUNDS = {
    "at least": "at least",
    "lower bound inclusive": "at least",
    "more than": "more than",
    "lower bound exclusive": "more than",
    "upper bound": "upper bound",
    "approximate": "approximate",
}


def scalar_bound(observation):
    """Unwrap only an explicit supported scalar representation without changing meaning."""
    value = observation.get("value")
    if not isinstance(value, dict):
        return observation
    if value.keys() != {"value", "bound"} or type(value["value"]) not in (int, float):
        raise ValueError("Structured value has no approved scalar projection")
    raw = value["bound"]
    if not isinstance(raw, str):
        raise ValueError("Structured bound does not specify a qualifier")
    qualifier = EXPLICIT_BOUNDS.get(raw.casefold().replace("_", " ").strip())
    if qualifier is None:
        raise ValueError("Unrecognized explicit scalar bound")
    context = observation.get("scientific_context") or {}
    uncertainty = observation.get("uncertainty") or {}
    original = context.get("qualifier") or uncertainty.get("qualifier")
    if original and (
        not isinstance(original, str)
        or EXPLICIT_BOUNDS.get(original.casefold().replace("_", " ").strip()) != qualifier
    ):
        raise ValueError("Structured bound conflicts with other submitted qualifier")
    return {**observation, "value": value["value"], "scientific_context": {**context, "qualifier": qualifier}}


def project(path, corpus, case, opaque, completed, scratch):
    trace = path / "draft-observations.json"
    if not trace.is_file():
        return observations(path, corpus, case, opaque, completed), 0
    document = read(trace)
    normalized, changed = [], 0
    for record in document["observations"]:
        original = record["observation"]
        projected = scalar_bound(original)
        changed += projected != original
        normalized.append({**record, "observation": projected})
    if not changed:
        return observations(path, corpus, case, opaque, completed), 0
    with TemporaryDirectory(dir=scratch, prefix="projection-") as temp:
        mirror = Path(temp)
        database = path / "workspace/hikari.sqlite3"
        if database.exists():
            (mirror / "workspace").mkdir()
            for artifact in database.parent.glob("hikari.sqlite3*"):
                copyfile(artifact, mirror / "workspace" / artifact.name)
        put(mirror / trace.name, {"observations": normalized})
        return observations(mirror, corpus, case, opaque, completed), changed


def revise(study):
    results = []
    meter = Meter(study.archive)
    run_key = digest(study.freeze_path)
    for row in study.roster:
        folder = study.archive / "evaluator" / row["id"]
        seal = folder / "reconstruction.json"
        if not seal.exists() or not (folder / "stage-error.json").exists():
            continue
        corpus, case = sources_and_case(row, study.authority)
        arms = sorted(ARMS, key=lambda arm: canonical_digest([run_key, row["id"], arm]))
        for index, arm in enumerate(arms, 1):
            opaque = f"submission-{index:02}"
            origin = study.archive / "production" / row["id"] / arm
            production = read(origin / "status.json")
            comparison = folder / opaque
            endpoint = comparison / "judgment.json"
            result = comparison / "projection-correction.json"
            if result.exists():
                results.append(read(result))
                continue
            if not production.get("receipt_dir") or endpoint.exists():
                continue
            target = {"cluster": row["id"], "arm": arm, "original_disposition": "skipped_after_projection_failure",
                      "input_receipt_sha256": production["capture_sha256"], "original_reconstruction_sha256": digest(seal)}
            comparison.mkdir(parents=True, exist_ok=True)
            try:
                submission, changed = project(origin / production["receipt_dir"], corpus, case, opaque,
                                              production["status"] == "execution_completed", comparison)
                put(comparison / "submission.json", submission.model_dump(mode="json"))
                (comparison / seal.name).write_bytes(seal.read_bytes())
                evaluator = IndependentScientificEvaluator(
                    TracedBackend(comparison / "backend", meter, "review", opaque, study.cli_version),
                    study.reviewer, expected_context_digest=study.reviewer.digest, timeout_seconds=100,
                )
                feedback = evaluator.judge(case, submission, comparison)
                target.update(status=feedback.state, normalized_claims=changed, judgment_digest=feedback.digest)
            except (ValueError, RuntimeError, OSError) as exc:
                target.update(status="projection_unavailable", error_type=type(exc).__name__)
                put(comparison / "projection-correction-error.local.json", {"message": str(exc)})
            put(result, target)
            results.append(target)
            print(row["id"], opaque, target["status"], flush=True)
    put(HERE / "review-projection-correction.json", {
        "correction_commit": subprocess.check_output(
            ["git", "log", "-1", "--format=%H", "--", __file__], cwd=HERE, text=True).strip(),
        "production_reexecutions": 0, "reconstruction_reexecutions": 0,
        "frozen_scientific_evaluation_contract_changed": False,
        "status_counts": dict(Counter(entry["status"] for entry in results)), "affected_cells": results,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--prepared", type=Path, required=True)
    args = parser.parse_args()
    study = Study(args.archive.resolve(), args.prepared.resolve())
    study.validate()
    revise(study)


if __name__ == "__main__":
    main()

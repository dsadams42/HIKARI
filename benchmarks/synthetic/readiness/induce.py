"""Capture a bounded live induction probe on fictional historical survey tables."""

import argparse
import csv
import json
from pathlib import Path

from hikari.adaptation.single_pass import SinglePassAdapter
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.core.capability_registry import default_capability_registry
from hikari.demonstrations.ingestion import ingest_collection


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--authorize-synthetic-codex", action="store_true", required=True)
    parser.add_argument("--model")
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    source = workspace / "demonstrations"
    source.mkdir(parents=True, exist_ok=False)
    columns = (
        "sample_id", "eligible_count", "observed_count", "observed_fraction",
        "sample_volume_ml", "sample_volume_l",
    )
    rows = (
        ("S-A12", 20, 3, 0.15, 240, 0.24),
        ("S-B22", 8, 5, 0.625, 1075, 1.075),
        ("S-C77", 16, 4, 0.25, 3000, 3.0),
        ("S-D09", 12, 0, 0.0, 80, 0.08),
    )
    for index, row in enumerate(rows, 1):
        pair = source / f"example_{index:03d}"
        pair.mkdir()
        (pair / "input.json").write_text(json.dumps({
            "objective": "Produce comparable rows from fictional sample survey records.",
            "study_area": ("ridge", "plain", "marsh", "coast")[index - 1],
        }) + "\n")
        with (pair / "output.csv").open("w", newline="") as table:
            writer = csv.writer(table)
            writer.writerow(columns)
            writer.writerow(row)
    collection = ingest_collection(source, workspace / "ingested", project_id="synthetic-sample-rates")
    backend = CodexCliBackend(CodexCliConfig(
        scratch_root=workspace / "scratch", external_transfer_authorized=args.authorize_synthetic_codex,
        timeout_seconds=120, model=args.model,
    ))
    result = SinglePassAdapter(backend, default_capability_registry()).adapt(
        collection, project_name="Synthetic sample rates", output_directory=workspace / "candidate",
    )
    print(result.report.model_dump_json(indent=2))
    print("Executable rule IDs:", ", ".join(item.rule_id for item in result.package.declarative_rules))


if __name__ == "__main__":
    main()

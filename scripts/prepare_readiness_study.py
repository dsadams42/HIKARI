"""Prepare a fictional environmental study with separate evaluator inputs."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from hikari.compiler.models import ScientificTask
from hikari.core.contracts import ExecutionBudget
from hikari.evaluation.matching import MatchingConfig
from hikari.evaluation.study import (
    StudyApproval,
    StudyCorpus,
    StudyModelConfiguration,
    StudyRunSpec,
    StudySource,
    canonical_digest,
    write_study_artifact,
)
from hikari.evaluation.study_scoring import ReferenceTask, StudyReferences
from hikari.projects.loader import load_project_package
from hikari.projects.models import TaskVariable


ROOT = Path(__file__).resolve().parents[1]


def prepare(learned_path: Path, runtime: Path, evaluator: Path, model: str | None) -> None:
    runtime = runtime.resolve()
    evaluator = evaluator.resolve()
    if runtime.is_relative_to(evaluator) or evaluator.is_relative_to(runtime):
        raise ValueError("Use separate roots for runtime and evaluator inputs")
    runtime.mkdir(parents=True, exist_ok=False)
    evaluator.mkdir(parents=True, exist_ok=False)
    learned = load_project_package(learned_path)
    explicit = load_project_package(ROOT / "examples/projects/environmental-monitoring.json").model_copy(update={
        "package_version": "0.1.1-study",
        "task_variables": (TaskVariable(
            variable_id="study-region", input_path="region", description="Region supplied by the fixed task.",
            data_type="string",
        ),),
    })
    demonstrations = []
    historical = ROOT / "examples/phase_ii/environmental_monitoring"
    for folder in sorted(historical.glob("example_*")):
        with (folder / "output.csv").open(newline="", encoding="utf-8") as handle:
            demonstrations.append({
                "input": json.loads((folder / "input.json").read_bytes()),
                "outputs": list(csv.DictReader(handle)),
            })
    station = "station-a"
    region = "synthetic-east"
    source_uri = "https://synthetic.example/stations/station-a"
    corpus = StudyCorpus(
        corpus_id="fictional-station-a", preparer="study-preparer",
        scope="One invented station on one day.",
        declaration="The public fictional corpus is complete for this supplied-evidence diagnostic.",
        sources=(StudySource(
            uri=source_uri,
            text=f"SYNTHETIC RECORD. station_id: {station}; region: {region}; observed_date: 2026-05-01; "
                 f"temperature_c: 21.0 degrees Celsius; source_url: {source_uri}; review_state: draft.",
        ),),
    )
    source_hashes = {
        file.relative_to(ROOT).as_posix(): sha256(file.read_bytes()).hexdigest()
        for file in sorted((ROOT / "src/hikari").rglob("*.py"))
    }
    framework_revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
    ).strip()
    codex_version = subprocess.check_output(["codex", "--version"], text=True).strip()
    schema = {
        "type": "object",
        "properties": {"station_id": {"type": "string"}, "temperature_c": {"type": "number"}},
        "required": ["station_id", "temperature_c"],
    }
    plan = {
        "experiment_id": "readiness-station",
        "comparison": "practical",
        "framework_version": framework_revision,
        "framework_digest": canonical_digest(source_hashes),
        "task": ScientificTask(
            task_id=station,
            objective="Extract the reported air temperature for station-a in degrees Celsius.",
            parameters={"region": region},
        ),
        "corpus": corpus,
        "output_schema": schema,
        "abstention_key_fields": ("station_id",),
        "model_configuration": StudyModelConfiguration(
            backend="codex-cli", version=codex_version, model=model,
        ),
        "budget": ExecutionBudget(max_reasoning_calls=12, timeout_seconds=120),
    }
    adapt_approval = StudyApproval(
        actor="audit-operator", rationale="Approve the recorded package for a synthetic engineering rehearsal.",
        pilot_only=learned.has_provisional_induced_rules,
    )
    manual_approval = StudyApproval(
        actor="audit-operator", rationale="Use the checked-in diagnostic reference with the study's region binding.",
    )
    candidates = (
        ("learned-1", "t3_learned_package", "compiled", 1, learned, adapt_approval, ()),
        ("learned-2", "t3_learned_package", "compiled", 2, learned, adapt_approval, ()),
        ("explicit-1", "t5_explicit_rule_reference", "compiled", 1, explicit, manual_approval, ()),
        ("direct-1", "t2_raw_demonstrations", "bounded_codex", 1, None, None, tuple(demonstrations)),
    )
    for filename, treatment, route, replicate, package, approval, examples in candidates:
        write_study_artifact(runtime / f"{filename}.json", StudyRunSpec(
            **plan, treatment=treatment, route=route, replicate=replicate, package=package,
            approval=approval, demonstrations=examples,
        ))
    write_study_artifact(evaluator / "references.json", StudyReferences(
        experiment_id=plan["experiment_id"],
        tasks=(ReferenceTask(
            task_id=station,
            matching=MatchingConfig(key_fields=("station_id",), evaluated_fields=("temperature_c",)),
            records=({
                "station_id": station, "temperature_c": 21.0,
                "evidence_fragment_ids": [corpus.fragments()[0]["fragment_id"]],
            },),
        ),),
    ))
    with (evaluator / "isolation-canary.txt").open("xb") as handle:
        handle.write(b"Fictional unrelated isolation check for the readiness diagnostic.\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--learned-package", type=Path, required=True)
    parser.add_argument("--runtime-inputs", type=Path, required=True)
    parser.add_argument("--evaluator-inputs", type=Path, required=True)
    parser.add_argument("--model")
    options = parser.parse_args()
    prepare(options.learned_package, options.runtime_inputs, options.evaluator_inputs, options.model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

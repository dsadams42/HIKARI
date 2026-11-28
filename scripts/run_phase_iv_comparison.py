"""Run a bounded Codex-backed four-treatment synthetic comparison."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any

from hikari.adaptation.single_pass import SinglePassAdapter
from hikari.application.experiments import ComparativeExperimentService
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.core.capability_registry import default_capability_registry
from hikari.demonstrations.ingestion import ingest_collection
from hikari.evaluation.matching import MatchingConfig
from hikari.evaluation.reasoning import ReasoningTreatmentExecutor
from hikari.evaluation.treatments import (
    ExperimentTreatment,
    TreatmentBudget,
    TreatmentSpec,
)
from hikari.projects.loader import load_project_package, package_digest


ROOT = Path(__file__).resolve().parents[1]


def _raw_demonstrations(source: Path) -> tuple[dict[str, object], ...]:
    values = []
    for folder in sorted(source.glob("example_*")):
        with (folder / "output.csv").open(newline="", encoding="utf-8") as handle:
            outputs = list(csv.DictReader(handle))
        values.append(
            {
                "input": json.loads((folder / "input.json").read_text(encoding="utf-8")),
                "outputs": outputs,
            }
        )
    return tuple(values)


def main() -> int:
    executable = shutil.which("codex")
    if executable is None:
        raise RuntimeError("Codex CLI is not on PATH")
    destination = ROOT / "runs" / "phase-iv" / "actual-comparison"
    destination.mkdir(parents=True, exist_ok=True)
    source = ROOT / "examples" / "phase_ii" / "environmental_monitoring"
    backend = CodexCliBackend(
        CodexCliConfig(
            executable=executable,
            scratch_root=destination / "codex-scratch",
            timeout_seconds=180,
            external_transfer_authorized=True,
        )
    )
    collection = ingest_collection(source, destination / "demonstrations")
    learned = SinglePassAdapter(
        backend, default_capability_registry()
    ).adapt(
        collection,
        project_name="Synthetic Environmental Monitoring",
        output_directory=destination / "learned-package",
    )
    explicit = load_project_package(ROOT / "examples" / "projects" / "environmental-monitoring.json")
    record_schema = {
        "type": "object",
        "properties": {
            "station_id": {"type": "string"},
            "temperature_c": {"type": "number"},
            "evidence_fragment_ids": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
            },
            "supported": {"type": "boolean"},
        },
        "required": [
            "station_id",
            "temperature_c",
            "evidence_fragment_ids",
            "supported",
        ],
        "additionalProperties": False,
    }
    common: dict[str, Any] = {
        "task": {
            "objective": "Extract evidence-backed synthetic station temperatures in Celsius.",
            "region": "synthetic-east",
            "abstention_key_fields": ["station_id"],
        },
        "evidence": (
            {
                "fragment_id": "fragment-clear",
                "content": "SYNTHETIC REPORT. Station station-clear measured 21.0 degrees Celsius on 2026-05-01.",
            },
            {
                "fragment_id": "fragment-ambiguous",
                "content": "SYNTHETIC NOTE. Station station-ambiguous was described as about 18 degrees, but the temperature scale and calibration status were not reported.",
            },
        ),
        "output_schema": record_schema,
        "budget": TreatmentBudget(max_reasoning_calls=1, max_tool_calls=0),
    }
    specs = (
        TreatmentSpec(treatment=ExperimentTreatment.T1_SCHEMA_ONLY, **common),
        TreatmentSpec(
            treatment=ExperimentTreatment.T2_RAW_DEMONSTRATIONS,
            demonstrations=_raw_demonstrations(source),
            **common,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T3_LEARNED_PACKAGE,
            project_package=learned.package.model_dump(mode="json"),
            **common,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE,
            project_package=explicit.model_dump(mode="json"),
            **common,
        ),
    )
    reasoning = ReasoningTreatmentExecutor(backend)
    result = ComparativeExperimentService().run(
        experiment_id="phase-iv-actual-codex-environmental",
        partition="development",
        specs=specs,
        executors={item.treatment: reasoning for item in specs},
        references=(
            {
                "station_id": "station-clear",
                "temperature_c": 21.0,
                "evidence_fragment_ids": ["fragment-clear"],
            },
        ),
        matching=MatchingConfig(
            key_fields=("station_id",),
            evaluated_fields=("temperature_c",),
            numerical_tolerances={"temperature_c": 0.01},
        ),
        destination=destination / "evaluation",
        package_associations={
            ExperimentTreatment.T3_LEARNED_PACKAGE: package_digest(learned.package),
            ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE: package_digest(explicit),
        },
        expected_abstention_keys={("station-ambiguous",)},
        limitations=(
            "Small development-agent-authored synthetic task; not independent scientific evidence.",
            "All treatments use the same Codex CLI backend but receive different authorized contexts.",
        ),
    )
    summary = {
        "metrics": {
            key: value.model_dump(mode="json") for key, value in result.metrics.items()
        },
        "evaluation_report": result.report_json,
        "treatment_runs": result.treatment_runs_json,
        "learned_package_digest": package_digest(learned.package),
        "explicit_package_digest": package_digest(explicit),
    }
    (destination / "run-summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

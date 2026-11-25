"""Offline end-to-end demonstration of HIKARI's implemented substrate."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from hikari.backends.mock import MockReasoningBackend
from hikari.core.contracts import ReasoningRequest
from hikari.core.execution import ExecutionEngine
from hikari.core.recording import RunRecorder
from hikari.evidence.models import (
    ArtifactType,
    EvidenceFragment,
    EvidenceLocation,
    Observation,
)
from hikari.evidence.store import ArtifactStore
from hikari.projects.loader import load_project_package, package_digest
from hikari.tools.registry import ToolRegistry


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def run_demo(output_root: Path, *, run_id: str = "synthetic-environmental") -> dict[str, Any]:
    """Run a deterministic source-to-observation example without network or LLM calls."""

    RunRecorder(output_root, run_id, require_new=True)
    package = load_project_package(
        PROJECT_ROOT / "examples" / "projects" / "environmental-monitoring.json"
    )
    source_path = (
        PROJECT_ROOT / "examples" / "synthetic" / "environmental_report.txt"
    )
    source_bytes = source_path.read_bytes()
    store = ArtifactStore(output_root / run_id / "evidence")
    artifact = store.put_bytes(
        source_bytes,
        source_uri="synthetic://environmental-report/alpha-01",
        artifact_type=ArtifactType.DOCUMENT,
        media_type="text/plain",
        publisher="HIKARI synthetic fixture",
        language="en",
        metadata={"synthetic": True},
    )
    fragment_id = f"fragment-{hashlib.sha256(b'12.0 degrees Celsius').hexdigest()[:12]}"
    fragment_content = "Air temperature: 12.0 degrees Celsius"
    source_text = source_bytes.decode("utf-8")
    character_start = source_text.index(fragment_content)
    fragment = EvidenceFragment(
        fragment_id=fragment_id,
        artifact_id=artifact.artifact_id,
        content=fragment_content,
        location=EvidenceLocation(
            section="measurement",
            character_start=character_start,
            character_end=character_start + len(fragment_content),
        ),
        extraction_method="deterministic-synthetic-fixture",
    )
    output = {
        "station_id": "ALPHA-01",
        "temperature_c": 12.0,
        "evidence_fragment_ids": [fragment.fragment_id],
    }
    request = ReasoningRequest(
        request_id="synthetic-extraction-001",
        task_instructions="Extract the reported station temperature from the supplied fragment.",
        context={
            "artifact_id": artifact.artifact_id,
            "fragment": fragment.model_dump(mode="json"),
        },
        project_knowledge={
            "project_id": package.project_id,
            "knowledge_rules": [
                rule.model_dump(mode="json") for rule in package.knowledge_rules
            ],
        },
        output_schema=package.output_schema,
        constraints=(
            "Use only the supplied evidence fragment.",
            "Preserve the fragment identifier in the output.",
        ),
    )
    engine = ExecutionEngine(
        backend=MockReasoningBackend(output),
        tools=ToolRegistry(),
        runs_root=output_root,
    )
    outcome = engine.execute(package.agents[0], request, run_id=run_id)
    if outcome.result is None or outcome.result.structured_output is None:
        raise RuntimeError(f"synthetic demonstration failed: {outcome.errors}")

    structured_output = outcome.result.structured_output
    observation = Observation(
        observation_id="observation-alpha-temperature-001",
        entity_id=str(structured_output["station_id"]).lower(),
        attribute_id="temperature",
        value=structured_output["temperature_c"],
        unit="Cel",
        temporal_context={"date": "2026-11-20"},
        evidence_fragment_ids=structured_output["evidence_fragment_ids"],
        extensions={"synthetic": True},
    )
    recorder = RunRecorder(output_root, run_id)
    recorder.write_json("artifact.json", artifact.model_dump(mode="json"))
    recorder.write_json("fragment.json", fragment.model_dump(mode="json"))
    recorder.write_json("observation.json", observation.model_dump(mode="json"))
    manifest = json.loads(
        (recorder.run_dir / "manifest.json").read_text(encoding="utf-8")
    )
    manifest.update(
        {
            "project_id": package.project_id,
            "project_package_version": package.package_version,
            "project_package_digest": package_digest(package),
            "artifact_ids": [artifact.artifact_id],
            "observation_ids": [observation.observation_id],
            "synthetic": True,
        }
    )
    recorder.write_manifest(manifest)
    recorder.append_event(
        "observation.persisted",
        {
            "observation_id": observation.observation_id,
            "evidence_fragment_ids": list(observation.evidence_fragment_ids),
        },
    )
    return {
        "run_id": run_id,
        "status": outcome.status.value,
        "run_directory": str(recorder.run_dir.resolve()),
        "artifact_id": artifact.artifact_id,
        "observation_id": observation.observation_id,
        "project_package_digest": package_digest(package),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=Path("runs"))
    parser.add_argument("--run-id", default="synthetic-environmental")
    arguments = parser.parse_args()
    summary = run_demo(arguments.output_root, run_id=arguments.run_id)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

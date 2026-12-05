"""Acquire, profile and qualify an explicitly reviewed public geographic reference."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from run_phase_vi_adaptation import write_summary
from run_phase_vii_collection import save_drafts

from hikari.acquisition.direct import DirectHttpAcquisitionProvider, DirectHttpConfig
from hikari.acquisition.models import AcquisitionBudget
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import ExecutionBudget
from hikari.evaluation.study import write_study_artifact
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage


def _step(operation, capability, configuration, inputs, *, depends_on=()):
    return {
        "operation_id": operation, "capability_id": capability, "configuration": configuration,
        "bindings": {name: {"source": source, "port": port} for name, (source, port) in inputs.items()},
        "depends_on": list(depends_on),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allowed-domain", required=True)
    parser.add_argument("--authorize-public-http", required=True, action="store_true")
    args = parser.parse_args()
    policy = json.loads(args.spec.read_bytes())
    output = args.output.resolve()
    output.mkdir(parents=True)
    steps = [
        _step("access", "dataset_access_assessment", {
            "approved_endpoint": policy["approved_endpoint"], "max_sample_bytes": 1_000_000,
        }, {}),
        _step("prepare", "geographic_reference_preparation", policy["preparation"],
              {"sample": ("access", "sample"), "acquisition": ("access", "assessment")}, depends_on=("access",)),
        _step("profile", "dataset_profiling", {"mode": "full"},
              {"dataset": ("prepare", "geography")}, depends_on=("prepare",)),
        _step("fitness", "fitness_for_use_assessment", {
            "intended_use": "Declare the geographic reference supplied for scientific reporting support.",
            "criteria": [
                {"kind": "required_fields", "fields": [
                    "reference_id", *policy["preparation"]["property_map"], *policy["preparation"]["scope_properties"],
                ]},
                {"kind": "full_dataset_completeness", "field": "reference_id", "minimum_share": 1.0},
                {"kind": "scientific_judgment", "requirement": "Confirm authority, vintage, grain and release suitability."},
            ],
        }, {"profile": ("profile", "profile")}, depends_on=("profile",)),
    ]
    deliverables = {
        "raw_source": ("access", "sample"), "acquisition": ("access", "assessment"),
        "reference": ("prepare", "geography"), "preparation": ("prepare", "report"),
        "profile": ("profile", "profile"), "fitness": ("fitness", "assessment"),
    }
    objective = "Acquire and qualify a fixed public geometry reference while preserving byte provenance and review."
    capabilities = tuple(step["capability_id"] for step in steps)
    package = ProjectPackage(
        project_id="public-geographic-reference-phase-viii", name="Scoped public reference acquisition",
        objective=objective, package_version="0.1.0-phase-viii", required_capabilities=capabilities,
        ontology={}, output_schema={"type": "object", "properties": {}},
        agents=({"agent_id": "typed-reference", "purpose": objective, "instructions": "Run the approved typed graph.",
                 "capabilities": capabilities, "completion_criteria": ["Stage the bounded reference for review."]},),
        extensions={"artifact_workflow": {"version": "1.0", "inputs": {}, "steps": steps, "deliverables": {
            key: {"source": source, "port": port} for key, (source, port) in deliverables.items()
        }}},
    )
    app = ResearchApplication(output / "work", extraction_backend=MockReasoningBackend({}),
                              allow_unregistered_experimental=True)
    provider = DirectHttpAcquisitionProvider(
        DirectHttpConfig(allowed_domains=(args.allowed_domain,), external_transfer_authorized=True,
                         timeout_seconds=35, max_bytes=1_000_000),
        cache_root=output / "access", budget=AcquisitionBudget(max_requests=1, max_bytes=1_000_000, max_results=4),
    )
    task = ScientificTask(task_id="census-reference-qualification", objective=objective, parameters={})
    write_study_artifact(output / "controlled-reference-package.json", package)
    run = app.artifact_workflows.start(
        package, task, {}, run_id=task.task_id, approval=ExecutionApproval.EXPERIMENTAL,
        budget=ExecutionBudget(max_reasoning_calls=1, max_tool_calls=1), provider=provider,
    )
    write_study_artifact(output / "run.json", run)
    result = {
        "state": run.state.value, "package_sha256": package_digest(package), "authority": "scientific_review_pending",
        "treatment": "operator-authorized_reference_acquisition_and_normalization",
        "acquisition_events": [item.model_dump(mode="json") for item in provider.cache.events()],
        "operation_errors": {key: value.error for key, value in run.operations.items() if value.error},
        "drafts": save_drafts(app, run.run_id, output),
    }
    write_summary(output / "summary.json", result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

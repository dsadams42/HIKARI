"""Rebind validated Harvey drafts to a single report date without new reasoning."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from run_displacement import APPROVAL, archive_run, bind_harvey_report_date
from verification import write

from hikari.application.artifact_runs import ArtifactResource
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ScientificTask
from hikari.projects.loader import load_project_package
from hikari.projects.models import ProjectPackage
from hikari.workflow.scientific_artifacts import ArtifactScope


def run(source: Path, output: Path) -> None:
    original = json.loads((source / "run.json").read_bytes())
    task = ScientificTask.model_validate(original["workflow"]["task"])
    package = load_project_package(source / "candidate.json")
    candidate, task = bind_harvey_report_date(package, task)
    graph = candidate.extensions["artifact_workflow"]
    extensions = {key: value for key, value in candidate.extensions.items() if key != "observation_handoff"}
    capabilities = list(dict.fromkeys(step["capability_id"] for step in graph["steps"]))
    draft_package = ProjectPackage.model_validate({
        "project_id": candidate.project_id, "package_version": candidate.package_version,
        "name": candidate.name, "objective": task.objective, "ontology": {}, "output_schema": {"type": "object"},
        "task_variables": candidate.task_variables,
        "required_capabilities": capabilities, "extensions": extensions,
        "agents": [{
            "agent_id": "compose-reviewed-drafts", "purpose": "Stage the derivative linked public venue draft.",
            "instructions": "Consume only the scoped supported observations and the declared reference resources.",
            "capabilities": capabilities, "completion_criteria": ["Read back the related draft products."],
        }],
    })
    original_app = ResearchApplication(source / "work", extraction_backend=MockReasoningBackend({}))
    original_store = original_app.artifact_workflows.store
    scope = ArtifactScope(
        project_id=package.project_id, package_digest=original["workflow"]["package_digest"],
        task_id=original["workflow"]["task"]["task_id"], run_id=original["run_id"],
    )
    materialized = original["operations"]["artifact-inputs"]["output"]
    if not materialized["required_review_observation_ids"]:
        raise ValueError("This diagnostic requires already supported observations with retained review IDs.")
    artifacts = materialized["artifacts"]
    resources, source_refs = {}, {}
    for name in graph["inputs"]:
        ref = original_store.resolve(artifacts[name], scope=scope)
        content = original_store.read(ref.artifact_id, scope=scope)
        resources[name] = ArtifactResource(
            media_type=ref.media_type, content=content, source_uri=ref.configuration.get("source_uri"),
            source_sha256=ref.configuration.get("source_sha256") or ref.content_hash,
        )
        source_refs[name] = ref.model_dump(mode="json")
    supported = json.loads(resources["shelter_observations"].content)
    validated_ids = set(materialized["required_review_observation_ids"])
    if {row["observation_id"] for row in supported} != validated_ids:
        raise ValueError("The staged source observations differ from the recorded scoped supported set.")
    if not all(row["validation_status"] == "supported_draft" for row in supported):
        raise ValueError("The held source observations cannot contribute to a linked draft.")
    if {row["attribute_id"] for row in supported} != {
        "population_count", "shelter_name", "measure_kind", "population_definition", "reporting_scope", "reference_end",
    }:
        raise ValueError("The approved diagnostic scope requires the supported report-date case with unknown start.")
    output.mkdir(parents=True)
    write(output / "candidate.json", draft_package.model_dump(mode="json"))
    write(output / "source-lineage.json", {
        "original_run": source.name,
        "original_package_sha256": scope.package_digest,
        "original_artifacts": source_refs,
        "retained_source_observation_ids": sorted(validated_ids),
        "held_source_observations": materialized["excluded_observations"],
        "operator_authority": "Bound one supported City briefing date to the venue-anchor reference.",
        "report_date_semantics": "Latest supported date of reporting, distinct from an interval for the count.",
        "measurement_start": "unestablished",
        "scientific_review": "pending",
    })
    app = ResearchApplication(output / "work", extraction_backend=MockReasoningBackend({}),
                              allow_unregistered_experimental=True)
    result = app.artifact_workflows.start(draft_package, task, resources, run_id=task.task_id, approval=APPROVAL)
    summary = archive_run(app, result, output)
    summary["method"] = "operator_rebinding_of_scoped_actual_model_drafts"
    summary["upstream_supporting_observations"] = len(supported)
    summary["upstream_held_observations"] = len(materialized["excluded_observations"])
    write(output / "summary.json", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_run", type=Path)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    run(options.source_run, options.output)

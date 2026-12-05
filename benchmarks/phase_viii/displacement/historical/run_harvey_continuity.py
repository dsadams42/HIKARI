"""Bind and inspect a learned historical shelter composition using supplied public evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from hikari.application.artifact_runs import ArtifactResource
from hikari.application.services import EvidenceInput, FrozenEvidenceCorpus, ResearchApplication
from hikari.backends.base import ReasoningBackend
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.artifact_composition import (
    ARTIFACT_EXTENSION, OBSERVATION_HANDOFF, ArtifactBinding, ArtifactWorkflow, validate_artifact_graph,
)
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ExecutionBudget
from hikari.initialization.artifact_formulation import ComposedFormulationResult, build_composed_candidate
from hikari.projects.loader import load_project_package, package_digest
from hikari.projects.models import ProjectPackage
from hikari.workflow.models import WorkflowState
from hikari.workflow.scientific_artifacts import ArtifactScope

HERE = Path(__file__).resolve().parent
CASE = HERE / "harvey-development-case.json"
PILOT = ExecutionApproval.EXPERIMENTAL
LOCAL_CAPABILITIES = ("information_discovery", "information_acquisition", "document_parsing")
CALLER_VARIABLES = {
    "country": "Country stated by the caller for the scoped historical source task.",
    "event": "Historical disaster event named by the caller.",
    "locality": "Locality stated by the caller for the scoped historical source task.",
    "reference_start": "Earliest reporting date requested by the caller.",
    "reference_end": "Latest reporting date requested by the caller.",
}
PUBLICATION_CAPABILITIES = {"parquet_export", "geoparquet_export", "artifact_readback"}


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_bytes())


def write_json(path: Path, value: dict[str, Any]) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")


def read_case() -> tuple[ScientificTask, tuple[EvidenceInput, ...]]:
    case = read_json(CASE)
    task = ScientificTask.model_validate(case["task"])
    evidence = tuple(EvidenceInput(
        source_uri=item["source_url"], content=item["excerpt"].encode(), media_type="text/plain",
        publisher=item["publisher"], language="en",
        metadata={"source_locator": item["locator"], "evidence_fidelity": "bounded_public_excerpt"},
    ) for item in case["sources"])
    return task, evidence


def validate_historical_graph(package: ProjectPackage) -> ArtifactWorkflow:
    graph = ArtifactWorkflow.model_validate(package.extensions[ARTIFACT_EXTENSION])
    brief = read_json(HERE / "artifact-brief.json")
    steps = {step.operation_id: step for step in graph.steps}
    registry = default_capability_registry()
    validate_artifact_graph(graph, registry, tuple(dict.fromkeys(step.capability_id for step in graph.steps)))
    deliverable_types = {
        name: registry.get(steps[bind.source].capability_id).artifact_outputs[bind.port]
        for name, bind in graph.deliverables.items()
    }
    reference_names = set(brief["inputs"])
    declared = package.extensions[OBSERVATION_HANDOFF]["reference_inputs"]
    if declared != brief["inputs"] or deliverable_types != brief["deliverables"]:
        raise ValueError("The learned graph changed the scoped historical inputs or required deliverables.")

    def root_ports(binding: ArtifactBinding) -> set[str]:
        if binding.source == "input":
            return {binding.port}
        return set().union(*(root_ports(item) for item in steps[binding.source].bindings.values()))

    population = graph.deliverables["population"]
    relationships = graph.deliverables["relationships"]
    geography = graph.deliverables["geography"]
    resolution = graph.deliverables["resolution"]
    readback = steps[graph.deliverables["readback"].source]
    if (readback.capability_id != "artifact_readback"
            or readback.bindings != {"dataset": relationships, "related_dataset": geography}):
        raise ValueError("Read back the historical relationship table together with its geometry target.")
    if steps[population.source].capability_id != "parquet_export":
        raise ValueError("Population requires a typed Parquet product.")
    if (steps[relationships.source].capability_id != "parquet_export"
            or steps[relationships.source].bindings.get("dataset")
            != ArtifactBinding(source=resolution.source, port="relationships")
            or steps[geography.source].capability_id != "geoparquet_export"
            or steps[geography.source].bindings.get("dataset")
            != ArtifactBinding(source=resolution.source, port="geography")):
        raise ValueError("Publish geography and links only from the reviewed historical resolver routes.")
    resolver = steps[resolution.source]
    if (resolver.capability_id != "geographic_reference_resolution"
            or resolver.bindings.get("reference") != ArtifactBinding(source="input", port="historical_reference")):
        raise ValueError("The historical resolver must consume only the separately qualified historical reference.")
    if "historical_reference" not in root_ports(resolution) or not root_ports(resolution) - reference_names:
        raise ValueError("The historical resolver must consume actual materialized observations.")
    if root_ports(population) & reference_names or not root_ports(population):
        raise ValueError("Populate the historical table only from scoped source observations.")
    for name, deliverable in graph.deliverables.items():
        roots = root_ports(deliverable)
        if name == "venue_profile":
            if steps[deliverable.source].capability_id != "dataset_profiling" or roots != {"current_public_venue"}:
                raise ValueError("The current public venue reference is available only to its separate profile.")
        elif "current_public_venue" in roots:
            raise ValueError("A current address point cannot determine any historical scientific artifact.")
    return graph


def bind_candidate(
    observation_package: ProjectPackage, proposal: ComposedFormulationResult,
) -> tuple[ProjectPackage, dict[str, Any]]:
    candidate = build_composed_candidate(observation_package, proposal, package_version="0.1.1")
    task, _ = read_case()
    graph = validate_historical_graph(candidate)
    if not PUBLICATION_CAPABILITIES <= {step.capability_id for step in graph.steps}:
        raise ValueError("The graph has not implemented the learner's related product export requirement.")
    existing = {variable.input_path for variable in candidate.task_variables}
    missing = task.parameters.keys() - existing
    if missing - CALLER_VARIABLES.keys():
        raise ValueError("The task includes undeclared variables outside the authorized historical scope.")
    gaps = [gap for gap in candidate.capability_gaps if gap.capability_id != "related_product_export"]
    repaired = ProjectPackage.model_validate({
        **candidate.model_dump(),
        "task_variables": [
            *(variable.model_dump() for variable in candidate.task_variables),
            *({"variable_id": "caller-" + field, "input_path": field, "description": CALLER_VARIABLES[field],
               "data_type": "string", "required": True} for field in sorted(missing)),
        ],
        "capability_gaps": gaps,
    })
    report = ProjectExecutionCompiler(default_capability_registry()).compile(
        repaired, task, approval=PILOT, externally_satisfied_capabilities=LOCAL_CAPABILITIES,
    ).report
    receipt = {
        "observation_package_sha256": package_digest(observation_package),
        "learned_graph_request_sha256": proposal.request_digest,
        "learned_composed_package_sha256": package_digest(candidate),
        "bound_composed_package_sha256": package_digest(repaired),
        "operator_declared_task_variables": sorted(missing),
        "operator_resolved_gap_aliases": {
            "related_product_export": sorted(PUBLICATION_CAPABILITIES),
        } if len(gaps) != len(candidate.capability_gaps) else {},
        "compilation": report.model_dump(mode="json"),
    }
    return repaired, receipt


def reference_resources(directory: Path) -> dict[str, ArtifactResource]:
    receipt = read_json(directory / "receipt.json")
    raw = (directory / "public-venue-geocoder.json").read_bytes()
    source = receipt["uri"]
    uri = urlsplit(source)
    digest = hashlib.sha256(raw).hexdigest()
    if (receipt["provider"] != "direct-http" or receipt["mode"] != "live" or receipt["content_hash"] != digest
            or uri.scheme != "https" or uri.netloc != "geocoding.geo.census.gov"
            or parse_qs(uri.query).get("benchmark") != ["Public_AR_Current"]):
        raise ValueError("Use the exact byte-preserved public current address benchmark receipt.")
    result = json.loads(raw)["result"]
    matches = result["addressMatches"]
    benchmark = result["input"]["benchmark"]["benchmarkName"]
    if benchmark != "Public_AR_Current" or len(matches) != 1:
        raise ValueError("The public reference must preserve the one matched current address candidate.")
    match = matches[0]
    candidate = {
        "type": "FeatureCollection", "features": [{
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [match["coordinates"]["x"], match["coordinates"]["y"]]},
            "properties": {
                "matched_address": match["matchedAddress"],
                "reference_benchmark": benchmark,
                "location_method": "public_address_range_interpolation",
                "historical_validity": "unestablished",
                "role": "current_public_venue_candidate",
                "original_response_sha256": digest,
                "original_source_uri": source,
            },
        }],
    }
    missing = {
        "type": "FeatureCollection", "features": [],
        "qualification_status": "no_authorized_historical_reference",
        "qualification_reason": "No qualified reference establishes the shelter footprint at the reporting date.",
    }
    return {
        "historical_reference": ArtifactResource(
            media_type="application/geo+json", content=json.dumps(missing, sort_keys=True).encode(),
        ),
        "current_public_venue": ArtifactResource(
            media_type="application/geo+json", content=json.dumps(candidate, sort_keys=True).encode(),
            source_uri=source, source_sha256=digest,
        ),
    }


def run_fixed_historical(
    candidate: ProjectPackage, reference_directory: Path, workspace: Path, backend: ReasoningBackend, *,
    limit: int = 8, timeout_seconds: float = 120.0, draft_directory: Path | None = None,
    fixed_case: tuple[ScientificTask, tuple[EvidenceInput, ...]] | None = None,
) -> dict[str, Any]:
    validate_historical_graph(candidate)
    task, evidence = fixed_case if fixed_case is not None else read_case()
    application = ResearchApplication(workspace, extraction_backend=backend, allow_unregistered_experimental=True)
    corpus = FrozenEvidenceCorpus.prepare(
        evidence, preparer="Phase VIII development investigator", scope=task.objective,
        declaration="Bounded Houston City Secretary public excerpt. Independent scientific and disclosure review is pending.",
    )
    application.execute_fixed_evidence(
        candidate, task, evidence, corpus=corpus, run_id=task.task_id, approval=PILOT,
        budget=ExecutionBudget(max_reasoning_calls=limit, max_tool_calls=0, max_retries=0, timeout_seconds=timeout_seconds),
        artifact_resources=reference_resources(reference_directory),
    )
    return inspect_run(workspace, draft_directory=draft_directory, run_id=task.task_id)


def inspect_run(
    workspace: Path, *, draft_directory: Path | None = None, run_id: str | None = None,
) -> dict[str, Any]:
    from pyarrow import BufferReader, parquet

    app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend({}))
    if run_id is None:
        task, _ = read_case()
        run_id = task.task_id
    run = app.workflow_store.get_run(run_id)
    scope = ArtifactScope(project_id=run.workflow.project_id, package_digest=run.workflow.package_digest,
                          task_id=run.workflow.task.task_id, run_id=run.run_id)
    service = app.artifact_workflows
    detail = service.inspect(run.run_id)
    validation = (run.operations["scientific-validation"].output or {}).get("validation_dispositions", {})
    transfer = run.operations["artifact-inputs"].output or {}
    delivered = {}
    if draft_directory is not None:
        draft_directory.mkdir(parents=True)
    for name, ref in detail["deliverables"].items():
        content = service.store.read(ref["artifact_id"], scope=scope)
        if hashlib.sha256(content).hexdigest() != ref["content_hash"]:
            raise ValueError("A draft artifact did not match its immutable reference.")
        if ref["media_type"] == "application/vnd.apache.parquet":
            table = parquet.read_table(BufferReader(content))
            delivered[name] = {"reference": ref, "draft_rows": table.num_rows, "fields": table.column_names}
            if name == "geography" and table.num_rows:
                raise ValueError("Historical geometry was staged without qualified historical evidence.")
        else:
            delivered[name] = {"reference": ref, "report": json.loads(content)}
        if draft_directory is not None:
            suffix = ".parquet" if ref["media_type"] == "application/vnd.apache.parquet" else ".json"
            name_on_disk = name + suffix
            with (draft_directory / name_on_disk).open("xb") as stream:
                stream.write(content)
            delivered[name]["draft_file"] = name_on_disk
    try:
        service.export(run.run_id, "population")
    except ValueError:
        pass
    else:
        raise ValueError("Historical data was released without the required review.")
    observations = []
    for observation in app.repository.list_observations(workflow_run_id=run.run_id):
        citations = []
        for identifier in observation.evidence_fragment_ids:
            fragment = app.repository.get_fragment(identifier)
            source = app.repository.get_artifact(fragment.artifact_id)
            citations.append({
                "fragment_id": identifier, "artifact_id": source.artifact_id,
                "source_uri": source.source_uri, "sha256": source.content_hash,
                "fragment_locator": fragment.location.model_dump(mode="json", exclude_none=True),
                "publisher_locator": source.metadata.get("source_locator"),
                **{key: source.metadata[key] for key in (
                    "publisher_pdf_sha256", "publisher_page_text_sha256", "source_page", "evidence_fidelity",
                ) if key in source.metadata},
            })
        observations.append({
            "observation": observation.model_dump(mode="json"), "evidence": citations,
            "review_status": app.review.status(observation.observation_id).value,
            "validation_disposition": validation.get(observation.observation_id),
            "validation_findings": [
                {
                    "validation_id": item.validation_id,
                    "technical_valid": item.technical_valid,
                    "disposition": item.scientific_outcome,
                    "reasons": item.details.get("scientific", {}).get("reasons", []),
                    "entity_resolution_requires_human_review": item.details.get("resolution_requires_human_review", False),
                }
                for item in app.repository.validations_for(observation.observation_id)
            ],
        })
    return {
        "task_id": run.workflow.task.task_id,
        "package_sha256": run.workflow.package_digest,
        "state": run.state.value,
        "operation_errors": {key: value.error for key, value in run.operations.items() if value.error},
        "reasoning_calls": run.reasoning_calls, "tool_calls": run.tool_calls,
        "geographic_requirement": "Historical geometry and contemporaneous evidence of an individual or group footprint.",
        "reference_treatment": "Current public venue point belongs to its own diagnostic profile.",
        "release": "blocked_pending_scientific_review" if run.state is WorkflowState.REQUIRES_HUMAN_INPUT else "blocked",
        "materialization": transfer,
        "entity_resolution": (run.operations["entity-resolution"].output or {}).get("entity_resolution", {}),
        "reference_inputs": {
            port: service.store.resolve(artifact, scope=scope).model_dump(mode="json")
            for port, artifact in transfer.get("reference_artifact_ids", {}).items()
        },
        "observations": observations,
        "deliverables": delivered,
        "review": detail["review"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    bind = subcommands.add_parser("bind", help="compile a candidate against the declared historical task")
    bind.add_argument("--source-package", required=True, type=Path)
    bind.add_argument("--proposal", required=True, type=Path)
    bind.add_argument("--candidate", required=True, type=Path)
    bind.add_argument("--receipt", required=True, type=Path)
    inspect = subcommands.add_parser("inspect", help="inspect draft lineage and review boundaries without external calls")
    inspect.add_argument("--workspace", required=True, type=Path)
    inspect.add_argument("--receipt", required=True, type=Path)
    inspect.add_argument("--run-id", help="Inspect a separate historical run in the supplied workspace.")
    inspect.add_argument("--drafts", type=Path, help="Write review-only draft products to a new directory.")
    args = parser.parse_args()
    if args.command == "bind":
        proposal = ComposedFormulationResult.model_validate_json(args.proposal.read_bytes())
        candidate, receipt = bind_candidate(load_project_package(args.source_package), proposal)
        write_json(args.receipt, receipt)
        if not receipt["compilation"]["executable"]:
            raise SystemExit("The compiled candidate has unresolved execution blockers.")
        write_json(args.candidate, candidate.model_dump(mode="json"))
    else:
        write_json(args.receipt, inspect_run(args.workspace, draft_directory=args.drafts, run_id=args.run_id))


if __name__ == "__main__":
    main()

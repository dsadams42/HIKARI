"""Run or separately score the sealed Phase V source-to-product benchmark offline."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.acquisition.models import AcquisitionBudget, RetrievalRequest, SearchRequest
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.artifact_runs import ArtifactResource
from hikari.application.services import EvidenceInput, FrozenEvidenceCorpus, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ExecutionBudget, ReasoningRequest
from hikari.initialization.artifact_formulation import (
    ArtifactFormulationRequest,
    attach_artifact_workflow,
    build_composed_candidate,
    propose_artifact_workflow,
    propose_composed_workflow,
)
from hikari.projects.models import ProjectPackage
from hikari.workflow.models import WorkflowRun
from hikari.workflow.scientific_artifacts import ArtifactScope

Workflow = Literal["related_products", "observation_collection", "fixed_input_analysis"]
APPROVAL = ExecutionApproval.EXPERIMENTAL
CASE_ID = r"^case-\d{3}$"
CODE = r"[a-z][a-z0-9-]*"
DATE = r"\d{4}-\d{2}-\d{2}"
MAP_ENTRY = re.compile(rf"Map register: ({CODE}) at (POINT \([-.\d]+ [-.\d]+\)) on ({DATE})\.")
COUNT_ENTRY = re.compile(rf"Population bulletin: subject ({CODE}), (\d+) people on ({DATE}), (.+)\.")
VENUE_ENTRY = re.compile(rf"Venue catalogue: ({CODE}) opened in (\d{{4}}), documented on ({DATE})\.")
OBJECTIVES = {
    "related_products": "Produce related mapped-site and population datasets from fictional source records.",
    "observation_collection": "Collect the documented opening year for the supplied fictional venue.",
    "fixed_input_analysis": "Calculate mean calibrated water temperature for each supplied section.",
}
OBSERVATION_CAPABILITIES = (
    "information_discovery", "information_acquisition", "document_parsing", "evidence_extraction",
    "scientific_validation",
)
OBSERVATION_STRING_FIELDS = dict.fromkeys((
    "observation_id", "entity_id", "entity_label", "attribute_id", "unit", "reference_date", "value_json",
    "evidence_json", "geographic_context_json", "temporal_context_json", "scientific_context_json",
    "derivation_json", "conflict_group", "missing_reason", "metadata_json", "review_status", "validation_status",
), "string")


class FixtureCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: Annotated[str, Field(pattern=CASE_ID)]
    workflow: Workflow
    query: str | None = Field(None, min_length=1, max_length=240)
    documents: dict[str, str] = Field(default_factory=dict, max_length=4)
    dataset_csv: str | None = Field(None, min_length=1, max_length=10_000)

    @model_validator(mode="after")
    def verify_route(self):
        if self.workflow == "fixed_input_analysis":
            if self.query or self.documents or not self.dataset_csv:
                raise ValueError("A fixed-input analysis requires only a supplied dataset.")
        elif not self.query or not self.documents or self.dataset_csv is not None:
            raise ValueError("Source workflows require a replay query and frozen documents.")
        prefix = f"https://reports.example/{self.case_id}/"
        if any(not uri.startswith(prefix) or not content or len(content) > 10_000
               for uri, content in self.documents.items()):
            raise ValueError("Use bounded documents under the case's fictional replay domain.")
        return self


class FixtureManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1]
    cases: tuple[FixtureCase, ...] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def verify_ids(self):
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise ValueError("Fixture case IDs must be unique.")
        return self


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def observation(fragment_id: str, entity: str, kind: str, attribute: str, value: str | int,
                period: str, *, unit: str = "", semantics: dict | None = None) -> dict:
    return {
        "observation_id": f"{entity}-{attribute}-{period}", "entity_id": entity, "entity_label": entity,
        "entity_type": kind, "attribute_id": attribute, "value_json": json.dumps(value), "unit": unit,
        "evidence_fragment_ids": [fragment_id], "missing_reason": "", "conflict_group": "",
        "geographic_context_json": "{}", "temporal_context_json": json.dumps({"reference_date": period}),
        "scientific_context_json": json.dumps(semantics or {}),
    }


def interpret_entry(text: str, fragment_id: str) -> dict:
    if match := MAP_ENTRY.fullmatch(text):
        entity, geometry, period = match.groups()
        date.fromisoformat(period)
        return observation(fragment_id, entity, "site", "geometry_wkt", geometry, period)
    if match := COUNT_ENTRY.fullmatch(text):
        entity, count, period, scope = match.groups()
        date.fromisoformat(period)
        if locator := re.fullmatch(rf"individual site ({CODE})", scope):
            kind = "site"
            semantics = {"scope": "individual", "claimed_locator": locator[1]}
        elif cohort := re.fullmatch(r"aggregate across (\d+) sites with no published membership", scope):
            kind = "group"
            semantics = {"scope": "aggregate", "reported_sites": int(cohort[1])}
        elif scope == "reporting area with no locator":
            kind = "area"
            semantics = {"scope": "area"}
        else:
            raise ValueError("Unknown population scope in the synthetic source grammar.")
        return observation(fragment_id, entity, kind, "population_count", int(count), period,
                           unit="person", semantics=semantics)
    if match := VENUE_ENTRY.fullmatch(text):
        entity, year, period = match.groups()
        date.fromisoformat(period)
        return observation(fragment_id, entity, "venue", "opening_year", int(year), period)
    raise ValueError("Unknown sentence in the synthetic source grammar.")


def injected_reader(request: ReasoningRequest) -> dict:
    """Read only cited sentence-level assertions. The compiled graph decides whether keys match."""
    return {"observations": [
        interpret_entry(line.strip(), fragment["fragment_id"])
        for fragment in request.context["evidence_fragments"]
        for line in fragment["content"].splitlines() if line.strip()
    ]}


def binding(source: str, port: str = "dataset") -> dict:
    return {"source": source, "port": port}


def step(operation: str, capability: str, bindings: dict, configuration: dict | None = None) -> dict:
    return {"operation_id": operation, "capability_id": capability, "bindings": bindings,
            "configuration": configuration or {}}


def lookup_policy() -> dict:
    columns = (
        ("entity_id", "site_key", "Source-stated site identifier used for lookup."),
        ("location_period", "location_period", "Source-stated map reference date used for lookup."),
        ("entity_id", "mapped_entity_id", "Identifier of the mapped candidate site."),
        ("location_period", "mapped_period", "Reference date of the mapped candidate site."),
        ("evidence_json", "location_evidence_json", "Fragment provenance of the mapped candidate site."),
    )
    return {
        "target_schema": {"fields": [
            {"field": target, "data_type": "string", "definition": definition}
            for _, target, definition in columns
        ]},
        "mappings": [{"source": source, "target": target, "scientific_basis": definition}
                     for source, target, definition in columns],
    }


def related_configuration() -> tuple[dict, dict]:
    views = {
        "locations": {"attributes": ["geometry_wkt"], "fields": {
            "location_period": "temporal_context.reference_date",
        }},
        "counts": {"attributes": ["population_count"], "fields": {
            "reporting_period": "temporal_context.reference_date",
            "scope": "scientific_context.scope",
            "claimed_locator": "scientific_context.claimed_locator",
            "reported_sites": "scientific_context.reported_sites",
        }},
    }
    inspection = {"products": {
        "dataset": {"format": "parquet", "primary_key": ["observation_id"], "relations": {
            "mapped_site": {"fields": ["mapped_entity_id", "mapped_period"], "target": "related_dataset",
                            "nullable": True},
        }},
        "related_dataset": {"format": "geoparquet", "primary_key": ["entity_id", "location_period"]},
    }}
    steps = [
        step("construct-geometry", "geographic_dataset_construction", {"dataset": binding("input", "locations")},
             {"geometry_field": "value", "geometry_encoding": "wkt", "crs": "OGC:CRS84",
              "feature_id_field": "entity_id"}),
        step("prepare-lookup", "dataset_harmonization", {"dataset": binding("input", "locations")}, lookup_policy()),
        step("resolve-locator", "dataset_integration", {
            "left": binding("input", "counts"), "right": binding("prepare-lookup"),
        }, {"operation": "left_join", "cardinality": "many_to_one",
            "left_keys": ["claimed_locator", "reporting_period"], "right_keys": ["site_key", "location_period"],
            "compatibility_basis": "The fictional publisher uses the same site code and exact reference date in both registers."}),
        step("publish-geometry", "geoparquet_export", {"dataset": binding("construct-geometry")},
             {"field_types": {**OBSERVATION_STRING_FIELDS, "feature_id": "string", "location_period": "string"}}),
        step("publish-population", "parquet_export", {"dataset": binding("resolve-locator")}, {
            "field_types": {**OBSERVATION_STRING_FIELDS, "value": "integer",
                            "scope": "string", "claimed_locator": "string", "reported_sites": "integer",
                            "reporting_period": "string", "mapped_entity_id": "string", "mapped_period": "string",
                            "location_evidence_json": "string"},
        }),
        step("readback", "artifact_readback", {
            "dataset": binding("publish-population"), "related_dataset": binding("publish-geometry"),
        }, inspection),
    ]
    return {"version": "1.0", "datasets": views}, graph({name: "scientific_dataset" for name in views}, steps, {
        "geometry": binding("publish-geometry"), "population": binding("publish-population"),
        "relationship_lineage": binding("resolve-locator", "report"), "readback": binding("readback", "report"),
    })


def graph(inputs: dict, steps: list[dict], deliverables: dict) -> dict:
    return {"version": "1.0", "inputs": inputs, "steps": steps, "deliverables": deliverables}


def configuration(workflow: Workflow) -> ProjectPackage:
    if workflow == "related_products":
        handoff, artifact = related_configuration()
        schema = {"geometry_wkt": {"type": "string"}, "population_count": {"type": "integer"}}
    elif workflow == "observation_collection":
        handoff = {"version": "1.0", "datasets": {"observations": {"attributes": ["opening_year"]}}}
        artifact = graph({"observations": "scientific_dataset"}, [
            step("publish-observations", "parquet_export", {"dataset": binding("input", "observations")}),
        ], {"observations": binding("publish-observations")})
        schema = {"opening_year": {"type": "integer"}}
    else:
        handoff = None
        artifact = graph({"measurements": "scientific_dataset"}, [
            step("aggregate-sections", "scientific_aggregation", {"dataset": binding("input", "measurements")}, {
                "operation": "mean", "group_fields": ["section"], "member_key_fields": ["sample_id"],
                "scientific_rationale": "The controlled inputs share a calibrated water temperature definition.",
                "measure": {"value_field": "reading", "quantity_field": "quantity", "quantity": "temperature",
                            "unit_field": "units", "unit": "degC", "definition_field": "definition",
                            "definition": "calibrated water temperature"},
            }),
        ], {"summary": binding("aggregate-sections", "report")})
        schema = {}
    artifact_capabilities = tuple(item["capability_id"] for item in artifact["steps"])
    capabilities = (*OBSERVATION_CAPABILITIES, *artifact_capabilities) if handoff else artifact_capabilities
    return ProjectPackage.model_validate({
        "project_id": "phase-v-" + workflow.replace("_", "-"), "package_version": "1.0.0",
        "name": "Phase V controlled scientific workflow", "objective": OBJECTIVES[workflow], "ontology": {},
        "required_capabilities": tuple(dict.fromkeys(capabilities)),
        "output_schema": {"type": "object", "properties": schema},
        "agents": [{"agent_id": "science", "purpose": "Prepare controlled scientific products.",
                    "instructions": "Use supplied fixture evidence and preserve provenance.",
                    "capabilities": ["evidence_extraction"] if handoff else list(capabilities),
                    "completion_criteria": ["Stage declared products for review."]}],
        "validation_policy": {"policy_id": "fixture-validation", "version": "1.0.0",
                              "semantic_validation_required": False} if handoff else None,
        "extensions": {"artifact_workflow": artifact, **({"observation_handoff": handoff} if handoff else {})},
    })


def inject_formulation(package: ProjectPackage) -> tuple[ProjectPackage, dict]:
    """Return the stipulated graph through the common checked formulation contract."""
    artifact = package.extensions["artifact_workflow"]
    registry = default_capability_registry()
    steps = {item["operation_id"]: item for item in artifact["steps"]}
    deliverables = {
        name: registry.get(steps[port["source"]]["capability_id"]).artifact_outputs[port["port"]]
        for name, port in artifact["deliverables"].items()
    }
    handoff = package.extensions.get("observation_handoff")
    request = ArtifactFormulationRequest(
        objective=package.objective, inputs={} if handoff else artifact["inputs"], deliverables=deliverables,
    )
    captured = []

    def respond(reasoning_request: ReasoningRequest) -> dict:
        captured.append(reasoning_request.context)
        response = {"workflow": {
            "version": artifact["version"],
            "steps": [{"operation_id": item["operation_id"], "capability_id": item["capability_id"],
                       "configuration_json": json.dumps(item["configuration"]), "depends_on": [],
                       "bindings": [{"name": name, **port} for name, port in item["bindings"].items()]}
                      for item in artifact["steps"]],
            "deliverables": [{"name": name, **port} for name, port in artifact["deliverables"].items()],
        }, "unresolved": []}
        if handoff:
            response["observation_views"] = [
                {"name": name, "attributes": dataset["attributes"],
                 "fields": [{"name": field, "path": path} for field, path in dataset.get("fields", {}).items()]}
                for name, dataset in handoff["datasets"].items()
            ]
        return response

    backend = MockReasoningBackend(respond)
    if handoff:
        artifact_capabilities = {step["capability_id"] for step in steps.values()}
        observation_package = ProjectPackage.model_validate({
            **package.model_dump(mode="json"),
            "required_capabilities": [item for item in package.required_capabilities if item not in artifact_capabilities],
            "extensions": {key: value for key, value in package.extensions.items()
                           if key not in {"artifact_workflow", "observation_handoff"}},
        })
        composed = propose_composed_workflow(observation_package, request, registry=registry, backend=backend,
                                             external_transfer_authorized=True)
        if composed.workflow is None or composed.unresolved:
            raise ValueError("Injected composition did not validate: " + " ".join(composed.unresolved))
        checked = build_composed_candidate(observation_package, composed, package_version=package.package_version)
        proposal = composed
    else:
        proposal = propose_artifact_workflow(request, registry=registry, backend=backend,
                                             external_transfer_authorized=True)
        if proposal.workflow is None or proposal.unresolved:
            raise ValueError("Injected formulation did not validate: " + " ".join(proposal.unresolved))
        checked = attach_artifact_workflow(package, proposal)
    return checked, {
        "request_digest": proposal.request_digest,
        "backend_name": proposal.backend_name,
        "backend_version": proposal.backend_version,
        "usage": proposal.usage.model_dump(mode="json") if proposal.usage else None,
        "available_inputs": captured[0]["available_inputs"],
        "formulation_route": "composed_observations" if handoff else "standalone_artifacts",
        "requested_deliverables": captured[0]["requested_deliverables"],
        "capabilities_exposed": [item["capability_id"] for item in captured[0]["artifact_capabilities"]],
        "source_documents_exposed": False,
        "demonstrations_exposed": 0,
    }


def replay_evidence(case: FixtureCase, workspace: Path) -> tuple[tuple[EvidenceInput, ...], dict]:
    if case.query is None:
        raise ValueError("Replay requires a frozen discovery query.")
    fixture = workspace / "replay.json"
    write_json(fixture, {
        "searches": {case.query: [{"uri": uri, "title": "Fictional publisher report"} for uri in case.documents]},
        "documents": {uri: {"media_type": "text/plain", "content": content}
                      for uri, content in case.documents.items()},
    })
    provider = ReplayAcquisitionProvider(fixture, cache_root=workspace / "acquisition", budget=AcquisitionBudget(
        max_requests=5, max_results=4, max_bytes=40_000,
    ))
    found = provider.search(SearchRequest(request_id="fixture-discovery", query=case.query, limit=4))
    documents = [provider.retrieve(RetrievalRequest(request_id=f"fixture-retrieval-{index}", uri=item.uri))
                 for index, item in enumerate(found.candidates, start=1)]
    return tuple(EvidenceInput(source_uri=item.uri, media_type=item.media_type, content=item.content)
                 for item in documents), {
        "mode": "replay", "searches": 1, "retrievals": len(documents),
        "requests": provider.budget.requests,
        "sources": {item.uri: item.content_hash for item in documents},
    }


def collect_drafts(app: ResearchApplication, run: WorkflowRun, destination: Path) -> tuple[dict, list, str]:
    definition = run.workflow
    scope = ArtifactScope(project_id=definition.project_id, package_digest=definition.package_digest,
                          task_id=definition.task.task_id, run_id=run.run_id)
    summary = app.artifact_workflows.inspect(run.run_id)
    if not summary["deliverables"]:
        return {}, summary["artifacts"], "no_drafts"
    destination.mkdir(parents=True, exist_ok=False)
    held = True
    deliverables = {}
    for name, ref in summary["deliverables"].items():
        try:
            app.artifact_workflows.export(run.run_id, name)
        except ValueError:
            pass
        else:
            held = False
        suffix = "parquet" if ref["media_type"] == "application/vnd.apache.parquet" else "json"
        (destination / f"{name}.{suffix}").write_bytes(app.artifact_workflows.store.read(ref["artifact_id"], scope=scope))
        deliverables[name] = ref
    return deliverables, summary["artifacts"], "held" if held else "released"


def run_case(case: FixtureCase, package: ProjectPackage, destination: Path) -> dict:
    app = ResearchApplication(destination / "workspaces" / case.case_id,
                              extraction_backend=MockReasoningBackend(injected_reader),
                              allow_unregistered_experimental=True)
    task = ScientificTask(task_id=case.case_id, objective=OBJECTIVES[case.workflow], parameters={})
    budget = ExecutionBudget(max_reasoning_calls=1, max_tool_calls=0, max_retries=0)
    if case.workflow == "fixed_input_analysis":
        acquired = {"mode": "supplied_artifact", "searches": 0, "retrievals": 0, "requests": 0, "sources": {}}
        corpus_digest, fragment_sources = None, {}
        report = ProjectExecutionCompiler(default_capability_registry()).compile(
            package, task, approval=APPROVAL, budget=budget,
        ).report
        if case.dataset_csv is None:
            raise ValueError("A fixed-input analysis requires a supplied dataset.")
        run = app.artifact_workflows.start(package, task, {
            "measurements": ArtifactResource(content=case.dataset_csv.encode(), media_type="text/csv"),
        }, run_id=case.case_id, approval=APPROVAL, budget=budget)
    else:
        evidence, acquired = replay_evidence(case, app.workspace)
        corpus = FrozenEvidenceCorpus.prepare(
            evidence, preparer="controlled synthetic fixture", scope=case.workflow,
            declaration="Use only the ordered offline publisher reports sealed by the task manifest.",
        )
        executed = app.execute_fixed_evidence(package, task, evidence, corpus=corpus, run_id=case.case_id,
                                              approval=APPROVAL, budget=budget)
        run, report, corpus_digest = executed.workflow, executed.compilation.report, corpus.corpus_digest
        fragment_sources = {
            identifier: app.repository.get_artifact(app.repository.get_fragment(identifier).artifact_id).source_uri
            for identifier in executed.fragment_ids
        }
    deliverables, artifacts, release_gate = collect_drafts(app, run, destination / "drafts" / case.case_id)
    return {
        "case_id": case.case_id, "workflow": case.workflow, "package_digest": run.workflow.package_digest,
        "compilation": report.model_dump(mode="json"), "state": run.state.value,
        "corpus_digest": corpus_digest, "reasoning_calls": run.reasoning_calls, "tool_calls": run.tool_calls,
        "acquisition": acquired, "fragment_sources": fragment_sources, "release_gate": release_gate,
        "deliverables": deliverables, "artifacts": artifacts,
        "operations": [{**operation.model_dump(mode="json"), "state": run.operations[operation.operation_id].state.value,
                        "error": run.operations[operation.operation_id].error}
                       for operation in run.workflow.operations],
    }


def run_tasks(manifest: Path, destination: Path, *, inject: bool = False) -> None:
    content = manifest.read_bytes()
    if len(content) > 256_000:
        raise ValueError("The task manifest exceeds its byte budget.")
    fixture = FixtureManifest.model_validate_json(content)
    destination.mkdir(parents=True, exist_ok=False)
    packages = {workflow: configuration(workflow) for workflow in dict.fromkeys(item.workflow for item in fixture.cases)}
    formulation = {}
    if inject:
        for workflow, package in packages.items():
            packages[workflow], formulation[workflow] = inject_formulation(package)
    for workflow, package in packages.items():
        write_json(destination / f"package-{workflow}.json", package.model_dump(mode="json"))
    write_json(destination / "result.json", {
        "version": 1, "synthetic": True, "task_manifest_sha256": hashlib.sha256(content).hexdigest(),
        "configuration_origin": "injected_formulation" if inject else "manually_constructed",
        "formulation": formulation, "runtime_reader": "deterministic_injected_mock",
        "live_model_calls": 0, "demonstration_driven_induction": False,
        "cases": [run_case(case, packages[case.workflow], destination) for case in fixture.cases],
    })


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Run frozen cases without loading evaluator references.")
    run.add_argument("tasks", type=Path)
    run.add_argument("workspace", type=Path)
    run.add_argument("--inject-formulation", action="store_true",
                     help="Pass the stipulated graphs through the common checked formulation interface.")
    score = commands.add_parser("score", help="Read evaluator-held references and score draft outputs.")
    score.add_argument("references", type=Path)
    score.add_argument("results", type=Path)
    arguments = parser.parse_args()
    try:
        if arguments.command == "run":
            run_tasks(arguments.tasks, arguments.workspace, inject=arguments.inject_formulation)
            return 0
        from score_phase_v_source_benchmark import score_outputs

        report = score_outputs(arguments.references, arguments.results)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(report["passed"] != report["total"])


if __name__ == "__main__":
    raise SystemExit(main())

"""Repeat the archived Phase VII Census interpretation inside a composed draft graph."""

from __future__ import annotations

import argparse
import json
from copy import deepcopy
from pathlib import Path

from hikari.application.artifact_runs import ArtifactResource
from hikari.application.services import EvidenceInput, FrozenEvidenceCorpus, ResearchApplication
from hikari.backends.base import ReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import ExecutionBudget, ReasoningRequest, ReasoningResult
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage
from hikari.workflow.models import WorkflowRun, WorkflowState
from hikari.workflow.scientific_artifacts import ArtifactScope


BENCHMARKS = Path(__file__).resolve().parents[2]
PHASE_VII = BENCHMARKS / "phase_vii" / "displacement"
REFERENCE_SPEC = BENCHMARKS / "phase_viii" / "geography" / "census-reference-spec.json"


def read_json(path: Path):
    return json.loads(path.read_bytes())


class CensusReplay(ReasoningBackend):
    """Use the original model decisions only for the archived observations and fragments."""

    def __init__(self, archive: Path) -> None:
        self.responses = {}
        self.fragment_ids: dict[str, str] = {}
        self.used: list[str] = []
        for path in sorted(archive.glob("*-request.json")):
            request = ReasoningRequest.model_validate_json(path.read_bytes())
            response = path.with_name(path.name.replace("-request.", "-response."))
            self.responses[request.request_id] = (request, ReasoningResult.model_validate_json(response.read_bytes()))
        if len(self.responses) != 5:
            raise ValueError("This benchmark requires the five archived reasoning request/response pairs.")

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        if request.request_id not in self.responses:
            raise ValueError(f"The benchmark has no archived decision for {request.request_id}.")
        archived, response = self.responses[request.request_id]
        current_fragments = request.context["evidence_fragments"]
        old_fragments = archived.context["evidence_fragments"]
        for new, old in zip(current_fragments, old_fragments, strict=True):
            fingerprint = ("content", "extraction_method", "location")
            if any(new[key] != old[key] for key in fingerprint):
                raise ValueError("The replay request differs from the archived evidence.")
            old_id, new_id = old["fragment_id"], new["fragment_id"]
            if self.fragment_ids.setdefault(old_id, new_id) != new_id:
                raise ValueError("The replay request changed the bound evidence fragment.")
        output = deepcopy(response.structured_output)
        self.used.append(request.request_id)
        if "observation" in request.context:
            observation = deepcopy(archived.context["observation"])
            observation["evidence_fragment_ids"] = [
                self.fragment_ids[identifier] for identifier in observation["evidence_fragment_ids"]
            ]
            # Review responses apply only to the same complete scientific observation.
            if observation != request.context["observation"]:
                raise ValueError("The replay request refers to a different scientific observation.")
        else:
            if request.context["task"] != archived.context["task"]:
                raise ValueError("The replay request refers to a different scientific task.")
            for observation in output["observations"]:
                observation["evidence_fragment_ids"] = [
                    self.fragment_ids[identifier] for identifier in observation["evidence_fragment_ids"]
                ]
        return response.model_copy(update={"structured_output": output})


def binding(source: str, port: str) -> dict[str, str]:
    return {"source": source, "port": port}


def candidate(source_package: ProjectPackage, *, prepare_reference: bool) -> ProjectPackage:
    graph = read_json(PHASE_VII / "frozen-geographic-candidate.json")["extensions"]["artifact_workflow"]
    fields = (
        "population_count", "standard_error", "state_name", "state_postal_code", "measure_kind",
        "population_definition", "reporting_scope", "reference_start", "reference_end", "count_recall",
    )
    reference_inputs = (
        {"reference_sample": "scientific_dataset", "reference_acquisition": "dataset_access_report"}
        if prepare_reference else {"reference_geography": "geographic_dataset"}
    )
    graph["inputs"] = {"observations": "scientific_dataset", **reference_inputs}
    graph["steps"].insert(0, {
        "operation_id": "assemble_source_records", "capability_id": "scientific_record_assembly",
        "configuration": {
            "entity_key": "entity_id", "group_keys": ["survey_window_start", "survey_window_end"],
            "fields": {
                field: {"attributes": [field], **({"unit": "person"} if field in fields[:2] else {})}
                for field in fields
            },
        },
        "bindings": {"observations": binding("input", "observations")},
    })
    resolver, publication = graph["steps"][1:3]
    resolver["bindings"]["observations"] = binding("assemble_source_records", "dataset")
    resolver["configuration"].update(
        observation_grain_field="reporting_scope", expected_grain="state_survey_reporting_area", scope_fields={},
    )
    publication["bindings"]["dataset"] = binding("assemble_source_records", "dataset")
    for step in graph["steps"]:
        if step["operation_id"] == "export_geography":
            step["configuration"]["field_types"] = {
                "reference_id": "string", "reference_vintage": "string", "geographic_grain": "string",
                "reference_name": "string", "feature_id": "string",
            }
        if step["operation_id"] == "export_relationships":
            step["configuration"]["field_types"] = {"observation_id": "string", "reference_id": "string"}
    graph["deliverables"]["assembly"] = binding("assemble_source_records", "report")
    if prepare_reference:
        graph["steps"].insert(0, {
            "operation_id": "prepare_reference", "capability_id": "geographic_reference_preparation",
            "configuration": read_json(REFERENCE_SPEC)["preparation"],
            "bindings": {"sample": binding("input", "reference_sample"),
                         "acquisition": binding("input", "reference_acquisition")},
        })
        graph["deliverables"]["reference_preparation"] = binding("prepare_reference", "report")
        resolver["bindings"]["reference"] = binding("prepare_reference", "geography")
        resolver["configuration"]["reference_basis"] = (
            "The Phase VIII public Census TIGERweb generalized 2024 state register was acquired and qualified "
            "for coarse Census state survey reporting support. Use its STUSAB key on the U.S. state layer."
        )
    return ProjectPackage.model_validate({
        **source_package.model_dump(),
        "package_version": "0.1.1",
        "required_capabilities": list(dict.fromkeys((
            *source_package.required_capabilities, *(step["capability_id"] for step in graph["steps"]),
        ))),
        "extensions": {
            **source_package.extensions,
            "artifact_workflow": graph,
            "observation_handoff": {
                "version": "1.0", "reference_inputs": reference_inputs,
                "datasets": {"observations": {
                    "attributes": fields,
                    "fields": {
                        "survey_window_start": "temporal_context.reference_start",
                        "survey_window_end": "temporal_context.reference_end",
                    },
                }},
            },
        },
    })


def run_benchmark(
    archive: Path, workspace: Path, references: dict[str, ArtifactResource],
) -> dict:
    original = WorkflowRun.model_validate_json((archive / "run.json").read_bytes())
    case = read_json(PHASE_VII / "development" / "census-hps-cycle09.json")
    resources = read_json(archive / "work" / "runs" / original.run_id / "resources.json")
    source_package = ProjectPackage.model_validate(resources["package"])
    if package_digest(source_package) != original.workflow.package_digest:
        raise ValueError("Archived package content does not match the original run.")
    corpus = FrozenEvidenceCorpus.model_validate_json((archive / "frozen-corpus.json").read_bytes())
    evidence = tuple(EvidenceInput(
        source_uri=source["source_url"], content=source["excerpt"].encode(), media_type="text/plain",
        publisher=source["publisher"], language="en",
        metadata={"source_locator": source["locator"], "evidence_fidelity": "bounded_public_excerpt"},
    ) for source in case["sources"])
    corpus.verify(evidence)
    for item, fingerprint in zip(evidence, corpus.sources, strict=True):
        archived = archive / "work" / "artifacts" / "objects" / fingerprint.content_hash[:2] / (fingerprint.content_hash + ".bin")
        if archived.read_bytes() != item.content:
            raise ValueError("The frozen public excerpt does not match the source run's preserved bytes.")
    preparation = "reference_sample" in references
    package = candidate(source_package, prepare_reference=preparation)
    backend = CensusReplay(archive)
    app = ResearchApplication(workspace, extraction_backend=backend, allow_unregistered_experimental=True)
    task = ScientificTask.model_validate(case["task"])
    result = app.execute_fixed_evidence(
        package, task, evidence, corpus=corpus, run_id=original.run_id, approval=ExecutionApproval.EXPERIMENTAL,
        budget=ExecutionBudget(max_reasoning_calls=5, max_tool_calls=0, max_retries=0),
        artifact_resources=references, max_operations=2,
    )
    if result.workflow.state is not WorkflowState.PARTIALLY_COMPLETED:
        raise ValueError(f"Expected resumable checkpoint, got {result.workflow.state}.")
    app = ResearchApplication(workspace, extraction_backend=backend, allow_unregistered_experimental=True)
    run = app.resume(original.run_id)
    if run.state is not WorkflowState.REQUIRES_HUMAN_INPUT:
        raise ValueError(f"Expected artifact review, got {run.state}: {run.error}")
    if set(backend.used) != set(backend.responses) or len(backend.used) != 5:
        raise ValueError("The replay did not use exactly the five archived decisions.")
    service = app.artifact_workflows
    detail = service.inspect(run.run_id)
    scope = ArtifactScope(project_id=package.project_id, package_digest=run.workflow.package_digest,
                          task_id=task.task_id, run_id=run.run_id)
    original_observations = original.operations["scientific-validation"].output["validation_dispositions"]
    observations = run.operations["scientific-validation"].output["validation_dispositions"]
    if observations != original_observations:
        raise ValueError("The replay changed observation identities or scientific dispositions.")
    transfer = run.operations["artifact-inputs"].output
    staged = json.loads(service.store.read(transfer["artifacts"]["observations"], scope=scope))
    reference_id = (
        run.operations["prepare_reference"].output["artifacts"]["geography"]
        if preparation else transfer["artifacts"]["reference_geography"]
    )
    reference_ref = service.store.resolve(reference_id, scope=scope)
    resolver_report = detail["deliverables"]["resolution_report"]
    if reference_id not in resolver_report["input_ids"]:
        raise ValueError("Geographic resolution did not consume the bound reference.")
    reference_refs = {
        key: service.store.resolve(value, scope=scope).model_dump(mode="json")
        for key, value in transfer["reference_artifact_ids"].items()
    }
    if preparation and set(reference_ref.input_ids) != {ref["artifact_id"] for ref in reference_refs.values()}:
        raise ValueError("The prepared reference lost its acquisition lineage.")
    if {row["observation_id"] for row in staged} != {
        identifier for identifier, disposition in observations.items() if disposition == "supported_draft"
    }:
        raise ValueError("The materialized view differs from the original supported observations.")
    artifacts = {
        name: json.loads(service.store.read(detail["deliverables"][name]["artifact_id"], scope=scope))
        for name in ("assembly", "resolution_report", "readback", *(("reference_preparation",) if preparation else ()))
    }
    if artifacts["readback"]["valid"] is not True or artifacts["resolution_report"]["emitted_feature_count"]:
        raise ValueError("The composition must preserve validated empty scientific products pending review.")
    try:
        service.export(run.run_id, "population")
    except ValueError:
        pass
    else:
        raise ValueError("The replay product was exported without scientific review.")
    return {
        "experiment": "archived_phase_vii_reasoning_replay_through_composed_phase_viii_runtime",
        "original_run_id": original.run_id,
        "original_package_sha256": original.workflow.package_digest,
        "composed_package_sha256": run.workflow.package_digest,
        "frozen_corpus_sha256": corpus.corpus_digest,
        "external_reasoning_calls": 0,
        "replayed_reasoning_calls": len(backend.used),
        "original_observation_identities_and_dispositions_verified": len(observations),
        "replay_fragment_ids": backend.fragment_ids,
        "retained_source_lineage": [
            {"observation_id": row["observation_id"], "entity_id": row["entity_id"], "review_status": row["review_status"],
             "attribute": row["attribute_id"], "evidence": json.loads(row["evidence_json"])}
            for row in staged
        ],
        "excluded_observations": transfer["excluded_observations"],
        "reference": reference_ref.model_dump(mode="json"),
        "reference_inputs": reference_refs,
        "reference_preparation": artifacts.get("reference_preparation"),
        "deliverables": detail["deliverables"],
        "artifact_states": {key: value.state.value for key, value in run.operations.items()},
        "assembly": artifacts["assembly"],
        "resolution": artifacts["resolution_report"],
        "readback": artifacts["readback"],
        "release": "blocked_pending_scientific_review",
        "state": run.state.value,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path, help="Phase VII prospective-interpretation directory.")
    parser.add_argument("--workspace", required=True, type=Path, help="Fresh experimental workspace.")
    parser.add_argument("--output", required=True, type=Path, help="Write the replay receipt without replacing a file.")
    parser.add_argument("--acquired-reference", type=Path,
                        help="Directory containing the exact raw_source.geojson and its acquisition.json receipt.")
    args = parser.parse_args()
    if args.acquired_reference:
        access_path = args.acquired_reference / "acquisition.json"
        access = read_json(access_path)
        if access["source_uri"] != read_json(REFERENCE_SPEC)["approved_endpoint"]:
            raise ValueError("The acquisition receipt is outside the declared public reference source.")
        references = {
            "reference_sample": ArtifactResource(
                content=(args.acquired_reference / "raw_source.geojson").read_bytes(), media_type="application/geo+json",
                source_uri=access["source_uri"], source_sha256=access["sample_sha256"],
            ),
            "reference_acquisition": ArtifactResource(content=access_path.read_bytes(), media_type="application/json"),
        }
    else:
        source = read_json(PHASE_VII / "source-fingerprints.json")["states2024.zip"]
        references = {"reference_geography": ArtifactResource(
            content=(PHASE_VII / "development" / "census-2024-states.geojson").read_bytes(),
            media_type="application/geo+json", source_uri=source["url"], source_sha256=source["sha256"],
        )}
    receipt = run_benchmark(args.archive, args.workspace, references)
    with args.output.open("x") as output:
        json.dump(receipt, output, indent=2, sort_keys=True)
        output.write("\n")


if __name__ == "__main__":
    main()

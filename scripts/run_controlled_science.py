"""Execute and score a controlled synthetic science benchmark entirely offline."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from pathlib import Path

from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import (
    EvidenceInput,
    FrozenEvidenceCorpus,
    ResearchApplication,
)
from hikari.backends.mock import MockReasoningBackend
from hikari.collection.models import CollectionBudget
from hikari.collection.service import CollectionCoordinator
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import ExecutionBudget, ReasoningRequest
from hikari.discovery.service import DiscoveryObjective
from hikari.projects.loader import load_project_package, package_digest
from hikari.projects.models import ProjectPackage

PARTITIONS = ("induction", "development", "counterexample", "configuration_validation", "evaluation")
IDENTIFIER = re.compile(r"[a-z][a-z0-9-]{0,63}")
PROTOCOLS = {
    "replay": ("rate", ("cases", "eligible"), "ratio", None,
               "Produce the documented survey rate for the requested entity and compatible reporting period."),
    "local": ("generation", ("capacity", "duration"), "multiply", "kilowatt_hour",
              "Calculate energy potential from the supplied capacity and duration for the same installation and period."),
}
APPROVAL = ExecutionApproval.EXPERIMENTAL


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def published_measurements(request: ReasoningRequest) -> dict:
    """Translate the fixture's six-column report grammar into candidate observations."""
    observations = []
    for fragment in request.context["evidence_fragments"]:
        for line in fragment["content"].splitlines():
            entity, field, value, unit, scope, period = line.split()
            observations.append({
                "observation_id": f"reported-{len(observations)}",
                "entity_id": entity,
                "entity_type": "fixture",
                "entity_label": entity,
                "attribute_id": field,
                "value_json": value,
                "unit": "" if unit == "-" else unit,
                "evidence_fragment_ids": [fragment["fragment_id"]],
                "missing_reason": "",
                "conflict_group": "",
                "geographic_context_json": "{}",
                "scientific_context_json": json.dumps({"scope": scope}),
                "temporal_context_json": json.dumps({"period": period}),
            })
    return {"observations": observations}


def method_for(case: dict, candidate: ProjectPackage | None = None) -> ProjectPackage:
    attribute, operands, operator, unit, objective = PROTOCOLS[case["route"]]
    coverage = {
        "required_entities": [case["entity"]],
        "required_attributes": [attribute],
        "derivation_components": {} if case.get("method") == "published" else {attribute: list(operands)},
    }
    if candidate is not None:
        return ProjectPackage.model_validate({
            **candidate.model_dump(mode="json"), "coverage_objective": coverage,
        })
    capabilities = [
        "evidence_extraction", "deterministic_transformation", "evidence_synthesis",
        "scientific_validation", "coverage_assessment",
    ]
    return ProjectPackage.model_validate({
        "project_id": f"controlled-science-{case['route']}",
        "package_version": "1.0.0",
        "name": "Controlled synthetic science",
        "objective": objective,
        "ontology": {},
        "required_capabilities": capabilities,
        "output_schema": {"type": "object", "properties": {
            field: {"type": "number"} for field in (*operands, attribute)
        }},
        "agents": [{
            "agent_id": "extractor", "purpose": "Read reported quantities.",
            "instructions": "Use the supplied evidence and preserve its context.",
            "capabilities": ["evidence_extraction"], "completion_criteria": ["Cite reported quantities."],
        }],
        "declarative_rules": [{
            "rule_id": "compute-target", "version": "1.0.0", "operator": operator,
            "input_attribute_ids": operands, "output_attribute_id": attribute, "output_unit": unit,
            "applicability": {"matching_fields": ["scientific_context.scope", "temporal_context.period"]},
        }],
        "coverage_objective": coverage,
        "validation_policy": {
            "policy_id": "controlled-science-policy", "version": "1.0.0",
            "semantic_validation_required": False,
        },
    })


def replay_case(case: dict, package: ProjectPackage, task: ScientificTask, app: ResearchApplication,
                workspace: Path) -> dict:
    uri_prefix = f"https://reports.example/{case['case_id']}"
    search, documents = {}, {}
    entity = case["entity"]
    queries = (
        ("survey official report",),
        (f"survey eligible {entity} official report", f"survey cases {entity} eligible official report"),
    )
    for index, report in enumerate(case["reports"]):
        uri = f"{uri_prefix}/{index + 1}"
        for query in queries[index]:
            search[query] = [{"uri": uri, "title": f"Survey report {index + 1}"}]
        documents[uri] = {"media_type": "text/plain", "content": report}
    replay_path = workspace / "replay.json"
    write_json(replay_path, {"searches": search, "documents": documents})
    provider = ReplayAcquisitionProvider(
        replay_path, cache_root=workspace / "cache",
        budget=AcquisitionBudget(max_requests=6, max_results=6, max_bytes=20_000),
    )
    run = CollectionCoordinator(app).start(
        package, task, provider=provider, collection_id=case["case_id"], approval=APPROVAL,
        objective=DiscoveryObjective(scientific_need=task.objective, terminology=("survey",)),
        budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=3,
                                max_reasoning_calls=2, max_tool_calls=0, max_acquisition_requests=6),
    )
    working_state = run.rounds[-1].working_state if run.rounds else None
    return {
        "state": run.state.value,
        "stop_reason": run.stop_reason,
        "round_count": len(run.rounds),
        "queries": [list(round.queries) for round in run.rounds],
        "coverage_satisfied": bool(run.rounds and run.rounds[-1].coverage_report.satisfied),
        "acquisition_requests": run.acquisition_requests,
        "reasoning_calls": run.reasoning_calls,
        "abstentions": working_state.rule_abstentions if working_state else [],
    }


def local_case(case: dict, package: ProjectPackage, task: ScientificTask, app: ResearchApplication) -> dict:
    evidence = tuple(
        EvidenceInput(source_uri=f"synthetic://reports/{case['case_id']}/{index}",
                      media_type="text/plain", content=report.encode())
        for index, report in enumerate(case["reports"], 1)
    )
    frozen = FrozenEvidenceCorpus.prepare(
        evidence, preparer="controlled science fixture", scope="fixed-input synthetic analytical task",
        declaration="Replayable fixture reports contain the stipulated measurement inputs.",
    )
    result = app.execute_local(
        package, task, evidence, run_id=case["case_id"], approval=APPROVAL, frozen_corpus=frozen,
        budget=ExecutionBudget(max_reasoning_calls=2, max_tool_calls=0),
    )
    coverage = result.workflow.operations["coverage-assessment"].output
    transformation = result.workflow.operations["deterministic-transformation"].output
    return {
        "state": result.workflow.state.value,
        "round_count": 1,
        "coverage_satisfied": bool(coverage and coverage["coverage_report"]["satisfied"]),
        "operation_failures": {operation_id: progress.error
                               for operation_id, progress in result.workflow.operations.items()
                               if progress.state.value.endswith("failure")},
        "acquisition_requests": 0,
        "reasoning_calls": result.workflow.reasoning_calls,
        "corpus_sha256": frozen.corpus_digest,
        "compilation_status": result.compilation.report.model_dump(mode="json"),
        "abstentions": transformation.get("rule_abstentions", []) if transformation else [],
    }


def execute_case(case: dict, workspace: Path, candidate: ProjectPackage | None) -> dict:
    workspace.mkdir()
    attribute, _, _, _, objective = PROTOCOLS[case["route"]]
    if case.get("method") == "published":
        objective = "Extract the survey rate directly as published in its report."
    task = ScientificTask(task_id=case["case_id"], objective=f"{objective} Entity {case['entity']}.",
                          parameters={})
    package = method_for(case, candidate)
    app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(published_measurements),
                              allow_unregistered_experimental=True)
    if case["route"] == "replay":
        execution = replay_case(case, package, task, app, workspace)
    else:
        execution = local_case(case, package, task, app)
    targets = [item for item in app.observations()
               if item.attribute_id == attribute and item.entity_id == case["entity"]
               and item.value is not None]
    return {
        **execution, "case_id": case["case_id"], "partition": case["partition"], "route": case["route"],
        "package_sha256": package_digest(package),
        "values": [item.value for item in targets], "units": [item.unit for item in targets],
        "evidence_fragment_counts": [len(item.evidence_fragment_ids) for item in targets],
        "derivations": sum(bool(app.repository.derivation_for_output(item.observation_id)) for item in targets),
    }


def unique_tasks(rows: list[dict]) -> dict[str, dict]:
    indexed = {row["case_id"]: row for row in rows}
    if len(indexed) != len(rows) or any(not IDENTIFIER.fullmatch(key) for key in indexed):
        raise ValueError("case IDs must be unique and portable")
    return indexed


def run_tasks(manifest_path: Path, destination: Path, partition: str | None = None,
              replay_package: ProjectPackage | None = None,
              local_package: ProjectPackage | None = None) -> None:
    manifest = manifest_path.read_bytes()
    tasks = json.loads(manifest)
    if tasks["schema_version"] != 1 or tasks["synthetic"] is not True:
        raise ValueError("this runner requires versioned synthetic tasks")
    cases = list(unique_tasks(tasks["tasks"]).values())
    for case in cases:
        route = case["route"]
        limit = 2 if route == "replay" else 8
        if (case["partition"] not in PARTITIONS or route not in PROTOCOLS
                or not IDENTIFIER.fullmatch(case["entity"]) or not 1 <= len(case["reports"]) <= limit):
            raise ValueError(f"invalid task: {case['case_id']}")
    selected = [case for case in cases if partition is None or case["partition"] == partition]
    if not selected:
        raise ValueError("no cases in this partition")
    destination.mkdir(parents=True)
    candidates = {"replay": replay_package, "local": local_package}
    outcomes = [execute_case(case, destination / case["case_id"], candidates[case["route"]])
                for case in selected]
    write_json(destination / "result.json", {
        "schema_version": 1, "synthetic": True, "partition": partition,
        "task_manifest_sha256": hashlib.sha256(manifest).hexdigest(),
        "extraction": "injected_deterministic_fixture_reader",
        "workflow_source_by_route": {route: "candidate" if package else "stipulated_reference_method"
                                     for route, package in candidates.items()},
        "cases": outcomes,
    })


def score_outcomes(reference_path: Path, result_path: Path) -> dict:
    references = json.loads(reference_path.read_bytes())
    result = json.loads(result_path.read_bytes())
    if references["schema_version"] != 1 or result["schema_version"] != 1:
        raise ValueError("unsupported benchmark result or reference schema")
    if references["task_manifest_sha256"] != result["task_manifest_sha256"]:
        raise ValueError("result does not match the sealed task manifest digest")
    partition = result["partition"]
    expected = unique_tasks([item for item in references["cases"]
                             if partition is None or item["partition"] == partition])
    cases = unique_tasks(result["cases"])
    if not expected or cases.keys() != expected.keys():
        raise ValueError("result case roster does not match the evaluator reference roster")
    scores = []
    for case_id, target in expected.items():
        case = cases[case_id]
        permitted = target["acceptable_results"]
        values = case["values"]
        correct_value = (not values if not permitted else (
            len(values) == len(case["units"]) == 1
            and isinstance(values[0], (int, float)) and not isinstance(values[0], bool)
            and any(math.isclose(values[0], choice["value"], rel_tol=0, abs_tol=1e-9)
                    and case["units"][0] == choice["unit"] for choice in permitted)
        ))
        checks = {key: case.get(key) == value for key, value in target["required_behavior"].items()}
        evidence_counts = case["evidence_fragment_counts"]
        checks.update(value_and_unit=correct_value,
                      evidence=len(evidence_counts) == len(values) and all(count > 0 for count in evidence_counts),
                      execution_succeeded=not case.get("operation_failures") and case["state"] != "failed")
        scores.append({"case_id": case_id, "partition": target["partition"], "checks": checks,
                       "passed": all(checks.values())})
    return {"synthetic": True, "passed": sum(1 for case in scores if case["passed"]),
            "total": len(scores), "cases": scores}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("tasks", type=Path)
    run.add_argument("workspace", type=Path)
    run.add_argument("--partition", choices=PARTITIONS)
    run.add_argument("--replay-package", type=Path)
    run.add_argument("--local-package", type=Path)
    score = commands.add_parser("score")
    score.add_argument("references", type=Path)
    score.add_argument("results", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "run":
            run_tasks(args.tasks, args.workspace, args.partition,
                      load_project_package(args.replay_package) if args.replay_package else None,
                      load_project_package(args.local_package) if args.local_package else None)
            return 0
        report = score_outcomes(args.references, args.results)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

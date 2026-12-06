"""Run matched HIKARI OASIS initializations and source-free scientific cells."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.initialization.formulation import FormulationError, FormulationRepairContext, ProjectFormulationService
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest
from hikari.projects.loader import load_project_package, package_digest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "formal_evaluation_readiness"))
sys.path.insert(0, str(REPO / "scripts"))
from verification import ReceiptedBackend, digest, historical_material, read, write

from run_phase_vii_collection import run

APPROVAL = ExecutionApproval.EXPERIMENTAL
EXTERNAL = ("information_discovery", "information_acquisition", "document_parsing")


@dataclass
class QualificationArgs:
    candidate: Path
    task: Path
    objective: Path
    output: Path
    model: str
    max_calls: int
    max_rounds: int
    max_requests: int
    max_results: int
    max_bytes: int
    row_quota: int
    replay_corpus: Path | None = None
    authorize_public_web: bool = False
    authorize_public_web_with_publisher_bytes: bool = True
    authorize_reviewed_transfer: bool = True
    table_as_search: bool = True


def initialize(arm: str, replicate: int, root: Path, freeze: dict, masked: Path | None) -> None:
    folder = root / f"{arm}-{replicate}"
    if folder.exists():
        if (folder / "decision.json").is_file():
            return
        raise FileExistsError("An incomplete attempt already exists. Preserve and classify it separately.")
    folder.mkdir(parents=True)
    frozen = freeze["oasis_authority"]
    material = ()
    if arm == "T2":
        if masked is None:
            write(folder / "decision.json", {"state": "unavailable_supervision", "attempts": []})
            return
        material = historical_material(masked, folder)
    request = ProjectInitializationRequest(
        project_id="formal-facility-evidence", project_name="Facility population evidence",
        mode=OnboardingMode.OBJECTIVE_DRIVEN, objective=frozen["objective"],
        intended_downstream_use=frozen["intended_use"],
    )
    brief = {"intent": {"output_design": frozen["output_design"]},
             "scientific_requirements": frozen,
             "feasibility": {"proposal": {"evidence_mode": "live"}}}
    registry = default_capability_registry()
    compiler = ProjectExecutionCompiler(registry)
    attempts = []
    repair = None
    for number in (1, 2):
        stage = folder / f"attempt-{number}"
        backend = ReceiptedBackend(stage, 1, model=freeze["model"])
        try:
            result = ProjectFormulationService(backend, registry).formulate(
                request, supporting_materials=material, scientific_task_brief=brief,
                technical_repair=repair, output_directory=stage,
            )
        except FormulationError as exc:
            repair = exc.technical_repair
            attempts.append({"attempt": number, "state": "rejected" if repair else "backend_failure",
                             "error": str(exc)})
        else:
            package = result.package
            compile_result = compiler.compile(
                package, ScientificTask(task_id="fixed-initialization-interface", objective=frozen["objective"], parameters={}),
                approval=APPROVAL, externally_satisfied_capabilities=EXTERNAL,
            )
            write(stage / "compilation.json", compile_result.report.model_dump(mode="json"))
            if compile_result.workflow is not None:
                write(folder / "package.json", package.model_dump(mode="json"))
                attempts.append({"attempt": number, "state": "compiled", "package_digest": package_digest(package)})
                write(folder / "decision.json", {"state": "compiled", "attempts": attempts,
                     "package_digest": package_digest(package), "capabilities": package.required_capabilities,
                     "exposed_episodes": len(material), "coverage_available": package.coverage_objective is not None})
                return
            repair = FormulationRepairContext.from_compilation(result, compile_result.report)
            attempts.append({"attempt": number, "state": "compilation_rejected"})
        if repair is None:
            break
        write(stage / "repair-context.json", repair.model_dump(mode="json"))
    write(folder / "decision.json", {"state": "failed", "attempts": attempts, "exposed_episodes": len(material)})


def cell(row: dict, arm: str, replicate: int, root: Path, init: Path, freeze: dict) -> dict:
    original = init / f"{arm}-{replicate}"
    caseout = root / row["task"]["task_id"] / arm
    endpoint = caseout / "status.json"
    if endpoint.is_file():
        return read(endpoint)
    if caseout.exists():
        record = {"state": "interrupted", "case": row["task"]["task_id"], "arm": arm, "replicate": replicate}
        write(endpoint, record)
        return record
    caseout.mkdir(parents=True)
    decision = read(original / "decision.json")
    record = {"case": row["task"]["task_id"], "arm": arm, "replicate": replicate,
              "package_digest": decision.get("package_digest")}
    if decision["state"] != "compiled":
        record["state"] = "unavailable_initialization"
        write(endpoint, record)
        return record
    package = load_project_package(original / "package.json")
    if package_digest(package) != decision["package_digest"]:
        raise ValueError("The candidate does not match its frozen initialization fingerprint.")
    case = row["task"]
    bound = ScientificTask(task_id=case["task_id"], objective=case["objective"], parameters={})
    write(caseout / "task.json", bound.model_dump(mode="json"))
    plan = row["discovery"]
    params = case["parameters"]
    objective = {
        "scientific_need": case["objective"],
        "terminology": plan.get("terminology") or freeze["terms"][params["facility_class"]],
        "geographic_constraints": [params["locality"], params["country"]],
        "temporal_constraints": [params["reference_start"], params["reference_end"]],
        "preferred_domains": plan["allowed_domains"], "required_attributes": ["measure_value"],
        "max_queries": 1, "max_selected_sources": 2,
    }
    write(caseout / "discovery-objective.json", objective)
    caps = freeze["hikari_cell_budget"]
    try:
        if package.coverage_objective is None:
            raise ValueError("The induced configuration omitted the coverage objective required by this repeated collection scope.")
        result = run(QualificationArgs(
            candidate=original / "package.json", task=caseout / "task.json",
            objective=caseout / "discovery-objective.json", output=caseout / "execution", model=freeze["model"],
            max_calls=caps["reasoning_calls"], max_rounds=caps["rounds"],
            max_requests=caps["provider_requests"], max_results=caps["results"], max_bytes=caps["bytes"],
            row_quota=case["parameters"]["target_accepted_observations"],
        ))
        record.update(result)
        record["case"] = case["task_id"]
    except Exception as error:  # noqa: BLE001 - experimental attempts preserve all failure modes.
        record.update(state="failed", error=f"{type(error).__name__}: {error}")
    write(endpoint, record)
    return record


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--freeze", required=True, type=Path)
    cli.add_argument("--archive", required=True, type=Path)
    cli.add_argument("--stage", default="01_baseline")
    cli.add_argument("--arm", required=True, choices=("T1", "T2"))
    cli.add_argument("--replicate", required=True, type=int, choices=(1, 2, 3))
    cli.add_argument("--masked", type=Path)
    cli.add_argument("--case")
    cli.add_argument("--authorize-reviewed-transfer", action="store_true", required=True)
    args = cli.parse_args()
    freeze = read(args.freeze)
    roster = args.archive / args.stage / "roster.json"
    if args.case is None:
        initialize(args.arm, args.replicate, args.archive / "configurations", freeze, args.masked)
        print(read(args.archive / "configurations" / f"{args.arm}-{args.replicate}" / "decision.json")["state"], flush=True)
        return
    expected = freeze.get("partition_a_oasis_roster_sha256")
    if args.stage == "01_baseline" and digest(roster) != expected:
        raise ValueError("The roster does not match the frozen baseline.")
    row = next(item for item in read(roster)["cases"] if item["task"]["task_id"] == args.case)
    outcome = cell(row, args.arm, args.replicate, args.archive / args.stage / "oasis",
                   args.archive / "configurations", freeze)
    print(args.case, args.arm, outcome["state"], flush=True)


if __name__ == "__main__":
    main()

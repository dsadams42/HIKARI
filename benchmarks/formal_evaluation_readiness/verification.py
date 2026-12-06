"""Bounded technical verification. Keep candidate and model receipts in an external archive."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import time
from pathlib import Path
from typing import Any

from hikari.backends.base import ReasoningBackend
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ReasoningRequest, ReasoningResult
from hikari.demonstrations.episode_selection import write_episode_receipts
from hikari.demonstrations.episodes import prepare_episodes
from hikari.demonstrations.ingestion import ingest_collection
from hikari.initialization.formulation import (
    FormulationError,
    FormulationRepairContext,
    ProjectFormulationService,
)
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest
from hikari.projects.loader import package_digest
from hikari.workbench.shared import codex_backend

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
MODEL = "gpt-6.2-sol"
OASIS_INTENT = (
    "Discover publicly available attributable facility population evidence. Collect useful direct counts "
    "or measured components for distinct facilities, checking evidence gaps with bounded follow-up. "
    "Use scope and units as supported by the source. Preserve missing components. Do not derive a final population."
)
DISPLACEMENT_INTENT = (
    "Collect temporal, source-backed displaced population counts and separate evidence about geography for "
    "shelters or displacement zones. Establish links only with evidence of the same site, reporting grain and time. "
    "Retain coarse reporting-area measurements at their source grain and preserve independently useful "
    "population and location evidence when linkage is unsupported."
)
TRIALS = {
    "oasis-objective-01": ("oasis", "objective"),
    "oasis-historical-01": ("oasis", "historical"),
    "displacement-objective-01": ("displacement", "objective"),
    "displacement-objective-02": ("displacement", "objective"),
}


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ReceiptedBackend(ReasoningBackend):
    """Use the real CLI and durably record served requests and observable responses."""

    def __init__(
        self, output: Path, max_calls: int, *, model: str = MODEL, timeout_seconds: float = 110,
    ) -> None:
        self.output = output
        self.backend = codex_backend(output, authorized=True, model=model, timeout_seconds=timeout_seconds)
        self.max_calls = max_calls
        self.calls = 0

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        if self.calls >= self.max_calls:
            raise ValueError("Prespecified reasoning-call allowance exhausted.")
        self.calls += 1
        name = f"call-{self.calls:02d}"
        write(self.output / f"{name}.request.json", request.model_dump(mode="json"))
        start = time.monotonic()
        result = self.backend.reason(request)
        write(self.output / f"{name}.result.json", {
            **result.model_dump(mode="json", exclude={"trace"}),
            "wall_seconds": round(time.monotonic() - start, 3),
        })
        return result


def historical_material(root: Path, output: Path) -> tuple[dict[str, Any], ...]:
    approved = read(REPO / "benchmarks/phase_ix/experiment_002/training-preparation.json")["collection"]
    approvals = {
        (entry["masked_pair_sha256"]["input.json"], entry["masked_pair_sha256"]["output.csv"]): entry
        for entry in approved if "masked_pair_sha256" in entry
    }
    prepared = output / "training"
    collection = ingest_collection(root, prepared, project_id="readiness-oasis-historical",
                                   include_optional_evidence=False, strict_paths=True)
    manifest = prepare_episodes(collection)
    write_episode_receipts(manifest, prepared)
    episodes = {(ep.task.sha256, ep.product.sha256): ep for ep in manifest.episodes}
    material = []
    for folder in sorted(item for item in root.iterdir() if item.is_dir()):
        task, table = folder / "input.json", folder / "output.csv"
        fingerprints = digest(task), digest(table)
        entry = approvals[fingerprints]
        episode = episodes[fingerprints]
        with table.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if len(rows) != episode.record_count or len(rows) != entry["nominal_masked_rows"]:
            raise ValueError("The approved masked historical product count changed.")
        material.append({
            "origin": "approved masked historical draft product, provisional and without source authority",
            "episode_id": episode.episode_id, "historical_task_example": read(task),
            "historical_draft_rows": rows,
        })
    if len(material) != len(approvals) or len(material) != 2:
        raise ValueError("Both separately approved masked historical episodes are required.")
    return tuple(material)


def design(application: str) -> dict[str, Any]:
    if application == "oasis":
        return {
            "fields": [{
                "name": "measure_value", "data_type": "number", "required": True,
                "description": "Source-backed population count or component value with explicit unit and scope in context.",
            }],
            "scope_note": "Do not require an exact date or registry ID, introduce an occupancy assumption, or calculate final population. Preserve useful components and distinctions in evidence.",
        }
    return {
        "fields": [{
            "name": "population_count", "data_type": "number", "required": False,
            "description": "Count or estimate of displaced people. Preserve reference time, target population, reporting geography or shelter, whether observed or estimated, uncertainty and any issue of source attribution.",
        }, {
            "name": "location_text", "data_type": "string", "required": False,
            "description": "Source-backed shelter or displacement-zone identity and location. Preserve geography type, scope and time. An administrative reporting area is a distinct geographic grain.",
        }],
        "scope_note": "Retain partial observations and exact evidence. A shared place name or a group total cannot establish a shelter-level link. Use separately authorized geometry references where applicable.",
    }


def initialize(output: Path, trial: str, masked: Path | None) -> None:
    if output.exists():
        raise FileExistsError("A trial directory already exists. Preserve its attempted calls and receipts.")
    application, supervision = TRIALS[trial]
    objective = OASIS_INTENT if application == "oasis" else DISPLACEMENT_INTENT
    output.mkdir(parents=True)
    terminal = output / "decision.json"
    attempts = []
    write(terminal, {"trial": trial, "status": "running", "attempts": attempts})
    material: tuple[dict[str, Any], ...] = ()
    try:
        if supervision == "historical":
            if masked is None:
                raise ValueError("This trial requires the approved masked historical pairs.")
            material = historical_material(masked, output)
        request = ProjectInitializationRequest(
            project_id=f"readiness-{application}", project_name=f"Scientific readiness {application}",
            mode=OnboardingMode.OBJECTIVE_DRIVEN, objective=objective,
            intended_downstream_use="Inspect provisional source-backed scientific products in a development-only review.",
        )
        route = "live" if application == "oasis" else "local"
        brief = {
            "intent": {"output_design": design(application)},
            "scientific_requirements": {"objective": objective, "release": "Independent scientific review required."},
            "feasibility": {"proposal": {"evidence_mode": route}},
        }
        capabilities = default_capability_registry()
        compiler = ProjectExecutionCompiler(capabilities)
        repair = None
        for attempt in (1, 2):
            records = output / f"attempt-{attempt}"
            backend = ReceiptedBackend(records, 1)
            service = ProjectFormulationService(backend, capabilities)
            started = time.monotonic()
            try:
                result = service.formulate(
                    request, supporting_materials=material, scientific_task_brief=brief, technical_repair=repair,
                    output_directory=records,
                )
                package = result.package
                satisfied = ("information_discovery", "information_acquisition", "document_parsing") if route == "live" else ("document_parsing",)
                compilation = compiler.compile(
                    package, ScientificTask(task_id=f"{trial}-interface", objective=objective, parameters={}),
                    approval=ExecutionApproval.EXPERIMENTAL, externally_satisfied_capabilities=satisfied,
                )
                write(records / "compilation.json", compilation.report.model_dump(mode="json"))
                if compilation.workflow is not None:
                    write(output / "package.json", package.model_dump(mode="json"))
                    attempts.append({"attempt": attempt, "status": "compiled", "sha256": package_digest(package),
                                     "seconds": round(time.monotonic() - started, 3)})
                    write(terminal, {"trial": trial, "status": "compiled", "attempts": attempts,
                                     "supporting_episodes": len(material), "capabilities": package.required_capabilities,
                                     "coverage_proposed": package.coverage_objective is not None})
                    print(trial, "compiled", flush=True)
                    return
                repair = FormulationRepairContext.from_compilation(result, compilation.report)
            except FormulationError as exc:
                repair = exc.technical_repair
                attempts.append({"attempt": attempt, "status": "technical_rejection" if repair else "backend_failure",
                                 "error": str(exc), "seconds": round(time.monotonic() - started, 3)})
                if repair is None:
                    break
            else:
                attempts.append({"attempt": attempt, "status": "compilation_rejected",
                                 "seconds": round(time.monotonic() - started, 3)})
            write(records / "repair-context.json", repair.model_dump(mode="json"))
            write(terminal, {"trial": trial, "status": "running", "attempts": attempts})
        write(terminal, {"trial": trial, "status": "failed", "attempts": attempts, "supporting_episodes": len(material)})
        print(trial, "failed", flush=True)
    except Exception as exc:  # noqa: BLE001 - retain unsuccessful trials in the ledger.
        write(terminal, {"trial": trial, "status": "harness_error", "attempts": attempts,
                         "error": f"{type(exc).__name__}: {exc}"})
        print(trial, "harness_error", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", choices=TRIALS)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--masked", type=Path)
    parser.add_argument("--authorize-reviewed-transfer", required=True, action="store_true")
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(REPO):
        parser.error("Keep live receipts and historical inputs outside the publication repository.")
    initialize(args.output, args.trial, args.masked)


if __name__ == "__main__":
    main()

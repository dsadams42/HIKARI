"""Run bounded, draft-only reflective repair against the saved Phase VII failure."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from run_phase_vi_adaptation import write_summary
from run_phase_vi_development import EvidenceRecorder

from hikari.adaptation.diagnosis import FailureCategory, FailureEvidence
from hikari.adaptation.iterative import (
    DevelopmentEvaluation,
    IterativeAdaptationLimits,
    IterativePackageAdapter,
    ObjectiveRepairRequirements,
    SelectionCriteria,
)
from hikari.compiler.compiler import PRE_WORKFLOW_CAPABILITY_ORDER, ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import CapabilityStatus, default_capability_registry
from hikari.demonstrations.models import DatasetPartition
from hikari.evaluation.metrics import EvaluationMetrics
from hikari.evaluation.study import write_study_artifact
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import load_project_package, package_digest
from hikari.projects.models import ProjectPackage
from hikari.workbench.shared import codex_backend


def _task(case: dict, package: ProjectPackage) -> ScientificTask:
    task = ScientificTask.model_validate(case["task"])
    bound = {item.input_path for item in package.task_variables}
    return task.model_copy(update={"parameters": {
        key: value for key, value in task.parameters.items() if key in bound
    }})


def _compile(package: ProjectPackage, cases: list[dict], compiler: ProjectExecutionCompiler) -> list[dict]:
    records = []
    for case in cases:
        task = _task(case, package)
        result = compiler.compile(
            package, task, approval=ExecutionApproval.EXPERIMENTAL,
            externally_satisfied_capabilities=PRE_WORKFLOW_CAPABILITY_ORDER,
        )
        records.append({
            "task_id": task.task_id, "executable": result.workflow is not None,
            "errors": result.report.errors, "gaps": [gap.model_dump(mode="json") for gap in result.report.capability_gaps],
            "blocking_requirements": result.report.blocking_unresolved_issue_ids,
        })
    return records


def _evaluation(package: ProjectPackage, rows: list[dict]) -> DevelopmentEvaluation:
    failures = []
    for row in rows:
        issues = []
        for error in row["errors"]:
            if any(term in error.lower() for term in ("variable", "bind", "undeclared")):
                category = FailureCategory.CONDITIONAL_RULE
            elif any(term in error.lower() for term in ("rule", "formula", "argument")):
                category = FailureCategory.DERIVATION
            else:
                category = FailureCategory.OPERATIONAL_FAILURE
            issues.append((category, error))
        issues.extend((FailureCategory.CAPABILITY_GAP, f"{gap['capability_id']}: {gap['reason']}") for gap in row["gaps"])
        if row["blocking_requirements"]:
            issues.append((FailureCategory.INSUFFICIENT_EVIDENCE, "Candidate declares blocking requirements."))
        if not row["executable"] and not issues:
            issues.append((FailureCategory.OPERATIONAL_FAILURE, "No executable development workflow compiled."))
        for number, (category, issue) in enumerate(issues, 1):
            failures.append(FailureEvidence(failure_id=f"{row['task_id']}-issue-{number}", category=category,
                                            summary=issue, task_ids=(row["task_id"],)))
    share = sum(row["executable"] for row in rows) / len(rows)
    return DevelopmentEvaluation(
        evaluation_id="compiler-only-" + package_digest(package)[:16], partition=DatasetPartition.DEVELOPMENT,
        task_ids=tuple(row["task_id"] for row in rows), failures=tuple(failures),
        metrics=EvaluationMetrics(
            record_correctness=0, field_correctness=0, reference_coverage=0,
            correct_coverage=share, provenance_completeness=0, unsupported_observation_rate=0,
            matched_records=0, reference_records=0, predicted_records=0,
            reasoning_calls=0, tool_calls=0, runtime_seconds=0,
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--initial-package", type=Path, required=True)
    parser.add_argument("--formulas", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--requirements", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--max-calls", type=int, default=2, choices=(1, 2, 3))
    parser.add_argument("--compile-only", action="store_true")
    parser.add_argument("--authorize-reviewed-transfer", action="store_true")
    args = parser.parse_args()
    if not args.compile_only and not args.authorize_reviewed_transfer:
        parser.error("Authorize reviewed public and masked scientific material before live repair.")
    initial = load_project_package(args.initial_package)
    requirements = ObjectiveRepairRequirements.model_validate_json(args.requirements.read_bytes())
    cases = json.loads(args.cases.read_bytes())
    if not isinstance(cases, list) or not cases:
        raise ValueError("Supply a nonempty development task roster.")
    output = args.output.resolve()
    output.mkdir(parents=True)
    registry = default_capability_registry()
    compiler = ProjectExecutionCompiler(registry)
    phase_vii = _compile(initial, cases, compiler)
    write_summary(output / "initial-compilation.json", {
        "package_sha256": package_digest(initial), "classification": "development_only", "cases": phase_vii,
    })
    if args.compile_only:
        return
    seed = ProjectPackage.model_validate({
        **initial.model_dump(), "package_version": "0.1.0-phase-viii-authority",
        "scientific_formulas": json.loads(args.formulas.read_bytes()),
    })
    lifecycle = PackageLifecycleRegistry(Database(output / "lifecycle.sqlite3"))
    initial_digest = lifecycle.register(seed).package_digest
    write_study_artifact(output / "seed-with-authority.json", seed)

    def evaluate(package: ProjectPackage) -> DevelopmentEvaluation:
        rows = _compile(package, cases, compiler)
        write_summary(output / f"compilation-{package_digest(package)[:16]}.json", {"cases": rows})
        return _evaluation(package, rows)

    backend = EvidenceRecorder(
        codex_backend(output, authorized=True, model=args.model, timeout_seconds=180), output, args.max_calls,
    )
    result = IterativePackageAdapter(backend, lifecycle).refine(
        initial_digest=initial_digest, evaluate_development=evaluate, repair_requirements=requirements,
        available_capabilities={cap.capability_id for cap in registry.definitions()
                                if cap.status is CapabilityStatus.IMPLEMENTED},
        limits=IterativeAdaptationLimits(
            max_iterations=args.max_calls, max_candidates=args.max_calls,
            max_reasoning_calls=args.max_calls, max_runtime_seconds=360,
        ),
        criteria=SelectionCriteria(),
    )
    write_study_artifact(output / "repair-receipt.json", result)
    chosen = lifecycle.load(result.selected_digest)
    write_study_artifact(output / "selected-development-draft.json", chosen)
    write_summary(output / "summary.json", {
        "original_package_sha256": package_digest(initial),
        "selected_package_sha256": result.selected_digest,
        "retained_original_objective": chosen.objective == initial.objective,
        "selected_state": lifecycle.describe(result.selected_digest).state.value,
        "reasoning_calls": result.reasoning_calls_used, "wall_seconds": round(result.elapsed_seconds, 2),
        "reported_input_tokens": sum(usage.input_tokens or 0 for usage in backend.usages if usage),
        "reported_output_tokens": sum(usage.output_tokens or 0 for usage in backend.usages if usage),
        "authority": "development_compilation_only_pending_controlled_execution_and_scientific_review",
    })


if __name__ == "__main__":
    main()

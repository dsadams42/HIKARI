"""Run a bounded Codex-backed O1 versus O2 greenfield comparison."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.core.capability_registry import default_capability_registry
from hikari.evaluation.initialization import (
    InitializationExperimentOutput,
    InitializationExperimentSpec,
    run_initialization_comparison,
)
from hikari.evaluation.treatments import InitializationTreatment
from hikari.initialization.formulation import FormulationError, ProjectFormulationService
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    executable = shutil.which("codex")
    if executable is None:
        raise RuntimeError("Codex CLI is not on PATH")
    destination = ROOT / "runs" / "phase-iv" / "objective-comparison"
    destination.mkdir(parents=True, exist_ok=True)
    scenario = json.loads(
        (
            ROOT
            / "benchmarks"
            / "synthetic"
            / "greenfield"
            / "sensor_datasets"
            / "manifest.json"
        ).read_text(encoding="utf-8")
    )
    backend = CodexCliBackend(
        CodexCliConfig(
            executable=executable,
            scratch_root=destination / "codex-scratch",
            timeout_seconds=180,
            external_transfer_authorized=True,
        )
    )
    formulation = ProjectFormulationService(
        backend, default_capability_registry()
    )
    specs = (
        InitializationExperimentSpec(
            treatment=InitializationTreatment.O1_OBJECTIVE_ONLY,
            objective=scenario["objective"],
            max_reasoning_calls=1,
        ),
        InitializationExperimentSpec(
            treatment=InitializationTreatment.O2_OBJECTIVE_CONTEXT,
            objective=scenario["objective"],
            supplementary_context=scenario["supplementary_context"],
            max_reasoning_calls=1,
        ),
    )

    def executor(context: dict[str, object]) -> InitializationExperimentOutput:
        treatment = str(context["treatment"])
        started = time.monotonic()
        try:
            outcome = formulation.formulate(
                ProjectInitializationRequest(
                    project_id=f"greenfield-sensor-{treatment.replace('_', '-')}",
                    project_name=f"Greenfield sensor inventory {treatment}",
                    mode=OnboardingMode.OBJECTIVE_DRIVEN,
                    objective=str(context["objective"]),
                    supplementary_context=(
                        str(context["context"]) if "context" in context else None
                    ),
                ),
                output_directory=destination / treatment,
            )
        except FormulationError as exc:
            return InitializationExperimentOutput(
                package_valid=False,
                executable=False,
                assertion_count=0,
                unresolved_count=0,
                high_impact_clarification_count=0,
                capability_gap_count=0,
                review_actions_required=0,
                reasoning_calls=1,
                runtime_seconds=time.monotonic() - started,
                failures=(str(exc),),
            )
        calls = (
            outcome.backend_result.usage.reasoning_calls
            if outcome.backend_result.usage is not None
            else 1
        )
        return InitializationExperimentOutput(
            package_valid=outcome.report.package_valid,
            executable=outcome.report.executable_with_current_capabilities,
            assertion_count=len(outcome.ledger.assertions),
            unresolved_count=len(outcome.report.unresolved_requirements),
            high_impact_clarification_count=len(
                tuple(
                    item
                    for item in outcome.report.clarification_questions
                    if item.required_before_safe_execution or item.priority >= 70
                )
            ),
            capability_gap_count=len(outcome.report.capability_gaps),
            review_actions_required=len(outcome.report.clarification_questions),
            reasoning_calls=calls,
            runtime_seconds=time.monotonic() - started,
        )

    result = run_initialization_comparison(
        experiment_id="phase-iv-actual-codex-greenfield-o1-o2",
        specs=specs,
        executors={item.treatment: executor for item in specs},
        destination=destination / "evaluation",
        limitations=(
            "Development-agent-authored synthetic scenario; not independent scientific evaluation.",
            "This comparison measures formulation behavior, not downstream scientific correctness.",
        ),
    )
    payload = result.model_dump(mode="json")
    (destination / "run-summary.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

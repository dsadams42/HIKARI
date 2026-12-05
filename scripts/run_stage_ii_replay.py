"""Run a bounded real-model Stage II replay with fictional station observations."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from hikari.application.experiment_matrix import (
    ExperimentArm,
    ExperimentMatrixSpec,
    run_experiment_matrix,
)
from hikari.application.isolated_intake import ExperimentAuthority
from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import ReasoningRequest, ReasoningResult
from hikari.demonstrations.episode_selection import TrainingSelection
from hikari.evaluation.study import write_study_artifact
from hikari.initialization.counterexamples import (
    evaluate_development_suite,
    load_development_suite,
)
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import (
    IntakeInput,
    IntakeResource,
    ProjectConvention,
    ProjectConventions,
)
from hikari.projects.loader import load_project_package, package_digest
from hikari.projects.output_design import OutputDesign, OutputField
from hikari.workbench.shared import codex_backend


class ObservedCalls(ReasoningBackend):
    def __init__(self, backend: ReasoningBackend, directory: Path) -> None:
        self.backend = backend
        self.directory = directory
        self.number = 0
        directory.mkdir()

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        self.number += 1
        prefix = f"{self.number:03d}"
        write_study_artifact(self.directory / f"{prefix}-request.json", request)
        result = self.backend.reason(request)
        safe_result = result.model_copy(update={"trace": tuple(event.model_copy(update={"payload": {}}) for event in result.trace)})
        write_study_artifact(self.directory / f"{prefix}-result.json", safe_result)
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--authorize-synthetic-codex", action="store_true", required=True)
    parser.add_argument("--model")
    parser.add_argument("--frozen-package", type=Path, help="Replay an existing draft with the declared station binding.")
    args = parser.parse_args()
    args.workspace.mkdir(parents=True, exist_ok=False)
    directory = args.workspace.resolve()
    fixtures = Path(__file__).resolve().parents[1] / "benchmarks" / "synthetic" / "reviewed_induction"
    suite = load_development_suite(fixtures / "stage-ii-station-development.json")
    corpus = fixtures / "stage-ii-station-replay.json"
    backend = ObservedCalls(codex_backend(directory, authorized=args.authorize_synthetic_codex,
                                         model=args.model, timeout_seconds=50), directory / "reasoning")
    if args.frozen_package is not None:
        package = load_project_package(args.frozen_package)
        if package.project_id != "fictional-station-replay":
            raise ValueError("Use a frozen package from the fictional Stage II replay.")
        report = evaluate_development_suite(package, suite, corpus, output=directory, backend=backend)
        result = {"package_sha256": package_digest(package), "replay": report}
        (directory / "frozen-replay.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, indent=2))
        return
    engine = Elicitation(directory / "source-intake")
    intent = IntakeInput(
        project_id="fictional-station-replay", workflow_id="temperature",
        objective="Recover the explicitly published water temperature of one fictional monitoring station from its report.",
        context=("The records are fictional. A missing temperature must remain missing. Report the temperature as stated "
                 "in degrees Celsius with its exact published source. Ignore unrelated readings. The caller supplies station_id. "
                 "The replay supplies standard plain-text station reports."),
        desired_deliverables=("observations",), evidence_route="replay",
        example_scope_fields=(),
        output_design=OutputDesign(historical_entity_column="station_id", fields=(OutputField(
            name="temperature", historical_column="temperature", data_type="number", description="Reported water temperature in degrees Celsius.",
        ),)),
    )
    authority = ExperimentAuthority(intent=intent, conventions=ProjectConventions(
        rules=(ProjectConvention(convention_id="cite-exact-reading", statement="Cite the report that directly states the station temperature. Abstain if no temperature is stated."),),
        rationale="Fixed rule for the fictional study design.",
    ), historical_input_fields=("measurement",))
    session = engine.start(IntakeInput(project_id=intent.project_id, workflow_id=intent.workflow_id,
                                      objective="Store fictional historical pairs for the replay study."))
    for key, value in (("cedar-training", 16), ("alder-training", 9)):
        for name, role, content in (
            ("input.json", "historical_input", b'{"measurement":"water temperature"}'),
            ("output.csv", "historical_output", f"station_id,temperature\n{key},{value}\n".encode()),
        ):
            session = engine.attach(session.session_id, IntakeResource(
                name=name, source_path=f"{key}/{name}", pair=key, roles=(role,), transfer_allowed=True,
            ), content)
    spec = ExperimentMatrixSpec(arms=(
        ExperimentArm(arm_id="single-pass", strategy="single_pass", training_selection=TrainingSelection(supervision="products"),
                      max_adaptation_reasoning_calls=5, max_evaluation_reasoning_calls=4),
        ExperimentArm(arm_id="reflective", strategy="reflective", training_selection=TrainingSelection(supervision="products"),
                      max_revisions=0, max_adaptation_reasoning_calls=10, max_evaluation_reasoning_calls=4),
    ))
    report = run_experiment_matrix(
        spec, engine=engine, session_id=session.session_id, project_name="Fictional station temperature",
        authorized=args.authorize_synthetic_codex, acknowledge_pilot_assumptions=False,
        output=directory / "matrix", backend=backend, authority=authority,
        development_suite=(suite, corpus),
    )
    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    main()

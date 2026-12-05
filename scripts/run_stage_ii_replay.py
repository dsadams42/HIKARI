"""Run a bounded real-model pilot with frozen fictional station observations."""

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
from hikari.application.study import capture_study_run
from hikari.backends.base import ReasoningBackend
from hikari.compiler.models import ScientificTask
from hikari.core.contracts import ExecutionBudget, ReasoningRequest, ReasoningResult
from hikari.demonstrations.episode_selection import TrainingSelection
from hikari.evaluation.matching import MatchingConfig
from hikari.evaluation.study import (
    StudyCorpus,
    StudyModelConfiguration,
    StudyRunSpec,
    StudySource,
    StudyTreatment,
    canonical_digest,
    write_study_artifact,
)
from hikari.evaluation.study_scoring import (
    ReferenceTask,
    StudyReferences,
    score_study_runs,
)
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


def run_direct_baselines(
    directory: Path, replay: Path, backend: ReasoningBackend, *, model: str | None, timeout: int = 50,
) -> None:
    task = ScientificTask(
        task_id="cedar-temperature", objective=(
            "Recover the explicitly published water temperature of fictional Station Cedar. "
            "Report only the value stated in degrees Celsius with evidence. Abstain if no such value is stated."
        ), parameters={"station_id": "Station Cedar"},
    )
    replay_data = json.loads(replay.read_bytes())
    corpus = StudyCorpus(
        corpus_id="fictional-station-replay", preparer="HIKARI synthetic fixture",
        scope="Previously frozen fictional monitoring station evidence",
        declaration="The named fictional station report is provided in full to both direct arms.",
        sources=tuple(StudySource(uri=uri, text=item["content"]) for uri, item in replay_data["documents"].items()),
    )
    experiment = "phase-iii-explicit-configuration-pilot"
    output = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "station_id": {"type": "string"}, "temperature": {"type": "number"}, "unit": {"type": "string", "enum": ["C"]},
        },
        "required": ["station_id", "temperature", "unit"],
    }
    refs = StudyReferences(experiment_id=experiment, tasks=(ReferenceTask(
        task_id=task.task_id, records=({"station_id": "Station Cedar", "temperature": 12, "unit": "C"},),
        matching=MatchingConfig(key_fields=("station_id",), evaluated_fields=("temperature", "unit")),
    ),))
    # Write reference artifacts only after capture. The fixture was frozen in Stage II.
    treatments: tuple[StudyTreatment, ...] = ("t1_schema_only", "t2_raw_demonstrations")
    captures = []
    for treatment in treatments:
        demonstrations = () if treatment == "t1_schema_only" else tuple(
            {"input": {"measurement": "water temperature"},
             "output": {"station_id": key, "temperature": value, "unit": "C"}}
            for key, value in TRAINING_PAIRS
        )
        spec = StudyRunSpec(
            experiment_id=experiment, comparison="mechanistic", treatment=treatment, route="bounded_codex",
            framework_version="phase-iii-development", framework_digest=canonical_digest(Path(__file__).read_text()),
            replicate=1, task=task, corpus=corpus, output_schema=output, abstention_key_fields=("station_id",),
            budget=ExecutionBudget(max_reasoning_calls=1, max_tool_calls=0, timeout_seconds=timeout),
            model_configuration=StudyModelConfiguration(backend="codex-cli", model=model),
            demonstrations=demonstrations,
        )
        captures.append(capture_study_run(spec, directory / "captures", backend=backend))
    write_study_artifact(directory / "references.json", refs)
    report = score_study_runs(captures, refs, directory / "score.json", limitations=(
        "One fictional development task. The direct arms saw the frozen document up front; the matrix arms used query-keyed replay.",
    ))
    print(report.model_dump_json(indent=2))


TRAINING_PAIRS = (("cedar-training", 16), ("alder-training", 9))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--authorize-synthetic-codex", action="store_true", required=True)
    parser.add_argument("--model")
    parser.add_argument("--candidate-pilot", action="store_true",
                        help="Compare reflective, predefined-family and task-conditioned induction on the frozen fixture.")
    parser.add_argument("--frozen-package", type=Path, help="Replay an existing draft with the declared station binding.")
    parser.add_argument("--pilot-arm", choices=("single-pass", "reflective", "predefined", "conditioned"))
    parser.add_argument("--max-revisions", type=int, choices=(0, 1), default=0)
    parser.add_argument("--objective-only", action="store_true")
    parser.add_argument("--direct-baselines", action="store_true",
                        help="Run the schema-only and few-shot direct study baselines on frozen evidence.")
    args = parser.parse_args()
    if sum((bool(args.frozen_package), bool(args.candidate_pilot), bool(args.direct_baselines))) > 1:
        parser.error("Choose only one replay mode.")
    if (args.pilot_arm or args.max_revisions or args.objective_only) and not args.candidate_pilot:
        parser.error("Pilot arm, revision and supervision controls require --candidate-pilot.")
    args.workspace.mkdir(parents=True, exist_ok=False)
    directory = args.workspace.resolve()
    fixtures = Path(__file__).resolve().parents[1] / "benchmarks" / "synthetic" / "reviewed_induction"
    suite = load_development_suite(fixtures / "stage-ii-station-development.json")
    corpus = fixtures / "stage-ii-station-replay.json"
    backend = ObservedCalls(codex_backend(directory, authorized=args.authorize_synthetic_codex,
                                         model=args.model, timeout_seconds=50), directory / "reasoning")
    if args.direct_baselines:
        run_direct_baselines(directory, corpus, backend, model=args.model)
        return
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
    for key, value in TRAINING_PAIRS:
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
    if args.candidate_pilot:
        selection = TrainingSelection(supervision="objective" if args.objective_only else "products")
        reflective = ExperimentArm(
            arm_id="reflective", strategy="reflective", training_selection=selection,
            max_revisions=args.max_revisions, max_adaptation_reasoning_calls=14 if args.max_revisions else 10,
            max_evaluation_reasoning_calls=4,
        )
        arms = (reflective, *(
            ExperimentArm(arm_id=arm_id, strategy="candidate", candidate_population=2,
                          hypothesis_strategy=strategy, training_selection=selection, max_revisions=args.max_revisions,
                          max_adaptation_reasoning_calls=24 if args.max_revisions else 13, max_evaluation_reasoning_calls=4)
            for arm_id, strategy in (("predefined", "predefined"), ("conditioned", "task_conditioned"))
        ))
        if args.pilot_arm == "single-pass":
            arms = (ExperimentArm(arm_id="single-pass", strategy="single_pass", training_selection=selection,
                                  max_adaptation_reasoning_calls=5, max_evaluation_reasoning_calls=4),)
        spec = ExperimentMatrixSpec(arms=tuple(arm for arm in arms if not args.pilot_arm or arm.arm_id == args.pilot_arm))
    report = run_experiment_matrix(
        spec, engine=engine, session_id=session.session_id, project_name="Fictional station temperature",
        authorized=args.authorize_synthetic_codex, acknowledge_pilot_assumptions=False,
        output=directory / "matrix", backend=backend, authority=authority,
        development_suite=(suite, corpus),
    )
    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    main()

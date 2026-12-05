"""Compare guided induction treatments on one frozen development replay."""

from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from collections.abc import Callable, Mapping
from pathlib import Path
from statistics import mean
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from hikari.adaptation.single_pass import AdaptationError
from hikari.application.isolated_intake import (
    ExperimentAuthority,
    IsolatedExperimentIntake,
    prepare_experiment_corpus,
)
from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import (
    ReasoningRequest,
    ReasoningResult,
    ReasoningStatus,
    ValidationReport,
)
from hikari.demonstrations.episode_selection import (
    PreparedLearningView,
    TrainingCorpusChangedError,
    TrainingExposure,
    TrainingSelection,
    select_training_episodes,
)
from hikari.demonstrations.episodes import EpisodeAnnotations
from hikari.evaluation.study import Digest, canonical_digest, write_study_artifact
from hikari.initialization.candidate_evaluation import DevelopmentScientificEvaluation
from hikari.initialization.counterexamples import (
    DevelopmentSuite,
    evaluate_development_suite,
    record_development_inputs,
)
from hikari.initialization.design_replay import (
    MAX_DESIGN_REPLAY_REASONING_CALLS,
    snapshot_replay,
    validate_fixed_inputs,
    validate_replay_route,
)
from hikari.initialization.design_review import (
    MAX_DESIGN_REVISIONS,
    DesignReviewOptions,
)
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.formulation import FormulationError
from hikari.initialization.guided import build_guided_workflow
from hikari.initialization.hypothesis_generation import HypothesisStrategy
from hikari.initialization.workflow_feasibility import review_candidate_workflow
from hikari.projects.loader import package_digest

Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*$", max_length=48)]
Strategy = Literal["single_pass", "reflective", "candidate"]
BuildStatus = Literal[
    "single_pass_draft", "ready_for_scientist", "blocked", "selected",
    "scientific_ambiguity", "no_admissible_candidate", "build_failed",
]
_MAX_MATRIX_RUNS = 24
_MAX_EVALUATION_CALLS = 3 * MAX_DESIGN_REPLAY_REASONING_CALLS


class MatrixModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class ExperimentArm(MatrixModel):
    arm_id: Identifier
    strategy: Strategy
    training_selection: TrainingSelection = TrainingSelection()
    max_revisions: int | None = Field(default=None, ge=0, le=MAX_DESIGN_REVISIONS, strict=True)
    candidate_population: Annotated[int, Field(ge=2, le=3, strict=True)] | None = None
    hypothesis_strategy: HypothesisStrategy = "predefined"
    max_adaptation_reasoning_calls: int = Field(default=150, ge=1, le=150, strict=True)
    max_evaluation_reasoning_calls: int = Field(
        default=_MAX_EVALUATION_CALLS, ge=1, le=_MAX_EVALUATION_CALLS, strict=True,
    )

    @model_validator(mode="after")
    def validate_strategy_parameters(self) -> ExperimentArm:
        if (self.strategy == "candidate") != (self.candidate_population is not None):
            raise ValueError("Set candidate_population only for the candidate strategy.")
        if self.strategy != "candidate" and self.hypothesis_strategy != "predefined":
            raise ValueError("Set hypothesis_strategy only for the candidate strategy.")
        if self.strategy == "single_pass" and self.max_revisions is not None:
            raise ValueError("The single-pass strategy does not take max_revisions.")
        return self


    @model_serializer(mode="wrap")
    def serialize_arm(self, serialize: SerializerFunctionWrapHandler) -> dict:
        data = serialize(self)
        if self.hypothesis_strategy == "predefined":
            data.pop("hypothesis_strategy", None)
        return data


class ExperimentMatrixSpec(MatrixModel):
    arms: tuple[ExperimentArm, ...] = Field(min_length=1, max_length=12)
    replicates: int = Field(default=1, ge=1, le=5, strict=True)

    @model_validator(mode="after")
    def validate_matrix(self) -> ExperimentMatrixSpec:
        if len({arm.arm_id for arm in self.arms}) != len(self.arms):
            raise ValueError("Experiment arm identifiers must be distinct.")
        if len(self.arms) * self.replicates > _MAX_MATRIX_RUNS:
            raise ValueError(f"The matrix supports at most {_MAX_MATRIX_RUNS} arm replicates.")
        return self


class ExperimentBackend(MatrixModel):
    name: str
    version: str | None
    model: str | None


class ExperimentCost(MatrixModel):
    elapsed_seconds: float
    reasoning_attempts: int
    blocked_requests: int
    usage_reports: int
    reported_reasoning_calls: int | None
    reported_input_tokens: int | None
    reported_cached_input_tokens: int | None
    reported_output_tokens: int | None
    backends: tuple[ExperimentBackend, ...]


class ExperimentFailure(MatrixModel):
    code: str
    attribute: str | None = None


class ExperimentCase(MatrixModel):
    case: int
    reference_semantics: Literal["exact", "partial"]
    passed: bool
    rounds: int
    provider_requests: int
    reasoning_calls: int
    failures: tuple[ExperimentFailure, ...]


class ExperimentEvaluation(MatrixModel):
    cost: ExperimentCost
    passed_cases: int
    cases: tuple[ExperimentCase, ...]
    scientific_evaluation: DevelopmentScientificEvaluation | None = None

    @model_serializer(mode="wrap")
    def serialize_evaluation(self, serialize: SerializerFunctionWrapHandler) -> dict:
        data = serialize(self)
        if self.scientific_evaluation is None:
            data.pop("scientific_evaluation", None)
        return data


class ExperimentConfigurationSize(MatrixModel):
    operations: int
    capabilities: int
    declarative_rules: int
    induced_rules: int


class ExperimentRun(MatrixModel):
    arm_id: Identifier
    replicate: int
    selection_seed: int
    run_directory: str
    status: BuildStatus
    stop_reason: str | None
    package_sha256: Digest | None
    configuration_size: ExperimentConfigurationSize | None
    training_exposure: TrainingExposure | None
    intake_session_id: str | None = None
    intake_brief_sha256: Digest | None = None
    adaptation: ExperimentCost
    evaluation: ExperimentEvaluation | None


class ExperimentArmSummary(MatrixModel):
    arm_id: Identifier
    attempted_replicates: int
    evaluated_replicates: int
    build_statuses: dict[BuildStatus, int]
    mean_adaptation_reasoning_attempts: float
    mean_evaluation_reasoning_attempts: float | None
    mean_development_case_pass_rate: float | None
    development_failures: dict[str, int]


class ExperimentMatrixReport(MatrixModel):
    schema_version: Literal[1] = 1
    partition: Literal["development"] = "development"
    environment: Literal["frozen_query_keyed_development_replay", "frozen_fixed_input_development_replay"] = (
        "frozen_query_keyed_development_replay"
    )
    independent_evaluation: Literal[False] = False
    exposure_scope: Literal["direct_adaptation_context_after_shared_intake", "fresh_intake_and_adaptation"] = (
        "direct_adaptation_context_after_shared_intake"
    )
    session_id: str
    intake_revision: int
    brief_sha256: Digest | None
    authority_sha256: Digest | None = None
    training_dataset_sha256: Digest | None
    development_suite_sha256: Digest
    development_corpus_sha256: Digest
    spec: ExperimentMatrixSpec
    runs: tuple[ExperimentRun, ...]
    arms: tuple[ExperimentArmSummary, ...]


class _MeteredBackend(ReasoningBackend):
    def __init__(self, backend: ReasoningBackend, maximum: int, check_scope: Callable[[], None]) -> None:
        self._backend = backend
        self._maximum = maximum
        self._check_scope = check_scope
        self._started = time.monotonic()
        self._attempts = self._blocked = self._usage_reports = 0
        self._reported_usage: dict[str, int] = {}
        self._backends: dict[tuple[str, str | None, str | None], ExperimentBackend] = {}

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        self._check_scope()
        if self._attempts >= self._maximum or request.available_tools or request.budget.max_tool_calls:
            self._blocked += 1
            reason = "The matrix request exceeded its phase budget or requested tools."
            return ReasoningResult(status=ReasoningStatus.BLOCKED, errors=(reason,),
                                   validation=ValidationReport(valid=False, errors=(reason,)))
        self._attempts += 1
        result = self._backend.reason(request)
        self._check_scope()
        model = result.backend_configuration.get("model")
        identity = (result.backend_name, result.backend_version, model if isinstance(model, str) else None)
        self._backends[identity] = ExperimentBackend(name=identity[0], version=identity[1], model=identity[2])
        if result.usage is not None:
            self._usage_reports += 1
            for name, count in result.usage.model_dump(exclude_none=True).items():
                self._reported_usage[name] = self._reported_usage.get(name, 0) + count
        return result

    def cost(self) -> ExperimentCost:
        return ExperimentCost(
            elapsed_seconds=time.monotonic() - self._started, reasoning_attempts=self._attempts,
            blocked_requests=self._blocked, usage_reports=self._usage_reports,
            reported_reasoning_calls=self._reported_usage.get("reasoning_calls"),
            reported_input_tokens=self._reported_usage.get("input_tokens"),
            reported_cached_input_tokens=self._reported_usage.get("cached_input_tokens"),
            reported_output_tokens=self._reported_usage.get("output_tokens"), backends=tuple(self._backends.values()),
        )


def _summarize(runs: tuple[ExperimentRun, ...]) -> ExperimentArmSummary:
    evaluations = tuple(run.evaluation for run in runs if run.evaluation is not None)
    failures = Counter(failure.code for evaluation in evaluations for case in evaluation.cases for failure in case.failures)
    return ExperimentArmSummary(
        arm_id=runs[0].arm_id, attempted_replicates=len(runs), evaluated_replicates=len(evaluations),
        build_statuses=dict(Counter(run.status for run in runs)),
        mean_adaptation_reasoning_attempts=mean(run.adaptation.reasoning_attempts for run in runs),
        mean_evaluation_reasoning_attempts=mean(item.cost.reasoning_attempts for item in evaluations) if evaluations else None,
        mean_development_case_pass_rate=mean(item.passed_cases / len(item.cases) for item in evaluations) if evaluations else None,
        development_failures=dict(failures),
    )


def run_experiment_matrix(
    spec: ExperimentMatrixSpec,
    *,
    engine: Elicitation,
    session_id: str,
    project_name: str,
    authorized: bool,
    acknowledge_pilot_assumptions: bool,
    output: Path,
    backend: ReasoningBackend,
    development_suite: tuple[DevelopmentSuite, Path | bytes],
    expected_revision: int | None = None,
    arm_backends: Mapping[str, ReasoningBackend] | None = None,
    training_annotations: EpisodeAnnotations | None = None,
    training_annotations_root: Path | None = None,
    authority: ExperimentAuthority | None = None,
) -> ExperimentMatrixReport:
    """Measure adaptation and a common terminal development replay in separate phases.

    The replica offset changes the episode selection seed only. The backend and its
    own reproducibility controls come from the caller. Drafts remain unapproved.
    """
    if not authorized:
        raise ValueError(
            "Explicitly authorize transferring the selected intake and development evidence before running the matrix."
        )
    selected_backends = dict(arm_backends or {})
    if selected_backends.keys() - {arm.arm_id for arm in spec.arms}:
        raise ValueError("Backend overrides must identify arms in the matrix.")
    if (training_annotations is None) != (training_annotations_root is None):
        raise ValueError("Supply both the training annotations and their local artifact root.")
    session = engine.load(session_id)
    revision = session.revision
    if expected_revision is not None and expected_revision != revision:
        raise ValueError("The approved intake revision changed. Review it before running the matrix.")
    if authority is not None:
        authority = ExperimentAuthority.model_validate_json(authority.model_dump_json())
        if authority.intent.project_id != session.intent.project_id:
            raise ValueError("The experiment authority must name the project that owns the training examples.")
    brief = engine.brief(session_id, acknowledge_pilot_assumptions=acknowledge_pilot_assumptions) if authority is None else None
    brief_sha256 = hashlib.sha256(brief.model_dump_json().encode("utf-8")).hexdigest() if brief is not None else None

    def check_scope() -> None:
        engine.assert_current_transfer_scope(session)
        if (
            revision != engine.load(session_id).revision
            or session.project_conventions != engine.conventions(session.intent.project_id)
        ):
            raise ValueError("The reviewed intake changed during the experiment matrix.")

    check_scope()
    if brief is not None and brief.revision != revision:
        raise ValueError("The approved intake revision changed. Review it before running the matrix.")
    if brief is not None and (brief.feasibility is None or brief.feasibility.proposal.evidence_mode == "live"):
        raise ValueError("Review a local or replay evidence route for the intake before running the matrix.")
    intent = authority.intent if authority is not None else session.intent
    if intent.require_complete_rows and any(arm.strategy == "single_pass" for arm in spec.arms):
        raise ValueError("The reviewed brief requires complete-row discovery and cannot use a single-pass build.")

    suite = DevelopmentSuite.model_validate_json(development_suite[0].model_dump_json())
    route = brief.feasibility.proposal.evidence_mode if brief and brief.feasibility else intent.evidence_route or "replay"
    validate_replay_route(route, (case.task for case in suite.cases))
    output.mkdir(parents=True, exist_ok=False)
    snapshot = snapshot_replay(development_suite[1], output, strict_shape=True)
    frozen_corpus = snapshot.read_bytes()
    validate_fixed_inputs((case.task for case in suite.cases), frozen_corpus)
    corpus_digest = hashlib.sha256(frozen_corpus).hexdigest()
    record_development_inputs(suite, snapshot, output)
    training_digest = None
    authority_digest = None
    collection = manifest = store = None
    if authority is not None:
        collection, manifest, store = prepare_experiment_corpus(
            engine, session, output / ".training-source", training_annotations, training_annotations_root,
        )
        authority_digest = canonical_digest(authority.model_dump(mode="json"))
        write_study_artifact(output / "experiment-authority.json", authority)
        training_digest = manifest.digest if manifest is not None else canonical_digest([])
        for arm in spec.arms:
            selection = arm.training_selection
            if selection.supervision != "objective" and manifest is None:
                raise ValueError("The matrix requests examples, but its source intake has no approved historical pairs.")
            if selection.supervision != "objective" and authority.product_fields is None:
                raise ValueError("Declare scientific product fields or confirm the output design before masked intake.")
            if selection.max_episodes is not None and manifest is not None and selection.max_episodes > manifest.episode_count:
                raise ValueError("An arm requests more historical examples than are available.")
            if selection.additional_supervision and training_annotations is None:
                raise ValueError("Additional supervision requires a declared episode annotations index.")
    runs = []
    summaries = []

    for arm in spec.arms:
        arm_backend = selected_backends.get(arm.arm_id, backend)
        arm_runs = []
        for replicate in range(1, spec.replicates + 1):
            check_scope()
            selection = arm.training_selection.model_copy(update={"seed": arm.training_selection.seed + replicate - 1})
            relative = Path(arm.arm_id, f"replicate-{replicate:02d}")
            run_output = output / relative
            exposure = None
            exposure_path = run_output / "training-exposure.json"
            trial_engine = engine
            trial_session = session
            learning_view = None
            if authority is not None:
                assert training_digest is not None
                if collection is not None and manifest is not None and store is not None:
                    exposed_collection, exposure = select_training_episodes(
                        collection, manifest, selection, store,
                        isolated_intake=True, product_fields=authority.product_fields, input_fields=authority.historical_input_fields,
                    )
                else:
                    exposed_collection = None
                    exposure = TrainingExposure(dataset_sha256=training_digest, selection=selection, episode_ids=())
                learning_view = PreparedLearningView(exposed_collection, exposure)

            def check_training_scope(path: Path = exposure_path) -> None:
                nonlocal exposure, training_digest
                check_scope()
                if exposure is None and path.is_file():
                    prepared = TrainingExposure.model_validate_json(path.read_bytes())
                    if training_digest is not None and prepared.dataset_sha256 != training_digest:
                        raise ValueError("The historical training dataset changed during the experiment matrix.")
                    exposure = prepared
                    training_digest = prepared.dataset_sha256

            adaptation = _MeteredBackend(arm_backend, arm.max_adaptation_reasoning_calls, check_training_scope)
            options = None if arm.strategy == "single_pass" else (
                DesignReviewOptions() if arm.max_revisions is None else DesignReviewOptions(max_revisions=arm.max_revisions)
            )
            outcome = None
            returned_brief = None
            stop_reason = None
            trial_session_id = None
            try:
                if authority is not None:
                    assert learning_view is not None
                    trial_engine = IsolatedExperimentIntake(
                        output / ".study-intakes" / relative, adaptation, learning_view, authority.intent.output_design,
                    )
                    stop_reason = "intake_blocked"
                    trial_session = trial_engine.begin_authority(authority)
                    trial_session_id = trial_session.session_id
                    trial_session = trial_engine.advance(trial_session_id, authorized=True, expected_revision=trial_session.revision)
                    trial_session = trial_engine.assess_feasibility(
                        trial_session_id, authorized=True, expected_revision=trial_session.revision,
                    )
                stop_reason = "invalid_build"
                outcome, returned_brief = build_guided_workflow(
                    trial_engine, trial_session.session_id, project_name=project_name, authorized=authorized,
                    expected_revision=trial_session.revision,
                    acknowledge_pilot_assumptions=acknowledge_pilot_assumptions, output=run_output, backend=adaptation,
                    design_review_options=options,
                    development_suite=(suite, frozen_corpus) if options is not None else None,
                    candidate_population=arm.candidate_population, hypothesis_strategy=arm.hypothesis_strategy,
                    training_selection=selection if authority is None else None,
                    training_annotations=training_annotations if authority is None else None,
                    training_annotations_root=training_annotations_root if authority is None else None,
                    expected_training_dataset_sha256=training_digest if authority is None else None,
                    record_candidate_issues=False, learning_view=learning_view,
                )
                stop_reason = None
            except TrainingCorpusChangedError:
                raise
            except AdaptationError:
                stop_reason = "adaptation_error"
            except FormulationError:
                stop_reason = "formulation_error"
            except ValueError:
                stop_reason = stop_reason or "invalid_build"
            adaptation_cost = adaptation.cost()
            check_training_scope()
            run_brief_digest = (hashlib.sha256(returned_brief.model_dump_json().encode("utf-8")).hexdigest()
                                if returned_brief is not None else None)
            if brief_sha256 is not None and run_brief_digest is not None and run_brief_digest != brief_sha256:
                raise ValueError("An experiment arm used a different scientific brief.")

            # Use only the locally written design disposition, never backend exception text.
            run_output.mkdir(parents=True, exist_ok=True)
            status: BuildStatus = "build_failed" if outcome is None else "single_pass_draft"
            for artifact in ("induction-review.json", "candidate-archive.json"):
                path = run_output / artifact
                if path.is_file():
                    receipt = json.loads(path.read_bytes())
                    if receipt["status"] != "in_progress":
                        status, stop_reason = receipt["status"], receipt.get("stop_reason")

            evaluation = package_sha256 = configuration_size = None
            if outcome is not None:
                package = outcome.package
                package_sha256 = package_digest(package)
                review = review_candidate_workflow(package)
                configuration_size = ExperimentConfigurationSize(
                    operations=len(review["operations"]) if review is not None else 0,
                    capabilities=len(package.required_capabilities), declarative_rules=len(package.declarative_rules),
                    induced_rules=len(package.induced_scientific_rules),
                )
                if status not in {"scientific_ambiguity", "no_admissible_candidate"}:
                    evaluation_backend = _MeteredBackend(arm_backend, arm.max_evaluation_reasoning_calls, check_scope)
                    score_directory = run_output / "terminal-development"
                    score_directory.mkdir()
                    score_corpus = snapshot_replay(frozen_corpus, score_directory, strict_shape=True)
                    score = evaluate_development_suite(
                        package, suite, score_corpus, output=score_directory, backend=evaluation_backend,
                    )
                    evaluation = ExperimentEvaluation(
                        cost=evaluation_backend.cost(), passed_cases=score["passed_cases"], cases=tuple(score["cases"]),
                        scientific_evaluation=DevelopmentScientificEvaluation.model_validate_json(json.dumps(
                            score["scientific_evaluation"],
                        )) if suite.evaluation is not None else None,
                    )

            check_scope()
            run = ExperimentRun(
                arm_id=arm.arm_id, replicate=replicate, selection_seed=selection.seed, run_directory=relative.as_posix(),
                status=status, stop_reason=stop_reason, training_exposure=exposure, package_sha256=package_sha256,
                intake_session_id=trial_session_id, intake_brief_sha256=run_brief_digest,
                configuration_size=configuration_size, adaptation=adaptation_cost, evaluation=evaluation,
            )
            write_study_artifact(run_output / "result.json", run)
            arm_runs.append(run)
        summaries.append(_summarize(tuple(arm_runs)))
        runs.extend(arm_runs)

    report = ExperimentMatrixReport(
        environment="frozen_fixed_input_development_replay" if route == "local" else "frozen_query_keyed_development_replay",
        session_id=session_id, intake_revision=revision, brief_sha256=brief_sha256,
        authority_sha256=authority_digest,
        exposure_scope="fresh_intake_and_adaptation" if authority is not None else "direct_adaptation_context_after_shared_intake",
        training_dataset_sha256=training_digest,
        development_suite_sha256=hashlib.sha256(suite.model_dump_json().encode("utf-8")).hexdigest(),
        development_corpus_sha256=corpus_digest, spec=spec, runs=tuple(runs), arms=tuple(summaries),
    )
    write_study_artifact(output / "experiment-matrix.json", report)
    return report

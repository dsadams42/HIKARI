import json

import pytest
from pydantic import ValidationError
from test_counterexample_induction import suite
from test_reviewed_induction import FIXTURES, station_extraction
from test_workflow_feasibility import assessment, plan, step

from hikari.application.experiment_matrix import (
    ExperimentMatrixReport,
    ExperimentMatrixSpec,
    run_experiment_matrix,
)
from hikari.backends.mock import MockReasoningBackend
from hikari.initialization.counterexamples import DevelopmentSuite
from hikari.initialization.elicitation import Elicitation, IntakeInput
from hikari.initialization.elicitation_models import IntakeResource


def matrix_spec(*arms, replicates=1):
    return ExperimentMatrixSpec.model_validate_json(json.dumps({"arms": arms, "replicates": replicates}))


def arm(arm_id, supervision="grounded", count=None, *, strategy="single_pass", **kwargs):
    return {"arm_id": arm_id, "strategy": strategy, "training_selection": {
        "supervision": supervision, "max_episodes": count, "seed": 17,
    }, **kwargs}


def prepared_intake(directory, *, observe=lambda _: None, mixed=False, route="replay"):
    def respond(request):
        observe(request)
        identifier = request.request_id
        if "-feasibility-" in identifier:
            if route == "local":
                return plan(step("parse", "document_parsing"), step("read", "evidence_extraction", "parse"),
                            evidence_mode="local")
            return plan(
                step("discover", "information_discovery"), step("fetch", "information_acquisition", "discover"),
                step("parse", "document_parsing", "fetch"), step("read", "evidence_extraction", "parse"),
                evidence_mode="replay",
            )
        if identifier.startswith("adapt-"):
            proposal = {
                "project_summary": "Collect cited station readings.",
                "scientific_objective": "Collect cited temperature readings.",
                "entity_types": ["station"],
                "attribute_definitions": [{"name": "temperature", "description": "Temperature."}],
                "knowledge_assertions": [], "task_variables": [], "conditional_requirements": [],
                "unresolved_requirements": [], "required_capabilities": ["evidence_extraction"],
                "additional_capability_gaps": [],
            }
            return {"adaptation": proposal, "collection_policy": None} if "reviewed_induction" in request.context else proposal
        if identifier.startswith("formulation-"):
            proposal = {
                "project_summary": "Collect cited station readings.",
                "scientific_objectives": ["Collect cited readings."],
                "target_entities": [{"entity_type": "station", "description": "Monitoring station."}],
                "attributes": [{"attribute_id": "temperature", "description": "Temperature.",
                                "json_type": "number", "required": True}],
                "evidence_requirements": ["Cite each reading."], "source_categories": ["Field reports"],
                "search_terminology": ["station"], "validation_requirements": ["Confirm a scoped citation."],
                "methodology_alternatives": [{"alternative_id": choice, "description": choice, "tradeoffs": [choice]}
                                             for choice in ("direct", "abstain")],
                "required_capabilities": ["evidence_extraction"],
            }
            return {"formulation": proposal, "collection_policy": None} if "reviewed_induction" in request.context else proposal
        if identifier.startswith("methods-"):
            return {"summary": "Find and cite station readings.", "domain_summary": "Station field reports.",
                    "geographic_search": "not_material",
                    "collection_requirement": "single_pass_or_unspecified", "modules": [{
                        "module_id": "direct", "purpose": "Read the source.", "capabilities": ["evidence_extraction"],
                        "inputs": ["Report"], "outputs": ["Reading"], "failure_behavior": "Abstain.", "source_ids": [],
                        "checks": [{"check_id": "source", "scenario": "Reported reading.",
                                    "expected": "Cite the source."}],
                    }]}
        if identifier.startswith("critique-"):
            failed = [entry for entry in request.context["development_evaluation"]["cases"] if not entry["passed"]]
            return {"checks": [{"check_id": "source", "disposition": "satisfied", "reason": "Cited.",
                                "references": ["graph:compiled"]}],
                    **({"counterexamples": [{"case": entry["case"], "cause": "Unverified output.",
                                             "revision": "Check the cited evidence."} for entry in failed]} if failed else {})}
        if identifier.startswith(("extract-", "semantic-validation-")):
            return station_extraction(request)
        return assessment()

    backend = MockReasoningBackend(respond)
    engine = Elicitation(directory, backend)
    session = engine.start(IntakeInput(
        project_id="stations", workflow_id="readings", objective="Collect cited temperature readings.",
    ))
    for index in range(3):
        task = {"location": f"Historical station {index}"}
        product = f"temperature,source_url\n{index},https://historical.example/{index}\n"
        if mixed:
            task["procedure"] = "EMBEDDED-PROCEDURE-CANARY"
            product = f"temperature,review_status,source_url\n{index},EMBEDDED-REVIEW-CANARY,https://historical.example/{index}\n"
        for kind, extension, content in (
            ("input", "json", json.dumps(task).encode()),
            ("output", "csv", product.encode()),
        ):
            session = engine.attach(session.session_id, IntakeResource(
                name=f"historical-{kind}-{index}.{extension}", roles=(f"historical_{kind}",),
                pair=f"station-{index}", transfer_allowed=True,
            ), content)
    session = engine.advance(session.session_id, authorized=True)
    session = engine.set_evidence_route(session.session_id, route, revision=session.revision)
    session = engine.assess_feasibility(session.session_id, authorized=True)
    return engine, session, backend


def run_matrix(output, spec, engine, session, backend, *, cases=None, corpus=None, authorized=True):
    cases = cases or suite().model_copy(update={"cases": suite().cases[:1]})
    return run_experiment_matrix(
        spec, engine=engine, session_id=session.session_id, project_name="Fixture stations", output=output,
        backend=backend, authorized=authorized, acknowledge_pilot_assumptions=False,
        expected_revision=session.revision, development_suite=(cases, corpus or FIXTURES / "station-replay.json"),
    )


def test_matrix_distinguishes_fixed_inputs_and_execution_repeats(tmp_path):
    engine, session, backend = prepared_intake(tmp_path / "intake", route="local")
    data = suite().model_dump(mode="json")
    data["cases"] = data["cases"][:1]
    data["cases"][0]["task"] = {"fixed_source_uris": ["https://station.example/temperature"]}
    data["evaluation"] = {"execution_replicates": 2, "minimum_completion_rate": 1}
    spec = matrix_spec(arm("reflective", strategy="reflective", max_revisions=0))
    report = run_matrix(tmp_path / "matrix", spec, engine, session, backend,
                        cases=DevelopmentSuite.model_validate_json(json.dumps(data)))
    assert report.environment == "frozen_fixed_input_development_replay"
    assert report.spec.replicates == 1
    run, = report.runs
    assert run.evaluation is not None
    assert run.evaluation.scientific_evaluation is not None
    assert run.evaluation.scientific_evaluation.execution_replicates == 2
    assert run.evaluation.scientific_evaluation.completion_rate == 1
    assert run.evaluation.scientific_evaluation.cost.provider_requests == 0


def test_matrix_repeats_matched_subsets_and_keeps_training_cost_separate(tmp_path):
    requests = []
    engine, session, backend = prepared_intake(tmp_path / "intake", observe=requests.append)
    requests.clear()
    corpus = tmp_path / "mutable-replay.json"
    corpus.write_bytes((FIXTURES / "station-replay.json").read_bytes())
    original_reason = backend.reason

    def reason(request):
        corpus.write_text("source changed after snapshot", encoding="utf-8")
        return original_reason(request)

    backend.reason = reason
    spec = matrix_spec(arm("one-product", "products", 1), arm("one-grounded", count=1),
                       arm("two-products", "products", 2), replicates=2)
    output = tmp_path / "matrix"
    matrix = run_matrix(output, spec, engine, session, backend, corpus=corpus)

    assert matrix == ExperimentMatrixReport.model_validate_json((output / "experiment-matrix.json").read_bytes())
    assert matrix.partition == "development" and matrix.independent_evaluation is False
    assert matrix.intake_revision == session.revision == engine.load(session.session_id).revision
    assert len(matrix.runs) == 6 and all(run.status == "single_pass_draft" for run in matrix.runs)
    assert len({run.run_directory for run in matrix.runs}) == 6
    assert all((output / run.run_directory / "result.json").is_file() for run in matrix.runs)
    runs = {(run.arm_id, run.replicate): run for run in matrix.runs}
    for replicate in (1, 2):
        products, grounded, larger = (runs[(key, replicate)] for key in ("one-product", "one-grounded", "two-products"))
        assert products.training_exposure.selection.seed == 16 + replicate
        assert products.training_exposure.episode_ids == grounded.training_exposure.episode_ids
        assert set(products.training_exposure.episode_ids) < set(larger.training_exposure.episode_ids)
        assert products.training_exposure.dataset_sha256 == grounded.training_exposure.dataset_sha256
    assert all(run.adaptation.reasoning_attempts > 0 and run.evaluation.cost.reasoning_attempts > 0 for run in matrix.runs)
    assert all(run.evaluation.passed_cases == 1 and run.evaluation.cases[0].provider_requests > 0 for run in matrix.runs)
    assert all(summary.evaluated_replicates == 2 for summary in matrix.arms)
    adapt_requests = [request for request in requests if request.request_id.startswith("adapt-")]
    assert len(adapt_requests) == 6
    for request in adapt_requests:
        choices = request.output_schema["properties"]["required_capabilities"]["items"]["enum"]
        assert choices == list(request.project_knowledge["selectable_capability_ids"])
        assert "document_parsing" in choices
    assert "historical.example" not in adapt_requests[0].model_dump_json()
    with pytest.raises(FileExistsError):
        run_matrix(output, spec, engine, session, backend)


def test_matrix_compares_objective_only_reflective_and_candidate_development_without_disclosing_labels(tmp_path):
    requests = []
    engine, session, backend = prepared_intake(tmp_path / "intake", observe=requests.append)
    requests.clear()
    case = suite().cases[0].model_dump(mode="json")
    case["expectations"].append({
        **case["expectations"][0], "attribute_id": "private-label-field", "value": 906714,
        "citations": [{"source_uri": "https://private-label.example/", "quote": "private-label-secret"}],
    })
    cases = suite().model_validate_json(json.dumps({"partition": "development", "cases": [case]}))
    matrix = run_matrix(tmp_path / "matrix", matrix_spec(
        arm("objective", "objective"), arm("reflective", strategy="reflective", max_revisions=0),
        arm("population-two", strategy="candidate", candidate_population=2, max_revisions=0),
    ), engine, session, backend, cases=cases)

    objective, reflective, population = matrix.runs
    assert objective.training_exposure.episode_ids == ()
    assert objective.adaptation.reasoning_attempts < reflective.adaptation.reasoning_attempts
    assert reflective.status == "blocked"
    assert population.status == "no_admissible_candidate"
    assert population.evaluation is None
    assert [check.code for check in objective.evaluation.cases[0].failures] == ["missing_workflow_field"]
    assert (tmp_path / "matrix" / population.run_directory / "candidate-archive.json").is_file()
    for request in requests:
        outbound = request.model_dump_json()
        assert "private-label-" not in outbound and "906714" not in outbound
    report_text = (tmp_path / "matrix" / "experiment-matrix.json").read_text(encoding="utf-8")
    assert "private-label-" not in report_text and "906714" not in report_text


def test_matrix_rejects_unauthorized_or_unbounded_plans_before_output(tmp_path):
    with pytest.raises(ValidationError):
        matrix_spec(arm("../invalid"))
    with pytest.raises(ValidationError):
        matrix_spec(arm("same"), arm("same"))
    with pytest.raises(ValidationError):
        matrix_spec(arm("single", max_revisions=1))
    with pytest.raises(ValidationError):
        matrix_spec(*[arm(f"arm-{index}") for index in range(12)], replicates=3)
    engine, session, backend = prepared_intake(tmp_path / "intake")
    output = tmp_path / "uncreated"
    with pytest.raises(ValueError, match="authorize"):
        run_matrix(output, matrix_spec(arm("single")), engine, session, backend, authorized=False)
    assert not output.exists()


def test_matrix_records_budget_failures_and_keeps_other_treatments_running(tmp_path):
    engine, session, backend = prepared_intake(tmp_path / "intake")
    matrix = run_matrix(tmp_path / "matrix", matrix_spec(
        arm("bounded-adaptation", max_adaptation_reasoning_calls=1),
        arm("bounded-evaluation", "objective", max_evaluation_reasoning_calls=1),
        arm("population-two", strategy="candidate", candidate_population=2, max_revisions=0),
    ), engine, session, backend)

    bounded_adaptation, bounded_evaluation, population = matrix.runs
    assert bounded_adaptation.status == "build_failed"
    assert bounded_adaptation.adaptation.reasoning_attempts == bounded_adaptation.adaptation.blocked_requests == 1
    assert bounded_adaptation.stop_reason == "adaptation_error"
    assert bounded_evaluation.evaluation.cost.reasoning_attempts == bounded_evaluation.evaluation.cost.blocked_requests == 1
    assert population.status == "selected"
    assert population.evaluation.passed_cases == 1
    assert population.configuration_size.operations > 0
    assert matrix.arms[0].mean_development_case_pass_rate is None


def test_matrix_stops_before_transferring_tasks_for_a_changed_intake(tmp_path):
    engine, session, backend = prepared_intake(tmp_path / "intake")
    output = tmp_path / "matrix"
    original_reason = backend.reason
    attempts = []

    def reason(request):
        attempts.append(request.request_id)
        engine.revise(session.session_id, objective="A new scientific objective.", downstream_use="", context="")
        return original_reason(request)

    backend.reason = reason
    with pytest.raises(ValueError, match=r"intake.*changed"):
        run_matrix(output, matrix_spec(arm("first"), arm("second")), engine, session, backend)
    assert len(attempts) == 1
    assert not (output / "second").exists()
    assert not (output / "experiment-matrix.json").exists()


def test_matrix_accepts_a_different_backend_for_an_arm_and_records_both(tmp_path):
    engine, session, backend = prepared_intake(tmp_path / "intake")
    alternate = MockReasoningBackend(lambda _: {})

    def reason(request):
        response = backend.reason(request)
        return response.model_copy(update={
            "backend_version": "alternate-fixture", "backend_configuration": {"model": "alternate-model"},
        })

    alternate.reason = reason
    cases = suite().model_copy(update={"cases": suite().cases[:1]})
    spec = matrix_spec(arm("default"), arm("alternate"))
    matrix = run_experiment_matrix(
        spec, engine=engine, session_id=session.session_id, project_name="Fixture stations", authorized=True,
        acknowledge_pilot_assumptions=False, output=tmp_path / "matrix", backend=backend,
        arm_backends={"alternate": alternate}, development_suite=(cases, FIXTURES / "station-replay.json"),
    )
    default, changed = matrix.runs
    assert default.adaptation.backends[0].version == default.evaluation.cost.backends[0].version == "deterministic-v1"
    assert changed.adaptation.backends[0].model == changed.evaluation.cost.backends[0].model == "alternate-model"
    assert changed.adaptation.reported_reasoning_calls == changed.adaptation.reasoning_attempts


def test_intake_experiment_cli_uses_the_same_matrix_runner(tmp_path, capsys):
    from hikari.cli import main

    intake = tmp_path / "intake"
    _, session, backend = prepared_intake(intake)
    spec = tmp_path / "matrix-spec.json"
    spec.write_text(matrix_spec(arm("objective", "objective")).model_dump_json(), encoding="utf-8")
    cases = tmp_path / "labels.json"
    cases.write_text(suite().model_copy(update={"cases": suite().cases[:1]}).model_dump_json(), encoding="utf-8")
    destination = tmp_path / "matrix"
    command = [
        "intake", "--workspace", str(intake), "experiment", session.session_id, "--spec", str(spec),
        "--project-name", "Fixture stations", "--output", str(destination),
        "--development-suite", str(cases), "--development-replay", str(FIXTURES / "station-replay.json"),
    ]
    assert main(command, reasoning_backend=backend) == 1
    denied = capsys.readouterr()
    assert "authorize" in denied.err and not destination.exists()
    assert main([*command, "--authorize-external-transfer"], reasoning_backend=backend) == 0
    output = ExperimentMatrixReport.model_validate_json(capsys.readouterr().out)
    assert output.runs[0].evaluation.passed_cases == 1
    assert output == ExperimentMatrixReport.model_validate_json((destination / "experiment-matrix.json").read_bytes())


def test_matrix_rejects_changed_supervision_before_second_arm_reasoning(tmp_path):
    from hikari.demonstrations.episode_selection import TrainingCorpusChangedError
    from hikari.demonstrations.episodes import EpisodeAnnotations

    requests = []
    engine, session, backend = prepared_intake(tmp_path / "intake", observe=requests.append)
    requests.clear()
    task, product = session.resources[:2]
    directory = tmp_path / "sidecars" / "station-zero"
    directory.mkdir(parents=True)
    correction = directory / "correction.md"
    correction.write_text("Choose the report for the same station.", encoding="utf-8")
    annotations = EpisodeAnnotations.model_validate({"episodes": [{
        "source_folder": directory.name, "task_sha256": task.sha256, "product_sha256": product.sha256,
        "supervision": [{"path": correction.name, "kind": "correction", "origin": "expert_supplied"}],
    }]})
    original_reason = backend.reason

    def reason(request):
        if request.request_id.startswith("adapt-"):
            assert "Choose the report for the same station." in request.model_dump_json()
            correction.write_text("This version changes guidance during the study.", encoding="utf-8")
        return original_reason(request)

    backend.reason = reason
    first = arm("first")
    first["training_selection"]["additional_supervision"] = ["correction"]
    with pytest.raises(TrainingCorpusChangedError, match="changed during the experiment"):
        run_experiment_matrix(
            matrix_spec(first, arm("second")), engine=engine, session_id=session.session_id,
            project_name="Fixture stations", output=tmp_path / "matrix", backend=backend,
            authorized=True, acknowledge_pilot_assumptions=False,
            development_suite=(suite(), FIXTURES / "station-replay.json"),
            training_annotations=annotations, training_annotations_root=directory.parent,
        )
    assert sum(request.request_id.startswith("adapt-") for request in requests) == 1


def test_isolated_matrix_masks_supervision_before_intake_and_never_reuses_old_assessment(tmp_path):
    from hikari.application.isolated_intake import ExperimentAuthority
    from hikari.backends.base import ReasoningBackend
    from hikari.demonstrations.episodes import EpisodeAnnotations

    requests = {"blind": [], "products": [], "corrective": []}
    engine, session, backend = prepared_intake(tmp_path / "intake", mixed=True)
    task, product = session.resources[:2]
    sidecars = tmp_path / "extras"
    folder = sidecars / "station-zero"
    folder.mkdir(parents=True)
    (folder / "correction.md").write_text("CORRECTION-CANARY Prefer the same station identifier.", encoding="utf-8")
    (folder / "trajectory.md").write_text("TRAJECTORY-CANARY Original human action record.", encoding="utf-8")
    annotations = EpisodeAnnotations.model_validate({"episodes": [{
        "source_folder": folder.name, "task_sha256": task.sha256, "product_sha256": product.sha256,
        "supervision": [{"path": "correction.md", "kind": "correction", "origin": "expert_supplied"},
                        {"path": "trajectory.md", "kind": "trajectory", "origin": "observed"}],
    }]})
    # This metadata was approved in the original intake. An independent arm must still never reuse it.
    session = engine.attach(session.session_id, IntakeResource(name="old-context.md", roles=("context",),
                             transfer_allowed=True), b"UNSEALED-INTAKE-CANARY")

    class RecordingBackend(ReasoningBackend):
        def __init__(self, captured):
            self.captured = captured

        def reason(self, request):
            self.captured.append(request)
            return backend.reason(request)

    corrected = arm("corrective", "products", strategy="reflective", max_revisions=1)
    corrected["training_selection"]["additional_supervision"] = ["correction"]
    result = run_experiment_matrix(
        matrix_spec(arm("blind", "objective"), arm("products", "products", 1), corrected),
        engine=engine, session_id=session.session_id, project_name="Fixture stations", output=tmp_path / "matrix",
        backend=backend, arm_backends={name: RecordingBackend(values) for name, values in requests.items()},
        authorized=True, acknowledge_pilot_assumptions=False,
        development_suite=(suite().model_copy(update={"cases": suite().cases[:1]}), FIXTURES / "station-replay.json"),
        authority=ExperimentAuthority(
            intent=session.intent.model_copy(update={"context": "FIXED-SCIENCE-CANARY"}),
            historical_input_fields=("location",), historical_product_fields=("temperature",),
        ),
        training_annotations=annotations, training_annotations_root=sidecars,
    )
    assert result.exposure_scope == "fresh_intake_and_adaptation"
    for name, calls in requests.items():
        intake = next(request for request in calls if "-round-" in request.request_id)
        assert "FIXED-SCIENCE-CANARY" in intake.model_dump_json()
        serialized = "\n".join(request.model_dump_json() for request in calls)
        assert result.training_dataset_sha256 not in serialized
        assert "UNSEALED-INTAKE-CANARY" not in serialized and "TRAJECTORY-CANARY" not in serialized
        assert all(marker not in serialized for marker in ("EMBEDDED-PROCEDURE-CANARY", "EMBEDDED-REVIEW-CANARY", session.session_id))
        assert "historical.example" not in serialized
        assert ("Historical station" in serialized) == (name != "blind")
        assert ("CORRECTION-CANARY" in serialized) == (name == "corrective")
    assert result.runs[0].training_exposure.episode_ids == ()
    assert result.runs[1].training_exposure.episode_ids[0] in result.runs[2].training_exposure.episode_ids
    for stage in ("methods-", "critique-"):
        observed = next(request for request in requests["corrective"] if request.request_id.startswith(stage))
        assert "CORRECTION-CANARY" in observed.model_dump_json()
    for request in requests["corrective"]:
        if request.request_id.startswith("extract-"):
            assert "CORRECTION-CANARY" not in request.model_dump_json()

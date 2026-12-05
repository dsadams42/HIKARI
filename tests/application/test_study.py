from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path

import pytest

from hikari.application.study import capture_study_review, capture_study_run
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ScientificTask
from hikari.core.contracts import AgentDefinition, ExecutionBudget, ReasoningRequest
from hikari.evaluation.matching import MatchingConfig
from hikari.evaluation.study import (
    ExternalTreatmentCapture,
    StudyApproval,
    StudyCapture,
    StudyCorpus,
    StudyModelConfiguration,
    StudyRecords,
    StudyReviewDecision,
    StudyReviewPlan,
    StudyRunSpec,
    StudySource,
)
from hikari.evaluation.study_scoring import ReferenceTask, StudyReferences, score_study_runs
from hikari.projects.models import ProjectPackage
from hikari.validation.models import ScientificValidationPolicy


_SCHEMA = {
    "type": "object",
    "properties": {"entity_id": {"type": "string"}, "value": {"type": "number"}},
    "required": ["entity_id", "value"],
    "additionalProperties": False,
}


def _spec(treatment="t3_learned_package", route="compiled", replicate=1, **overrides):
    package = ProjectPackage(
        package_version="1.0.0", project_id="station-measurement",
        name="Station measurement", objective="Extract the reported measurement",
        required_capabilities=("information_discovery", "information_acquisition", "evidence_extraction", "scientific_validation"),
        ontology={"entity_types": ["station"]}, output_schema=_SCHEMA,
        agents=(AgentDefinition(
            agent_id="extractor", purpose="Extract a value", instructions="Cite the evidence.",
            capabilities=("evidence_extraction",), completion_criteria=("Return cited draft values.",),
        ),),
        validation_policy=ScientificValidationPolicy(
            policy_id="study-check", version="1.0.0", semantic_validation_required=False,
        ),
    )
    data = {
        "experiment_id": "controlled-study",
        "comparison": "practical",
        "treatment": treatment,
        "route": route,
        "replicate": replicate,
        "framework_version": "audited-tree",
        "framework_digest": "b" * 64,
        "task": ScientificTask(task_id="station-a", objective="Read station A's value", parameters={}),
        "corpus": StudyCorpus(
            corpus_id="fixed-corpus", preparer="preparer", scope="Only station A",
            declaration="Frozen evidence satisfies discovery and acquisition.",
            sources=(StudySource(uri="synthetic://station-a", text="Station A reported 4.5 mg/L."),),
        ),
        "output_schema": _SCHEMA,
        "model_configuration": StudyModelConfiguration(backend="mock", version="deterministic-v1"),
        "budget": ExecutionBudget(max_reasoning_calls=2),
        "package": package if route == "compiled" or treatment in ("t3_learned_package", "t5_explicit_rule_reference") else None,
        "approval": StudyApproval(actor="scientist", rationale="Supervised synthetic software check.") if route == "compiled" else None,
        "demonstrations": ({"input": {"station": "B"}, "outputs": [{"value": 7.5}]},) if treatment == "t2_raw_demonstrations" else (),
    }
    return StudyRunSpec(**(data | overrides))


def _backend(*, observation_variants: tuple[dict[str, str], ...] = ()):
    def response(request: ReasoningRequest) -> dict:
        assert "references" not in request.context
        if request.request_id.startswith("extract-"):
            evidence_id = request.context["evidence_fragments"][0]["fragment_id"]
            wire = {
                "observation_id": "value",
                "entity_id": "station-a", "entity_type": "station",
                "entity_label": "Station A", "attribute_id": "value",
                "value_json": "4.5", "unit": "mg/L",
                "evidence_fragment_ids": [evidence_id], "missing_reason": "",
                "conflict_group": "", "geographic_context_json": "{}",
                "temporal_context_json": "{}", "scientific_context_json": "{}",
            }
            allowed = request.output_schema["properties"]["observations"]["items"]["properties"]
            return {"observations": [
                {key: val for key, val in (wire | variant).items() if key in allowed}
                for variant in observation_variants or ({},)
            ]}
        evidence_id = request.context["evidence"][0]["fragment_id"]
        return {
            "records": [{"entity_id": "station-a", "value": 4.5, "evidence_fragment_ids": [evidence_id]}],
            "abstention_keys": [],
        }

    return MockReasoningBackend(response)


def test_compiled_and_direct_replicates_score_separately(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    learned = _spec()
    paths = [
        capture_study_run(learned, runtime, backend=_backend()),
        capture_study_run(_spec(replicate=2), runtime, backend=_backend()),
        capture_study_run(_spec("t5_explicit_rule_reference"), runtime, backend=_backend()),
        capture_study_run(_spec("t2_raw_demonstrations", "bounded_codex"), runtime, backend=_backend()),
    ]
    assert len({path.parent for path in paths}) == 4
    draft_bytes = paths[0].read_bytes()
    initial = StudyCapture.model_validate_json(draft_bytes)
    assert initial.state == "requires_human_input", initial.failures
    assert initial.draft.schema_valid == 1
    assert initial.draft.records[0]["value"] == 4.5
    assert initial.reasoning_calls == 1
    assert initial.actual_backend_versions == ("deterministic-v1",)
    execution = json.loads((paths[0].parent / "workflow.json").read_bytes())
    assert set(execution["fixed_evidence"]["satisfied_capabilities"]) >= {
        "information_discovery", "information_acquisition",
    }
    assert any(item["capability_id"] == "scientific_validation"
               for item in execution["workflow"]["workflow"]["operations"])

    obs = json.loads((paths[0].parent / "draft-observations.json").read_bytes())["observations"]
    observation_id = obs[0]["observation"]["observation_id"]
    review_path = capture_study_review(paths[0].parent, StudyReviewPlan(
        reviewer_id="reviewer", decisions=(StudyReviewDecision(
            observation_id=observation_id, action="accept", rationale="Confirmed the cited fixture.",
        ),),
    ))
    review_capture = json.loads(review_path.read_bytes())
    assert review_capture["workflow_state"] == "completed"
    assert review_capture["remaining_review_observation_ids"] == []
    assert paths[0].read_bytes() == draft_bytes
    with pytest.raises(FileExistsError):
        capture_study_run(learned, runtime, backend=_backend())
    assert paths[0].read_bytes() == draft_bytes

    references = StudyReferences(experiment_id=learned.experiment_id, tasks=(ReferenceTask(
        task_id=learned.task.task_id,
        matching=MatchingConfig(key_fields=("entity_id",), evaluated_fields=("value",)),
        records=({
            "entity_id": "station-a", "value": 4.5,
            "evidence_fragment_ids": [learned.corpus.fragments()[0]["fragment_id"]],
        },),
    ),))
    report = score_study_runs(paths, references, tmp_path / "evaluator-only" / "scores.json")
    assert len(report.runs) == 4
    assert [item.identity.replicate for item in report.runs] == [1, 2, 1, 1]
    assert all(item.draft.metrics.correct_coverage == 1 for item in report.runs)
    assert all(item.draft.metrics.provenance_completeness == 1 for item in report.runs)
    assert report.runs[0].reviewed.metrics.correct_coverage == 1
    assert report.runs[1].reviewed is None


@pytest.mark.parametrize('semantics,expected_counts,assessed_correctness', [
    ('exact', (1, 0), 1 / 3), ('partial', (0, 1), 0.5),
])
def test_study_reports_unlisted_records_using_declared_reference_completeness(
    tmp_path: Path, semantics: str, expected_counts: tuple[int, int], assessed_correctness: float,
) -> None:
    spec = _spec()
    path = capture_study_run(spec, tmp_path / 'runtime', backend=_backend(observation_variants=(
        {'observation_id': 'first'},
        {'observation_id': 'second', 'entity_id': 'station-b', 'entity_label': 'Station B'},
        {'observation_id': 'third', 'entity_id': 'station-c', 'entity_label': 'Station C', 'value_json': '5.0'},
    )))
    references = StudyReferences(experiment_id=spec.experiment_id, tasks=(ReferenceTask(
        task_id=spec.task.task_id,
        matching=MatchingConfig(key_fields=('entity_id',), evaluated_fields=('value',)),
        records=({'entity_id': 'station-a', 'value': 4.5}, {'entity_id': 'station-c', 'value': 6.0}),
        reference_semantics=semantics,
    ),))
    result = score_study_runs((path,), references, tmp_path / 'evaluator/scores.json').runs[0]
    assert result.reference_semantics == semantics
    assert (result.draft.unexpected_record_count, result.draft.unassessed_record_count) == expected_counts
    assert result.draft.assessed_record_correctness == assessed_correctness
    assert result.draft.metrics.record_correctness == 0.5
    assert result.draft.metrics.correct_coverage == 0.5


def test_study_scores_correlated_alternatives_and_field_intervals(tmp_path: Path) -> None:
    schema = _SCHEMA | {
        'properties': _SCHEMA['properties'] | {'unit': {'type': 'string'}},
        'required': [*_SCHEMA['required'], 'unit'],
    }
    spec = _spec('t1_schema_only', 'bounded_codex', output_schema=schema)
    reviewer = {'kind': 'expert_adjudicated', 'reference_id': 'private-adjudication-study', 'reviewer_id': 'evaluator'}

    def response(request: ReasoningRequest) -> dict:
        assert 'private-adjudication-study' not in request.model_dump_json()
        fragment = request.context['evidence'][0]['fragment_id']
        return {'records': [
            {'entity_id': station, 'value': value, 'unit': unit, 'evidence_fragment_ids': [fragment]}
            for station, value, unit in (
                ('station-a', 4.5, 'mg/L'), ('station-b', 4.5, 'ug/L'),
                ('station-c', 3.9, 'mg/L'), ('station-d', 7, 'mg/L'), ('station-e', 5, 'mg/L'),
            )
        ], 'abstention_keys': []}

    path = capture_study_run(spec, tmp_path / 'runtime', backend=MockReasoningBackend(response))
    fragment_id = spec.corpus.fragments()[0]['fragment_id']
    task_data = {
        'task_id': spec.task.task_id,
        'matching': {'key_fields': ['entity_id'], 'evaluated_fields': ['value', 'unit']},
        'records': [
            {'entity_id': station, 'value': 4, 'unit': 'mg/L', 'evidence_fragment_ids': [fragment_id]}
            for station in ('station-a', 'station-b', 'station-c', 'station-d')
        ],
        'reference_semantics': 'partial',
        'record_criteria': [
            {'kind': 'set_valued', 'key': [station], 'alternatives': [
                {'value': 4.5}, {'value': 4500, 'unit': 'ug/L'},
            ]}
            for station in ('station-a', 'station-b')
        ] + [
            {'kind': 'constraint_based', 'key': [station], 'intervals': {'value': {'minimum': 3.9, 'maximum': 4.1}}}
            for station in ('station-c', 'station-d')
        ],
        'reference_authority': reviewer,
    }
    references = StudyReferences.model_validate({'experiment_id': spec.experiment_id, 'tasks': [task_data]})
    score = score_study_runs((path,), references, tmp_path / 'evaluator/scores.json').runs[0]
    assert score.reference_authority.model_dump(mode='json') == reviewer
    assert score.draft.metrics.record_correctness == 0.5
    assert score.draft.metrics.field_correctness == 0.75
    assert score.draft.metrics.correct_coverage == 0.5
    assert score.draft.metrics.unsupported_observation_rate == 0.4
    assert score.draft.unassessed_record_count == 1

    with pytest.raises(ValueError, match='a reference authority'):
        ReferenceTask.model_validate({key: value for key, value in task_data.items() if key != 'reference_authority'})
    with pytest.raises(ValueError, match='existing reference record'):
        ReferenceTask.model_validate(task_data | {'record_criteria': [
            {'kind': 'constraint_based', 'key': ['station-e'], 'intervals': {'value': {'maximum': 4.1}}},
        ]})


def test_capture_preserves_reasoning_failure_and_attempted_budget(tmp_path: Path) -> None:
    def fail(_request: ReasoningRequest) -> dict:
        raise TimeoutError("bounded reasoning timeout")

    path = capture_study_run(
        _spec("t1_schema_only", "bounded_codex"), tmp_path, backend=MockReasoningBackend(fail),
    )
    capture = StudyCapture.model_validate_json(path.read_bytes())
    assert capture.state == "failed"
    assert capture.reasoning_calls == 1
    assert capture.failures == ("TimeoutError: bounded reasoning timeout",)
    assert (path.parent / "reasoning/001.request.json").exists()


@pytest.mark.parametrize("second_field", ["value", "other-value"])
def test_study_fails_closed_on_multiple_measurements_for_one_record_key(
    tmp_path: Path, second_field: str,
) -> None:
    spec = _spec()
    path = capture_study_run(spec, tmp_path / "runtime", backend=_backend(observation_variants=(
        {"observation_id": "first", "temporal_context_json": '{"year": 2024}'},
        {
            "observation_id": "second", "attribute_id": second_field,
            "temporal_context_json": '{"year": 2025}', "value_json": "5.0",
        },
    )))
    capture = StudyCapture.model_validate_json(path.read_bytes())
    assert capture.state == "requires_human_input"
    assert capture.draft.records == ()
    assert capture.draft.unprojected_observation_count == 2
    assert capture.draft.diagnostics[0].startswith("station-a:")
    trace = json.loads((path.parent / "draft-observations.json").read_bytes())["observations"]
    assert {item["observation"]["temporal_context"]["year"] for item in trace} == {2024, 2025}

    references = StudyReferences(experiment_id=spec.experiment_id, tasks=(ReferenceTask(
        task_id=spec.task.task_id,
        matching=MatchingConfig(key_fields=("entity_id",), evaluated_fields=("value",)),
        records=({"entity_id": "station-a", "value": 4.5},),
    ),))
    result = score_study_runs((path,), references, tmp_path / "evaluator" / "scores.json").runs[0].draft
    assert result.metrics is None
    assert result.unprojected_observation_count == 2
    assert "projection is incomplete" in result.error


def test_partial_study_review_captures_decisions_without_closing_gate(tmp_path: Path) -> None:
    path = capture_study_run(_spec(), tmp_path, backend=_backend(observation_variants=(
        {"observation_id": "first"},
        {"observation_id": "second", "entity_id": "station-b", "entity_label": "Station B"},
    )))
    draft_bytes = path.read_bytes()
    observations = json.loads((path.parent / "draft-observations.json").read_bytes())["observations"]
    by_entity = {
        item["observation"]["entity_id"]: item["observation"]["observation_id"] for item in observations
    }
    reviewed = capture_study_review(path.parent, StudyReviewPlan(
        reviewer_id="reviewer", decisions=(StudyReviewDecision(
            observation_id=by_entity["station-a"], action="accept", rationale="Confirmed the fixture.",
        ),),
    ))
    report = json.loads(reviewed.read_bytes())
    assert [item["entity_id"] for item in report["reviewed"]["records"]] == ["station-a"]
    assert not (path.parent / "reviewed-workflow.json").exists()
    assert report["workflow_state"] == "requires_human_input"
    assert report["remaining_review_observation_ids"] == [by_entity["station-b"]]
    assert path.read_bytes() == draft_bytes


def test_holdout_refuses_readable_evaluator_canary(tmp_path: Path) -> None:
    canary = tmp_path / "evaluator-only" / "canary"
    canary.parent.mkdir()
    canary.write_bytes(b"random synthetic canary")
    spec = _spec(
        "t1_schema_only", "bounded_codex", partition="holdout",
        evaluator_canary_digest=sha256(canary.read_bytes()).hexdigest(),
    )
    with pytest.raises(PermissionError, match="can open"):
        capture_study_run(spec, tmp_path / "runtime", backend=_backend(), evaluator_canary=canary)
    with pytest.raises(ValueError, match="OS-level"):
        capture_study_run(spec, tmp_path / "runtime", backend=_backend())
    assert not (tmp_path / "runtime").exists()


def test_imported_external_capture_is_matched_to_declared_task_and_corpus(tmp_path: Path) -> None:
    controlled = _spec()
    capture = ExternalTreatmentCapture(
        implementation_version="oasis-sha", source_artifact_sha256="d" * 64,
        original_run_id="archived-run", task_id=controlled.task.task_id,
        corpus_digest=controlled.corpus.digest, state="partial",
        draft=StudyRecords(
            records=({"entity_id": "station-a", "value": 4.5},),
            abstention_keys=(("station-b",),),
        ),
    )
    spec = _spec("t0_external_reference", "captured_external", external_capture=capture, model_configuration=None)
    path = capture_study_run(spec, tmp_path)
    result = StudyCapture.model_validate_json(path.read_bytes())
    assert result.state == "partial" and result.recorded_run_id == "archived-run"
    assert result.draft.abstention_keys == (("station-b",),)
    with pytest.raises(ValueError, match="match the study task and corpus"):
        _spec("t0_external_reference", "captured_external", external_capture=capture.model_copy(update={"corpus_digest": "f" * 64}))

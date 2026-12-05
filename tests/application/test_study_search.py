"""Exercise the frozen-corpus tool-using baseline with an injected backend."""

import json

import pytest
from pydantic import ValidationError
from test_study import _spec

from hikari.application.study import capture_study_run
from hikari.backends.mock import MockReasoningBackend
from hikari.core.contracts import ExecutionBudget
from hikari.evaluation.matching import MatchingConfig
from hikari.evaluation.study import StudyCapture, StudyModelConfiguration, StudySource
from hikari.evaluation.study_scoring import (
    ReferenceTask,
    StudyReferences,
    score_study_runs,
)


def test_tool_using_few_shot_baseline_searches_unseen_queries_and_records_exposure(tmp_path):
    base = _spec("t2_raw_demonstrations", "bounded_codex")
    first = StudySource(uri="synthetic://moraine-report", text="Moraine pool: depth 4.5 m.")
    distractor = StudySource(uri="synthetic://rainfall", text="Rainfall totals were 10 mm.")
    config = StudyModelConfiguration(backend="mock", version="deterministic-v1", tool_permissions=("search_corpus",))
    spec = _spec("t2_raw_demonstrations", "search_corpus", model_configuration=config,
                 corpus=base.corpus.model_copy(update={"sources": (first, distractor)}),
                 budget=ExecutionBudget(max_reasoning_calls=3, max_tool_calls=2, timeout_seconds=7))
    seen = []

    def response(request):
        seen.append(request.context)
        assert request.budget.timeout_seconds == 7
        assert "references" not in request.context
        assert request.context["demonstrations"] == spec.demonstrations
        if request.request_id.startswith("study-search-"):
            return {"query": "depth of moraine pool" if len(seen) == 1 else "dissolved phosphate"}
        fragment, = request.context["evidence"]
        assert fragment["source_uri"] == first.uri
        return {"records": [{"entity_id": "moraine-pool", "value": 4.5,
                             "evidence_fragment_ids": [fragment["fragment_id"]]}], "abstention_keys": []}

    path = capture_study_run(spec, tmp_path, backend=MockReasoningBackend(response))
    capture = StudyCapture.model_validate_json(path.read_bytes())
    assert (capture.state, capture.reasoning_calls, capture.tool_calls) == ("completed", 3, 2)
    assert not seen[0]["evidence"]
    assert capture.evidence_fragments == (first.fragments()[0]["fragment_id"],)
    searches = [json.loads(item.read_bytes()) for item in sorted(path.parent.glob("corpus-search-*.json"))]
    assert [item["query"] for item in searches] == ["depth of moraine pool", "dissolved phosphate"]
    assert not searches[1]["fragment_ids"]
    references = StudyReferences(experiment_id=spec.experiment_id, tasks=(ReferenceTask(
        task_id=spec.task.task_id,
        matching=MatchingConfig(key_fields=("entity_id",), evaluated_fields=("value",)),
        records=(
            {"entity_id": "moraine-pool", "value": 4.5, "evidence_fragment_ids": [first.fragments()[0]["fragment_id"]]},
            {"entity_id": "rainfall", "value": 10, "evidence_fragment_ids": [distractor.fragments()[0]["fragment_id"]]},
        ),
    ),))
    report = score_study_runs([path], references, tmp_path / "evaluator" / "scores.json")
    score = report.runs[0].draft
    assert score.reference_records_with_unretrieved_evidence == 1
    assert score.metrics.correct_coverage == 0.5 and score.metrics.provenance_completeness == 1.0

    receipt = path.parent / "corpus-search-02.json"
    receipt.write_text(json.dumps({"query": "dissolved phosphate", "fragment_ids": [first.fragments()[0]["fragment_id"]]}))
    with pytest.raises(ValueError, match="receipt does not match"):
        score_study_runs([path], references, tmp_path / "evaluator" / "tampered.json")


def test_tool_using_baseline_requires_declared_tool_and_budget():
    with pytest.raises(ValidationError, match="search_corpus"):
        _spec("t1_schema_only", "search_corpus")
    base = _spec("t1_schema_only", "bounded_codex")
    long_source = StudySource(uri="synthetic://report", text=("padding " * 300) + "Depth was 18 m.")
    with pytest.raises(ValidationError, match="2,000 characters"):
        _spec(
            "t1_schema_only", "search_corpus",
            model_configuration=base.model_configuration.model_copy(update={"tool_permissions": ("search_corpus",)}),
            corpus=base.corpus.model_copy(update={"sources": (long_source,)}),
            budget=ExecutionBudget(max_reasoning_calls=2, max_tool_calls=1),
        )

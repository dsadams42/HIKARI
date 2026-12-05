import json
from pathlib import Path

from pyarrow import BufferReader, parquet

from hikari.application.artifact_runs import ArtifactReview
from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.projects.loader import load_project_package
from hikari.workflow.models import WorkflowState

FIXTURE = Path(__file__).resolve().parents[2] / "benchmarks/synthetic/source_to_related_products/real-formulation"


def test_frozen_live_formulation_executes_on_held_fictional_source(tmp_path):
    candidate = load_project_package(FIXTURE / "candidate.json")
    requests = []

    def read_controlled_source(request):
        fragment, = request.context["evidence_fragments"]
        assert "18 C" in json.dumps(fragment)
        requests.append(request.request_id)
        return {"observations": [{
            "observation_id": "cedar-reading", "entity_id": "cedar", "entity_type": "station",
            "entity_label": "Cedar", "attribute_id": "temperature", "value_json": "18", "unit": "C",
            "evidence_fragment_ids": [fragment["fragment_id"]], "missing_reason": "",
            "conflict_group": "", "geographic_context_json": "{}",
        }]}

    app = ResearchApplication(
        tmp_path, extraction_backend=MockReasoningBackend(read_controlled_source), allow_unregistered_experimental=True,
    )
    task = ScientificTask(task_id="synthetic-replay", objective=candidate.objective, parameters={})
    run = app.execute_local(
        candidate, task, (EvidenceInput(
            source_uri="synthetic://cedar-temperature", media_type="text/plain", content=(FIXTURE / "evidence.txt").read_bytes(),
        ),), run_id="formulation-replay", approval=ExecutionApproval.EXPERIMENTAL,
    ).workflow

    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert run.reasoning_calls == len(requests) == 1
    source = run.operations["artifact-inputs"].output
    assert source["row_counts"] == {"temperature_observations": 1}
    artifacts = app.artifact_workflows
    detail = artifacts.inspect(run.run_id)
    readings = detail["deliverables"]["readings"]
    profile = detail["deliverables"]["profile"]
    assert readings["input_ids"] == profile["input_ids"] == [source["artifacts"]["temperature_observations"]]
    observation_id, = source["required_review_observation_ids"]
    app.review.accept(observation_id, reviewer_id="fixture-reviewer", rationale="Verified the fictional source.")
    artifacts.review(run.run_id, decision=ArtifactReview(
        actor="fixture-reviewer", rationale="Confirmed one row and its source reference.", accepted=True,
    ))
    values = parquet.read_table(BufferReader(artifacts.export(run.run_id, "readings"))).to_pylist()
    assert [(row["entity_id"], row["value"], row["observation_id"]) for row in values] == [("cedar", 18, observation_id)]
    assert json.loads(values[0]["evidence_json"])[0]["source_uri"] == "synthetic://cedar-temperature"
    assert json.loads(artifacts.export(run.run_id, "profile"))["profiled_record_count"] == 1

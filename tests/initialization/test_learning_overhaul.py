import json

from hikari.backends.mock import MockReasoningBackend
from hikari.initialization.design_replay import DesignReplayCase, execute_design_replay
from hikari.initialization.guided import approve_workflow_candidate
from hikari.initialization.workflow_feasibility import review_candidate_workflow
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry, PackageState
from test_counterexample_induction import suite
from test_reviewed_induction import FIXTURES, reviewed_case


def test_competing_and_preserved_reflective_builds_execute_withheld_replay(tmp_path):
    development_suite = (suite(), FIXTURES / "station-replay.json")
    shared = {"premature_clearance": True, "methods_require_collection": False, "development_suite": development_suite}
    baseline, _, _ = reviewed_case(tmp_path / "reflective", **shared)
    selected, _, _ = reviewed_case(tmp_path / "competing", candidate_population=2, **shared)
    registry = PackageLifecycleRegistry(Database(tmp_path / "lifecycle.sqlite3"))
    withheld_path = tmp_path / "separate-replay.json"
    uri = "https://example.org/withheld-birch-report"
    withheld_path.write_text(json.dumps({
        "documents": {uri: {"media_type": "text/plain", "content": "Station Birch reported temperature 9 C and conductance 77 uS/cm."}},
        "searches": {"birch official report": [{"uri": uri, "title": "Birch station report"}]},
    }), encoding="utf-8")
    case = DesignReplayCase(terminology=("birch",))
    executions = {}

    def respond(request):
        if request.request_id.startswith("semantic-validation-"):
            return {"supported": True, "outcome": "supported", "reasons": ["The report supplies both readings."],
                    "qualifiers_preserved": True, "misleading": False}
        fragment = request.context["evidence_fragments"][0]
        return {"observations": [{
            "observation_id": f"birch-{field}", "entity_id": "birch", "entity_label": "Station Birch", "entity_type": "station",
            "attribute_id": field, "value_json": str(value), "unit": unit, "missing_reason": "", "conflict_group": "",
            "geographic_context_json": "", "evidence_fragment_ids": [fragment["fragment_id"]],
        } for field, value, unit in (("temperature", 9, "C"), ("conductance", 77, "uS/cm"))]}

    for treatment, package in (("reflective", baseline), ("competing", selected)):
        review = review_candidate_workflow(package)
        digest = approve_workflow_candidate(
            registry, package, actor="Synthetic test reviewer", rationale="Approve the controlled fixture.",
            workflow_review_digest=review["digest"],
        )
        frozen = registry.freeze_for_evaluation(digest, actor="Synthetic test evaluator", rationale="Freeze before replay.")
        assert frozen.state is PackageState.FROZEN_EVALUATION
        result, app = execute_design_replay(
            registry.load(digest), case, withheld_path, output=tmp_path / treatment / "withheld", backend=MockReasoningBackend(respond),
        )
        assert result["supports_clearance"] and result["complete_rows"] == 1
        assert uri in result["rounds"][0]["sources"]
        observed = sorted((item.attribute_id, item.value, item.unit) for item in app.observations())
        assert observed == [("conductance", 77, "uS/cm"), ("temperature", 9, "C")]
        induction = (tmp_path / treatment / "candidate" / "induction-review.json").read_text(encoding="utf-8")
        assert uri not in induction and "Station Birch" not in induction
        executions[treatment] = {
            "package_digest": digest, "frozen_state": frozen.state.value, "replay_stop_reason": result["stop_reason"],
            "provider_requests": result["provider_requests"], "reasoning_calls": result["reasoning_calls"],
            "supported_observations": len(observed), "completed_rows": result["complete_rows"],
        }

    (tmp_path / "withheld-comparison.json").write_text(json.dumps(executions, indent=2), encoding="utf-8")

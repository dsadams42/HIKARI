import json
from uuid import uuid4

import pytest

import test_browser_workspace as browser
from test_browser_workspace import _finished, browser_api


@pytest.mark.parametrize(("second_source", "requests", "rounds", "stop"), [
    (True, 10, 2, "pilot_target_reached"),
    (False, 10, 3, "no_new_information"),
    (True, 2, 1, "execution_budget_exhausted"),
])
def test_reviewed_pilot_counts_evidence_across_bounded_replay_rounds(
    browser_api, monkeypatch, second_source, requests, rounds, stop,
):
    standard_backend = browser.synthetic_backend

    def synthetic_backend(exposed, **options):
        backend = standard_backend(exposed, **options)
        original = backend.reason

        def reason(request):
            result = original(request)
            output = result.structured_output
            if "-feasibility-" in request.request_id:
                output.update(evidence_mode="replay", steps=[
                    {"step_id": "discover", "capability_id": "information_discovery",
                     "purpose": "Find a station report.", "depends_on": []},
                    {"step_id": "retrieve", "capability_id": "information_acquisition",
                     "purpose": "Retrieve the selected report.", "depends_on": ["discover"]},
                    {"step_id": "parse", "capability_id": "document_parsing",
                     "purpose": "Parse the report.", "depends_on": ["retrieve"]},
                    {"step_id": "read", "capability_id": "evidence_extraction",
                     "purpose": "Read a cited measurement.", "depends_on": ["parse"]},
                ])
            if request.request_id.startswith("extract-") and "Station B" in request.context["evidence_fragments"][0]["content"]:
                output["observations"][0].update(entity_id="station-b", entity_label="Station B", value_json="13")
            return result

        backend.reason = reason
        return backend

    monkeypatch.setattr(browser, "synthetic_backend", synthetic_backend)
    send, _ = browser_api
    status, intake = send("POST", "/api/intake-projects", data={
        "name": "Replay stations", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "measurements", "objective": "Collect station readings."},
    })
    assert status == 201, intake
    project = "/api/projects/" + intake["intent"]["project_id"]
    path = project + "/intakes/" + intake["session_id"]
    query = "?workflow=measurements"

    def project_state():
        return send("GET", project + query)[1]

    def intake_action(action, **fields):
        status, result = send("POST", path + "/" + action + query, data={
            "revision": project_state()["intake"]["revision"], **fields,
        })
        assert status in {200, 202}, result
        if status == 202:
            _finished(send, project + "/jobs/" + result["id"] + query)

    intake_action("advance", authorized=True)
    intake_action("plan-route", route="replay")
    intake_action("prepare", authorized=True, use_suggested_fields=True)
    candidate = project_state()
    review = candidate["candidate_workflow_review"]
    assert review["status"] == "ready_for_review" and review["evidence_mode"] == "replay"
    north, south = "https://stations.example/a", "https://stations.example/b"
    fixture = json.dumps({
        "searches": {"station official report": [{"uri": north, "title": "Station A temperature"}],
                     **({"station inventory": [{"uri": south, "title": "Station B temperature"}]} if second_source else {})},
        "documents": {north: {"media_type": "text/plain", "content": "Station A reported 12 C."},
                      south: {"media_type": "text/plain", "content": "Station B reported 13 C."}},
    }).encode()
    request = {"request_id": str(uuid4()), "digest": candidate["candidate_digest"],
        "objective": candidate["candidate"]["package"]["objective"], "parameters": {"region": "east"},
        "authorized": True, "proposal_review_digest": review["digest"], "mode": "replay",
        "terminology": ["station"], "rounds": 2 if second_source else 4, "pilot_target_rows": 2,
        "pilot_counting_unit": "cited_observations", "pilot_acquisition_requests": requests,
    }
    files = [("stations-replay.json", fixture)]
    if requests == 10 and second_source:
        assert send("POST", project + "/runs" + query,
                    data={**request, "pilot_counting_unit": None}, files=files)[0] == 400
        assert send("POST", project + "/runs" + query,
                    data={**request, "pilot_acquisition_requests": 11}, files=files)[0] == 400
        assert send("POST", project + "/runs" + query,
                    data={**request, "proposal_review_digest": "0" * 64}, files=files)[0] == 400
        assert project_state()["active"] is None
    status, run = send("POST", project + "/runs" + query, data=request, files=files)
    assert status == 202, run
    completed = _finished(send, project + "/jobs/" + run["id"] + query)["result"]
    assert completed["rounds_completed"] == rounds and completed["stop_reason"] == stop, completed
    path = project + "/pilots/" + run["id"]
    status, result = send("GET", path + query)
    assert status == 200, result
    expected = 2 if stop == "pilot_target_reached" else 1
    assert result["cited_rows"] == expected and result["verified_rows"] == 0 and not result["can_save"]
    assert result["awaiting_scientific_review"] and len(result["workflow_run_ids"]) == expected
    for run_id in result["workflow_run_ids"]:
        run_url = project + "/runs/" + run_id
        status, snapshot = send("GET", run_url + query)
        assert status == 200, snapshot
        for observation in snapshot["observations"]:
            status, accepted = send("POST", run_url + "/observations/" + observation["observation_id"] + query,
                data={"action": "accept", "actor": "scientist", "rationale": "Checked against the synthetic source."})
            assert status == 200, accepted
    status, result = send("GET", path + query)
    assert status == 200, result
    assert result["verified_rows"] == expected and result["shortfall"] == 2 - expected
    assert result["can_save"]
    if stop == "pilot_target_reached":
        status, promoted = send("POST", path + "/save" + query, data={"authorized": True})
        assert status == 200 and promoted["saved"], promoted
        for run_id in result["workflow_run_ids"]:
            assert send("GET", project + "/runs/" + run_id + query)[1]["state"] == "completed"

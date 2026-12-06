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
    assert candidate["candidate"]["package"]["coverage_objective"] is None
    assert "coverage_assessment" not in {item["capability_id"] for item in review["operations"]}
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


@pytest.mark.parametrize("fit_drafts", [False, True])
def test_workbench_revised_design_controls_the_pilot_counting_and_limits(browser_api, monkeypatch, fit_drafts):
    from hikari.backends.mock import MockReasoningBackend

    standard_backend = browser.synthetic_backend

    def reviewed_backend(exposed, **options):
        standard = standard_backend(exposed, **options)

        def respond(request):
            if request.request_id.startswith("semantic-validation-"):
                return {"supported": True, "outcome": "supported", "reasons": ["The synthetic report gives the value."],
                        "qualifiers_preserved": True, "misleading": False}
            if request.request_id.startswith("methods-"):
                return {"summary": "Collect complete cited station rows.", "domain_summary": "Attach dated readings to stations.",
                    "geographic_search": "not_material", "modules": [{
                    "module_id": "station-coverage", "purpose": "Count complete rows by station.",
                    "capabilities": ["coverage_assessment"], "inputs": ["Required fields"], "outputs": ["Rows"],
                    "failure_behavior": "Report a shortfall.", "source_ids": [], "checks": [
                        {"check_id": "quota", "scenario": "Sparse station reports", "expected": "Use a complete-row quota."}],
                }]}
            if request.request_id.startswith("critique-"):
                has_policy = request.context["compiled"].get("collection_policy") is not None
                critique = {"checks": [{"check_id": "quota", "disposition": "satisfied" if has_policy else "revision",
                    "reason": "The controller counts complete rows." if has_policy else "Complete-row quota missing.",
                    "references": ["policy:collection" if has_policy else "graph:compiled"]}]}
                if "counterexamples" in request.output_schema["properties"]:
                    assert "https://stations.example/a" not in request.model_dump_json()
                    critique["counterexamples"] = [{"case": 1, "cause": "The draft has no row collection policy.",
                        "revision": "Use bounded complete-row collection."}]
                return critique
            if request.request_id.startswith("formulation-") and "reviewed_induction" in request.context:
                primary = request.output_schema["properties"]["formulation"]
                original = request.model_copy(update={"output_schema": {**primary, "$defs": request.output_schema["$defs"]}})
                return {"formulation": standard.reason(original).structured_output,
                    "collection_policy": {"max_rounds": 3, "max_requests": 8}
                    if request.context["reviewed_induction"]["previous_review"] else None}
            output = standard.reason(request).structured_output
            if "-feasibility-" in request.request_id:
                output["evidence_mode"] = "replay"
                output["steps"][:0] = [
                    {"step_id": "discover", "capability_id": "information_discovery", "purpose": "Search.", "depends_on": []},
                    {"step_id": "fetch", "capability_id": "information_acquisition", "purpose": "Retrieve.", "depends_on": ["discover"]},
                ]
                next(item for item in output["steps"] if item["step_id"] == "parse")["depends_on"] = ["fetch"]
            return output

        return MockReasoningBackend(respond)

    monkeypatch.setattr(browser, "synthetic_backend", reviewed_backend)
    send, _ = browser_api
    status, intake = send("POST", "/api/intake-projects", data={"name": "Reviewed Replay Stations", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "measurements", "objective": "Collect cited station readings."}})
    assert status == 201, intake
    project = "/api/projects/" + intake["intent"]["project_id"]
    intake_path = project + "/intakes/" + intake["session_id"]
    query = "?workflow=measurements"

    def action(name, **fields):
        current = send("GET", project + query)[1]
        status, result = send("POST", intake_path + "/" + name + query,
            data={"revision": current["intake"]["revision"], **fields}, reviewed_default=True)
        assert status in {200, 202}, result
        if status == 202:
            _finished(send, project + "/jobs/" + result["id"] + query)

    action("advance", authorized=True)
    action("plan-route", route="replay")
    uri = "https://stations.example/a"
    replay_json = json.dumps({"searches": {"station official report": [{"uri": uri, "title": "Station temperature"}]},
        "documents": {uri: {"media_type": "text/plain", "content": "Station A reported 12 C."}}})
    development = {}
    if fit_drafts:
        suite = {"partition": "development", "cases": [{"task": {"terminology": ["station"], "parameters": {"region": "east"},
            "expected_stop_reason": "row_quota_reached"},
            "expectations": [{"entity_label": "Station A", "attribute_id": "temperature", "value": 12,
                              "outcome": "supported", "unit": "C", "citations": [{"source_uri": uri, "quote": "12 C"}]}]}]}
        revision = send("GET", project + query)[1]["intake"]["revision"]
        status, response = send("POST", intake_path + "/prepare" + query, reviewed_default=True,
            data={"revision": revision, "authorized": True, "development_suite_json": json.dumps(suite)})
        assert status == 400 and "both" in response["error"]
        development = {"development_suite_json": json.dumps(suite), "development_replay_json": replay_json}
    action("prepare", authorized=True, use_suggested_fields=True, **development)
    current = send("GET", project + query)[1]
    review = current["candidate_workflow_review"]
    assert review["status"] == "ready_for_review"
    assert review["induction_design_review"]["attempts"][0]["review"]["checks"][0]["disposition"] == "revision"
    assert review["collection_policy"] == {"max_rounds": 3, "max_requests": 8, "completion_rules": [
        {"case_values": [], "required_fields": ["temperature"], "any_of": []},
    ]}
    completion, = review["completion_rules"]
    assert completion["verification"]["partial"]["next_search_fields"] == ["temperature"]
    assert review["execution_policies"]["coverage_objective"]["required_attributes"] == ["temperature"]
    if fit_drafts:
        first, final = review["induction_design_review"]["attempts"]
        assert not first["development_evaluation"]["supports_clearance"]
        assert final["development_evaluation"]["passed_cases"] == 1
    fixtures = [("replay.json", replay_json.encode())]
    payload = {"request_id": str(uuid4()), "digest": current["candidate_digest"],
        "objective": current["candidate"]["package"]["objective"], "parameters": {"region": "east"},
        "authorized": True, "proposal_review_digest": review["digest"], "mode": "replay", "terminology": ["station"],
        "rounds": 3, "pilot_target_rows": 1, "pilot_counting_unit": "complete_rows", "pilot_acquisition_requests": 8}
    for invalid in ({"rounds": 1}, {"pilot_counting_unit": "cited_observations"}, {"pilot_acquisition_requests": 9}, {"row_quota": 2}):
        assert send("POST", project + "/runs" + query, data={**payload, **invalid}, files=fixtures)[0] == 400
    assert send("GET", project + query)[1]["active"] is None
    status, launched = send("POST", project + "/runs" + query, data=payload, files=fixtures)
    assert status == 202, launched
    result = _finished(send, project + "/jobs/" + launched["id"] + query)["result"]
    assert result["stop_reason"] == "pilot_target_reached" and result["row_quota_progress"]["complete_rows"] == 1

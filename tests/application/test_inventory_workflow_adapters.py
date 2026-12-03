from __future__ import annotations

import hashlib
import json

import pytest
from pydantic import ValidationError

from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.models import AcquisitionBudget, SearchRequest
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.inventory.audit import AuditReport
from hikari.inventory.workflow_adapters import INVENTORY_OPERATORS, load_reviewed_run_reference


def _write_json(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_audit_accepts_only_a_validated_local_run_reference(tmp_path, monkeypatch):
    operator = INVENTORY_OPERATORS["inventory_audit"]
    inventory = _write_json(tmp_path / "inventory.json", [{"id": "a", "value": 1}])
    reference = _write_json(tmp_path / "reference.json", {"run_id": "reviewed-run-01"})
    assert load_reviewed_run_reference(reference).run_id == "reviewed-run-01"
    config = operator.config_model.model_validate({"record_id_field": "id", "fields": [{"field": "value"}]})

    def audit(path, policy, *, workspace, run_id):
        assert path == inventory and policy == config and workspace == tmp_path
        assert run_id == "reviewed-run-01"
        return AuditReport(
            input_sha256="a" * 64, reference_run_id=run_id, reference_package_digest="b" * 64,
            record_count=1, unmatched_reference_count=0, verdict_counts={}, schema_checks_applied=False,
            schema_issues=(), findings=(),
        )

    monkeypatch.setattr("hikari.inventory.workflow_adapters.audit_inventory", audit)
    report = operator.execute(config, {"inventory": inventory, "reviewed_run": reference}, workspace=tmp_path, provider=None)
    assert json.loads(report["report"])["reference_run_id"] == "reviewed-run-01"
    for payload in ({"run_id": "../other"}, {"run_id": "reviewed-run-01", "workspace": "C:/other"}):
        _write_json(reference, payload)
        with pytest.raises(ValidationError):
            load_reviewed_run_reference(reference)


def test_coverage_plan_feeds_budgeted_replay_brief(tmp_path):
    coverage = tmp_path / "coverage.csv"
    coverage.write_text(
        "dataset_version,area_id,area_label,attribute,total_eligible,labeled,target_coverage\n"
        "v1,quill,Quill County,roof material,20,2,0.5\n",
        encoding="utf-8",
    )
    operator = INVENTORY_OPERATORS["inventory_coverage_planning"]
    config = operator.config_model.model_validate({"limit": 1})
    args = {"coverage_summary": coverage}
    plan = operator.execute(config, args, workspace=tmp_path, provider=None)["plan"]
    assert plan == operator.execute(config, args, workspace=tmp_path, provider=None)["plan"]
    assert json.loads(plan)["targets"][0]["labels_needed"] == 8
    plan_path = tmp_path / "plan.json"
    plan_path.write_bytes(plan)
    url = "https://public.example/quill-survey"
    replay = _write_json(tmp_path / "replay.json", {
        "searches": {"roof material Quill County official report": [
            {"uri": url, "title": "Quill County roof material survey"},
        ]},
        "documents": {url: {"media_type": "text/plain", "content": "Quill County records roof material by parcel."}},
    })
    provider = ReplayAcquisitionProvider(
        replay, cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=20, max_results=50, max_bytes=4 * 1024 * 1024),
    )
    provider.search(SearchRequest(request_id="unrelated-prior-query", query="earlier request", limit=1))
    brief = INVENTORY_OPERATORS["inventory_acquisition_brief"]
    brief_config = brief.config_model.model_validate({"source_limit": 1})
    with pytest.raises(ValueError, match="authorized acquisition provider"):
        brief.execute(brief_config, {"plan": plan_path}, workspace=tmp_path, provider=None)
    result = json.loads(brief.execute(brief_config, {"plan": plan_path}, workspace=tmp_path, provider=provider)["brief"])
    assert result["requests"] == 4 and provider.budget.requests == 5
    assert result["acquisition_mode"] == "replay"
    assert result["plan_sha256"] == hashlib.sha256(plan).hexdigest()
    assert result["candidates"][0]["artifact"]["source_uri"] == url
    assert (tmp_path / result["archive"] / "artifacts").is_dir()


def test_boundary_adapter_publishes_the_report_staged_layer_and_crosswalk(tmp_path):
    operator = INVENTORY_OPERATORS["boundary_release_comparison"]
    config = operator.config_model.model_validate({"baseline_release": "2020", "candidate_release": "2025", "id_field": "id"})
    layer = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"id": "quill"},
        "geometry": {"type": "Polygon", "coordinates": [[[10, 0], [11, 0], [11, 1], [10, 1], [10, 0]]]},
    }]}
    base = _write_json(tmp_path / "base.geojson", layer)
    candidate = _write_json(tmp_path / "candidate.geojson", layer)
    result = operator.execute(config, {"baseline": base, "candidate": candidate}, workspace=tmp_path, provider=None)
    report = json.loads(result["report"])
    assert report["approval_state"] == "review_required"
    assert json.loads(result["staged_layer"]) == report["staged_layer"]
    assert json.loads(result["crosswalk"]) == report["crosswalk"]
    assert report["crosswalk"][0]["classification"] == "unchanged"


@pytest.mark.parametrize("provider_config", [
    CodexWebConfig(external_transfer_authorized=False, allowed_domains=("public.example",)),
    CodexWebConfig(external_transfer_authorized=True),
])
def test_live_brief_fails_before_any_call_without_approval_and_domains(tmp_path, provider_config):
    def unexpected_call(*_args):
        raise AssertionError("a denied provider must not be called")

    provider = CodexWebSearchProvider(
        provider_config, cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=5, max_results=10, max_bytes=1024),
        runner=unexpected_call,
    )
    brief = INVENTORY_OPERATORS["inventory_acquisition_brief"]
    with pytest.raises(ValueError, match="explicit external transfer approval and an allowed domain"):
        brief.execute(brief.config_model(), {"plan": tmp_path / "unused.json"}, workspace=tmp_path, provider=provider)
    assert provider.budget.requests == 0


def test_feasibility_adapter_uses_inline_scientific_policy(tmp_path):
    operator = INVENTORY_OPERATORS["evidence_feasibility_assessment"]
    config = operator.config_model.model_validate({
        "objective": "Determine whether the required evidence is available.",
        "as_of": "2025-01-03", "window_start": "2025-01-01", "window_end": "2025-01-02",
        "area_ids": ["quill"], "requirements": [{"requirement_id": "eligible", "quantity": "area", "unit": "km2"}],
    })
    evidence = _write_json(tmp_path / "evidence.json", {"claims": [], "datasets": []})
    result = json.loads(operator.execute(config, {"evidence": evidence}, workspace=tmp_path, provider=None)["report"])
    assert result["finding"] == "insufficient_evidence"
    assert result["citation_verification"] == "operator_supplied"
    assert result["scientific_approval_required"] is True


def test_definitions_and_their_port_maps_are_immutable():
    with pytest.raises(TypeError):
        INVENTORY_OPERATORS["new"] = INVENTORY_OPERATORS["inventory_audit"]
    with pytest.raises(TypeError):
        INVENTORY_OPERATORS["inventory_audit"].inputs["new"] = ("other",)

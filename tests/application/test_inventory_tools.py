from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.cli import main
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.inventory.coverage import plan_coverage
from hikari.inventory.tables import parse_json
from hikari.projects.models import ProjectPackage


def test_coverage_uses_eligible_denominator_and_prioritizes_missing_labels(tmp_path: Path) -> None:
    table = tmp_path / "coverage.csv"
    table.write_text(
        "dataset_version,area_id,area_label,attribute,total_eligible,labeled,target_coverage\n"
        "release-1,north,North District,wall material,100,10,0.90\n"
        "release-1,central,Central District,wall material,1000,600,0.90\n"
        "release-1,east,East District,wall material,0,0,0.90\n"
        "release-1,south,South District,wall material,500,480,0.90\n",
        encoding="utf-8",
    )
    plan = plan_coverage(table, limit=2)
    assert [item.area_id for item in plan.targets] == ["central", "north"]
    assert [item.labels_needed for item in plan.targets] == [300, 80]
    assert plan.excluded_empty_area_count == 1
    assert plan.already_at_target_count == 1


@pytest.mark.parametrize("content", [b'[{"x": 1e999}]', b'[{"x": NaN}]', b'[{"x": 1, "x": 2}]'])
def test_inventory_rejects_ambiguous_or_nonfinite_json(content: bytes) -> None:
    with pytest.raises(ValueError):
        parse_json(content)


def test_inventory_audit_keeps_original_ids_and_does_not_treat_drafts_as_verdicts(
    tmp_path: Path, capsys,
) -> None:
    package = ProjectPackage.model_validate({
        "package_version": "0.1.0", "project_id": "synthetic-inventory",
        "name": "Synthetic inventory", "objective": "Record measured temperature.",
        "required_capabilities": ["evidence_extraction", "scientific_validation"],
        "ontology": {}, "output_schema": {"type": "object"},
        "agents": [{
            "agent_id": "reader", "purpose": "Read evidence", "instructions": "Cite evidence.",
            "capabilities": ["evidence_extraction"], "completion_criteria": ["Review results."],
        }],
        "validation_policy": {
            "policy_id": "source-check", "version": "0.1.0", "semantic_validation_required": False,
        },
    })

    def extract(request):
        fragment = request.context["evidence_fragments"][0]["fragment_id"]
        return {"observations": [{
            "observation_id": "obs-" + entity, "entity_id": entity, "entity_type": "station",
            "entity_label": entity, "attribute_id": "temperature", "value_json": str(value),
            "unit": "C", "evidence_fragment_ids": [fragment], "missing_reason": "",
            "conflict_group": "", "geographic_context_json": "{}",
        } for entity, value in (("station-a", 10), ("station-b", 16), ("station-c", 25))]}

    workspace = tmp_path / "run"
    app = ResearchApplication(
        workspace, extraction_backend=MockReasoningBackend(extract),
        allow_unregistered_experimental=True,
    )
    app.execute_local(
        package, ScientificTask(task_id="sample", objective="Read station report.", parameters={}),
        (EvidenceInput(
            source_uri="https://publisher.example/report", media_type="text/plain",
            content=b"Station A: 10 C. Station B: 16 C. Station C: 25 C.",
        ),),
        run_id="reference-run", approval=ExecutionApproval.EXPERIMENTAL,
    )
    observations = {item.entity_id: item for item in app.observations()}
    for entity in ("station-a", "station-b"):
        app.review.accept(
            observations[entity].observation_id, reviewer_id="reader", rationale="Checked report."
        )
    table = tmp_path / "inventory.csv"
    original = "inventory_id,temperature_c\nA,10.0\nB,17\nC,25\nD,8\n"
    table.write_text(original, encoding="utf-8")
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({
        "record_id_field": "inventory_id",
        "entity_to_record": {"station-a": "A", "station-b": "B", "station-c": "C"},
        "fields": [{
            "field": "temperature_c", "observation_attribute": "temperature",
            "comparison": "numeric", "tolerance": 0.1, "unit": "C",
        }],
        "row_schema": {"properties": {"temperature_c": {"type": "number"}}},
    }), encoding="utf-8")
    out = tmp_path / "audit.json"
    code = main([
        "inventory", "audit", "--input", str(table), "--policy", str(policy),
        "--workspace", str(workspace), "--run-id", "reference-run", "--output", str(out),
    ])
    assert code == 0, capsys.readouterr().err
    report = json.loads(out.read_text(encoding="utf-8"))
    findings = {item["record_id"]: item for item in report["findings"]}
    assert [findings[key]["verdict"] for key in "ABCD"] == [
        "confirmed", "contradicted", "insufficient_evidence", "not_checked",
    ]
    assert findings["B"]["suggested_value"] == 16
    assert findings["B"]["references"][0]["evidence"][0]["source_uri"] == "https://publisher.example/report"
    assert findings["B"]["original_value"] == "17"
    assert len(report["schema_issues"]) == 4
    assert table.read_text(encoding="utf-8") == original
    policy_payload = json.loads(policy.read_text(encoding="utf-8"))
    policy_payload["row_schema"] = {"$ref": "https://external.example/schema.json"}
    policy.write_text(json.dumps(policy_payload), encoding="utf-8")
    assert main([
        "inventory", "audit", "--input", str(table), "--policy", str(policy),
        "--workspace", str(workspace), "--run-id", "reference-run", "--output", str(tmp_path / "remote.json"),
    ]) == 1
    assert "must use local references" in capsys.readouterr().err


def test_gap_drives_replay_discovery_and_reuses_catalog_holding_and_probe_outputs(
    tmp_path: Path, capsys,
) -> None:
    coverage = tmp_path / "summary.csv"
    coverage.write_text(
        "dataset_version,area_id,area_label,attribute,total_eligible,labeled,target_coverage\n"
        "inventory-v1,north,North District,wall material,1000,200,0.8\n",
        encoding="utf-8",
    )
    plan_path = tmp_path / "plan.json"
    assert main(["inventory", "plan", "--coverage", str(coverage), "--output", str(plan_path)]) == 0
    held_url = "https://catalog.example/existing"
    source_url = "https://publisher.example/survey"
    resource_url = "https://publisher.example/resources/survey.csv"
    files = {
        "replay.json": {
            "searches": {"wall material North District official report": [
                {"uri": held_url + "/", "title": "North District wall material catalog"},
                {"uri": source_url, "title": "North District wall material survey"},
                {"uri": resource_url, "title": "North District wall material bulk data"},
                {"uri": "http://127.0.0.1/secret", "title": "North District wall material"},
            ]},
            "documents": {source_url: {
                "media_type": "text/plain",
                "content": "Field guide. Each survey row contains observed wall material.",
            }},
        },
        "source.json": {
            "source_id": "src-survey", "name": "Regional survey", "provider": "Example publisher",
            "primary_url": source_url, "documentation_url": "https://publisher.example/dictionary",
            "attributes": [{"name": "wall material", "description": "Observed in the field."}],
            "geographic_coverage": "North District", "formats": ["CSV"],
            "spatial_granularity": "Surveyed entity", "license_name": "Example Attribution",
            "download_urls": [resource_url],
            "evidence": [{
                "evidence_id": "ev-dictionary", "supporting_url": "https://publisher.example/dictionary",
                "verification_status": "verified_primary", "claim": "The dictionary describes materials coding.",
            }],
        },
        "holdings.json": {
            "version": 1, "entries": [{
                "source": {"source_id": "src-existing", "name": "Existing catalog", "primary_url": held_url},
                "holding": {
                    "source_id": "src-existing", "research_directive": "exclude_rediscovery",
                    "storage_reference": "private-storage-reference",
                },
            }],
        },
        "probe.json": {
            "requested_url": resource_url, "final_url": resource_url, "status": "verified",
            "status_code": 200, "content_length": 685, "checked_at": "2026-11-28T18:00:00Z",
        },
    }
    for name, value in files.items():
        (tmp_path / name).write_text(json.dumps(value), encoding="utf-8")
    out = tmp_path / "brief.json"
    assert main([
        "inventory", "brief", "--plan", str(plan_path), "--replay-corpus", str(tmp_path / "replay.json"),
        "--source-export", str(tmp_path / "source.json"), "--holdings", str(tmp_path / "holdings.json"),
        "--probe-output", str(tmp_path / "probe.json"), "--workspace", str(tmp_path / "research"),
        "--output", str(out),
    ]) == 0, capsys.readouterr().err
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["gap"]["labels_needed"] == 600
    assert report["excluded_holding_uris"] == [held_url + "/"]
    assert report["excluded_resource_uris"] == [resource_url]
    assert report["unsafe_uris_skipped"] == 1
    assert "private-storage-reference" not in out.read_text(encoding="utf-8")
    (candidate,) = report["candidates"]
    assert candidate["attribute_indications"] == ["registered_attribute", "retrieved_text_mention"]
    assert candidate["catalog_evidence"][0]["evidence_id"] == "ev-dictionary"
    assert candidate["evidence"][0]["text"] == "Field guide. Each survey row contains observed wall material."
    assert candidate["resources"] == [{
        "uri": resource_url, "status": "metadata_probe_verified", "content_length": 685,
        "checked_at": "2026-11-28T18:00:00Z",
    }]
    assert report["state"] == "awaiting_review"
    archived = tmp_path / "research" / report["archive"] / "artifacts" / candidate["artifact"]["local_path"]
    assert archived.read_text(encoding="utf-8") == candidate["evidence"][0]["text"]
    assert report["requests"] == 4

    stale_probe = files["probe.json"] | {"checked_at": "2026-11-29T18:00:00Z", "final_url": resource_url + "/"}
    (tmp_path / "new-probe.json").write_text(json.dumps(stale_probe), encoding="utf-8")
    files["replay.json"]["documents"] = {}
    (tmp_path / "replay.json").write_text(json.dumps(files["replay.json"]), encoding="utf-8")
    incomplete = tmp_path / "incomplete.json"
    assert main([
        "inventory", "brief", "--plan", str(plan_path), "--replay-corpus", str(tmp_path / "replay.json"),
        "--source-export", str(tmp_path / "source.json"), "--probe-output", str(tmp_path / "probe.json"),
        "--probe-output", str(tmp_path / "new-probe.json"), "--holdings", str(tmp_path / "holdings.json"),
        "--workspace", str(tmp_path / "research"), "--output", str(incomplete),
    ]) == 0
    report = json.loads(incomplete.read_text(encoding="utf-8"))
    assert report["state"] == "incomplete"
    assert report["candidates"][0]["resources"][0]["status"] == "metadata_probe_unconfirmed"
    assert report["candidates"][0]["evidence"] == []


def test_inventory_brief_live_requires_approval_before_any_workspace_creation(tmp_path: Path, capsys) -> None:
    assert main([
        "inventory", "brief", "--codex-web", "--plan", str(tmp_path / "unused.json"),
        "--allowed-domain", "publisher.example", "--workspace", str(tmp_path / "research"),
        "--output", str(tmp_path / "results.json"),
    ]) == 1
    assert "requires explicit external transfer approval" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []

import hashlib
import json
import sys
from pathlib import Path
from subprocess import run

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prepare_oasis_curation.py"


def command(*args):
    return run([sys.executable, str(SCRIPT), *map(str, args)], check=False, capture_output=True, text=True)


def write_json(root, relative, value):
    (root / relative).parent.mkdir(parents=True, exist_ok=True)
    (root / relative).write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def stadium(tmp_path):
    root = tmp_path / "archive"
    episode = root / "stadiums"
    (episode / "evidence").mkdir(parents=True)
    source_url = "https://example.com/attendance"
    write_json(root, "run-index.json", [{
        "name": "stadiums", "run_id": "run", "qaqc_approved_row_count": 2,
        "human_approval_status": "awaiting_analyst_review",
    }])
    (root / "project_context.md").write_text("Historical context", encoding="utf-8")
    (root / "formula-variable-pathways.csv").write_text("profile_id\nstadiums\n", encoding="utf-8")
    write_json(episode, "input.json", {"oasis_run_id": "run", "profile_id": "stadiums"})
    (episode / "output.csv").write_text(
        "item_id,incident_date,count,source_url\n"
        f"run-0,2024-01-01,100,{source_url}\nrun-1,2024-01-02,100,{source_url}\n",
        encoding="utf-8",
    )
    rows, leads, reviews, claims = [], [], [], []
    for index, day in enumerate(("2024-01-01", "2024-01-02")):
        quote = f"| 0{index + 1}.01. | Band | 1 | 100 |"
        rows.append({
            "item_id": f"run-{index}", "row_id": f"run-{index}", "lead_index": index,
            "facility_name": "Stadium", "incident_date": day, "source_url": source_url,
            "count": 100, "count_values": {"count_concert_visitors": 100},
            "qaqc_status": "verified", "recommended_action": "keep",
        })
        leads.append({
            "incident_date": day, "source_url": source_url, "evidence_quote": quote,
            "location": {"facility_name": "Stadium"}, "count_semantics": "attended",
            "occupancy_data": [{"count": 100, "group_type": "concert visitors"}],
        })
        stripped_quote = f"0{index + 1}.01. Band 1 100"
        reviews.append({
            "lead_index": index, "source_url": source_url, "recommended_action": "keep",
            "verification_status": "verified", "facility_match": True, "location_match": True,
            "supporting_quote": stripped_quote,
            "count_checks": [{
                "count": 100, "group_type": "concert visitors", "quote_found": True,
                "reported_count_found": True, "supporting_quote": stripped_quote,
            }],
        })
        for row_index in range(2):
            claims.append({
                "claim_id": f"claim-{row_index}-{index}", "observation_id": f"run-{row_index}",
                "source_id": "source", "field_name": "count_concert visitors",
                "reported_value": 100, "unit": "people", "supporting_quote": quote,
            })
    write_json(episode, "evidence/verified-table-payload.json", {
        "rows": rows, "approved_row_count": 2, "context_id": "run",
    })
    write_json(episode, "evidence/raw-harvest-evidence.json", {"occupancy_leads": leads})
    write_json(episode, "reviews/qaqc-reviews.json", {"reviews": reviews})
    write_json(episode, "evidence/source-evidence-index.json", {"schema_version": 1, "claims": claims})
    snapshot = "The report contains an events table."
    digest = hashlib.sha256(snapshot.encode()).hexdigest()
    (episode / "evidence/current-review.md").write_text(snapshot, encoding="utf-8")
    reviewed_at = "2026-12-04T18:00:00Z"
    write_json(episode, "evidence/source-manifest.json", {"schema_version": 1, "sources": [{
        "source_id": "source", "cited_uri": source_url, "snapshot_path": "current-review.md",
        "content_hash": digest, "retrieved_at": reviewed_at, "fidelity": "model_mediated_provisional",
    }]})
    write_json(episode, "evidence/source-review.json", {"schema_version": 1, "rechecks": [{
        "source_id": "source", "uri": source_url, "content_hash": digest,
        "reviewed_at": reviewed_at, "status": "human_review_required",
        "fidelity": "model_mediated_provisional", "quote_reviews": [{
            "claim_id": claim["claim_id"], "quote_located": False,
        } for claim in claims],
    }]})
    return root, episode


def test_stadium_recovers_event_links_despite_identical_reported_counts(stadium, tmp_path):
    root, _ = stadium
    output = tmp_path / "review"
    original = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    result = command(root, output)
    assert result.returncode == 0, result.stderr
    package = json.loads((output / "review-package.json").read_text())
    episode = package["episodes"][0]
    assert {claim["claim_id"] for claim in episode["claims"]} == {"claim-0-0", "claim-1-1"}
    excluded = episode["remediation"]["excluded_claims"]
    assert {claim["claim_id"] for claim in excluded} == {"claim-0-1", "claim-1-0"}
    assert all(item["matches_row_value"] for item in excluded)
    assert all(item["association_status"] == "reconstructed_row_to_historical_excerpt"
               for item in episode["claims"])
    assert all(item["later_quote_check"] == "not_found_in_later_provisional_extract"
               for item in episode["claims"])
    assert all(item["scientific_status"] == "awaiting_scientist_review"
               for item in episode["claims"])
    assert all(path.read_bytes() == content for path, content in original.items())
    index = (output / "scientist-review.md").read_text()
    assert "stadiums/observation/run-0" in index
    assert "stadiums/claim/claim-0-0" in index
    assert "stadiums/claim/claim-0-1" not in index
    other = tmp_path / "another"
    result = command(root, other)
    assert result.returncode == 0, result.stderr
    assert (output / "review-package.json").read_bytes() == (other / "review-package.json").read_bytes()


def test_rejects_conflicting_event_provenance(stadium, tmp_path):
    root, episode = stadium
    ledgers = "evidence/raw-harvest-evidence.json"
    harvest = json.loads((episode / ledgers).read_text())
    harvest["occupancy_leads"][0]["incident_date"] = "2024-01-02"
    write_json(episode, ledgers, harvest)
    output = tmp_path / "review"
    result = command(root, output)
    assert result.returncode != 0
    assert "stadium event provenance" in result.stderr
    assert not output.exists()


def test_rejects_tampered_later_extract(stadium, tmp_path):
    root, episode = stadium
    (episode / "evidence/current-review.md").write_text("Different", encoding="utf-8")
    result = command(root, tmp_path / "review")
    assert result.returncode != 0
    assert "later extract hash mismatch" in result.stderr


def test_school_intermediate_stages_preserve_partial_bundles(tmp_path):
    from scripts.prepare_oasis_curation import Archive, school_reconciliation

    episode = Path("school")
    members = [{"item_id": "kept"}, {"item_id": "partial"}]
    write_json(tmp_path, episode / "evidence/address-results.json", {"results": members, "result_count": 2})
    write_json(tmp_path, episode / "evidence/geometry-items.json", {"items": members, "item_count": 2})
    write_json(tmp_path, episode / "reviews/sample-set.json", {"sample_set": {
        "stage_summary": {"approved_count": 2, "geocoded_count": 2},
    }})
    workflow = {"stages": [
        {"id": "structural_qaqc", "metrics": {"approved_review_count": 1, "addressable_count": 2}},
        {"id": "address", "metrics": {"partial_component_bundle_count": 1, "target_count": 2}},
    ]}
    write_json(tmp_path, episode / "reviews/workflow-status.json", workflow)
    qa = {"component_bundle_reviews": [
        {"item_id": "kept", "recommended_action": "keep", "counts_toward_target_approved": True},
        {"item_id": "partial", "recommended_action": "review", "counts_toward_target_approved": False},
        {"item_id": "held", "recommended_action": "reject", "counts_toward_target_approved": False},
    ]}
    result = school_reconciliation(Archive(tmp_path), episode, qa, {"kept": {}})
    assert result["automated_final_exports"] == 1
    assert result["geometry_processed"] == 2
    assert result["addressable_partial_ids"] == ["partial"]
    assert result["held_before_enrichment_ids"] == ["held"]
    workflow["stages"][1]["metrics"]["partial_component_bundle_count"] = 0
    write_json(tmp_path, episode / "reviews/workflow-status.json", workflow)
    with pytest.raises(ValueError, match="school stage counts"):
        school_reconciliation(Archive(tmp_path), episode, qa, {"kept": {}})


def test_curator_decisions_are_bound_to_package_and_require_corrected_text(stadium, tmp_path):
    root, _ = stadium
    output = tmp_path / "review"
    result = command(root, output)
    assert result.returncode == 0, result.stderr
    package_path, decision_path = output / "review-package.json", output / "scientist-decisions.json"
    package = json.loads(package_path.read_text())
    template = json.loads(decision_path.read_text())
    target = package["episodes"][0]["claims"][0]["target_id"]
    template["decisions"] = [{
        "target_id": target, "action": "correct", "reviewer": "Scientist",
        "rationale": "Clarify the measurement scope.",
    }]
    write_json(output, decision_path.name, template)
    result = command("--validate-decisions", package_path, decision_path)
    assert result.returncode != 0
    assert "corrected interpretation" in result.stderr
    template["decisions"][0]["corrected_interpretation"] = "Event attendance over the full event."
    write_json(output, decision_path.name, template)
    result = command("--validate-decisions", package_path, decision_path)
    assert result.returncode == 0, result.stderr
    result = command(root, output)
    assert result.returncode != 0
    assert json.loads(decision_path.read_text()) == template
    package_path.write_bytes(package_path.read_bytes() + b"\n")
    result = command("--validate-decisions", package_path, decision_path)
    assert result.returncode != 0
    assert "package digest" in result.stderr

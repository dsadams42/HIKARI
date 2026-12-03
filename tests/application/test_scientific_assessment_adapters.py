import hashlib
import json

import pytest

from hikari.evidence.scientific_assessment_adapters import SCIENTIFIC_ASSESSMENT_OPERATORS


def _claim(claim_id, value, *, origin=None, artifact=None, fragment=None, **changes):
    return {
        "claim_id": claim_id, "value": value, "origin_id": origin or claim_id,
        "quantity": "plot_count", "unit": "count", "area_ids": ["fictional-area"],
        "observed_from": "2025-01-01", "observed_through": "2025-01-31", "published_on": "2025-02-01",
        "citation": {
            "artifact_id": f"artifact-{artifact or claim_id}",
            "artifact_sha256": hashlib.sha256((artifact or claim_id).encode()).hexdigest(),
            "fragment_id": fragment or f"fragment-{claim_id}",
        },
        **changes,
    }


def _report(tmp_path, capability, claims, **configuration):
    path = tmp_path / "documentary-claims.json"
    path.write_text(json.dumps({"claims": claims}), encoding="utf-8")
    return _assess(tmp_path, capability, path, **configuration)


def _assess(workspace, capability, path, **configuration):
    definition = SCIENTIFIC_ASSESSMENT_OPERATORS[capability]
    assert definition.inputs == {"evidence": ("feasibility_evidence",)}
    result = definition.execute(
        definition.config_model.model_validate(configuration), {"evidence": path}, workspace=workspace, provider=None,
    )
    report = json.loads(result["report"])
    assert report["evidence_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report["scientific_approval_required"] is True
    return report


def test_documented_repeats_and_revisions_keep_source_direction(tmp_path):
    report = _report(tmp_path, "source_relationship_assessment", [
        _claim("original", "14", origin="survey", artifact="first", fragment="section-a"),
        _claim("mirror", "14.0", origin="mirror", artifact="first", fragment="section-a"),
        _claim("reprint", "14", origin="survey", reports_claim_id="original"),
        _claim("revision", "16", origin="survey", revises_claim_id="original", published_on="2025-02-02"),
        _claim("separate", "14", origin="separate"),
    ])
    relationships = {(edge["claim_id"], edge["related_claim_id"]): edge["kind"] for edge in report["relationships"]}
    assert relationships[("reprint", "original")] == "declared_repeat"
    assert relationships[("revision", "original")] == "declared_revision"
    assert relationships[("mirror", "original")] == "same_documented_estimate"
    assert relationships[("original", "separate")] == "independence_unestablished"
    assert report["independence_verified"] is False


def test_same_artifact_does_not_make_different_values_a_repeat(tmp_path):
    report = _report(tmp_path, "source_relationship_assessment", [
        _claim("first", "14", artifact="same", fragment="same-fragment"),
        _claim("second", "17", artifact="same", fragment="same-fragment"),
    ])
    assert [(edge["kind"], edge["basis"]) for edge in report["relationships"]] == [
        ("shared_source", ["shared_artifact_sha256", "shared_fragment_id"]),
    ]


def test_bounded_relationships_keep_declared_links_and_count_omissions(tmp_path):
    report = _report(tmp_path, "source_relationship_assessment", [
        _claim("older", "14", origin="survey"), _claim("parallel", "18"),
        _claim("revision", "16", origin="survey", revises_claim_id="older", published_on="2025-02-02"),
        _claim("future", "17", published_on="2025-03-01"),
    ], as_of="2025-02-28", max_relationships=1)
    assert [edge["kind"] for edge in report["relationships"]] == ["declared_revision"]
    assert report["relationship_counts"]["declared_revision"] == 1
    assert report["relationship_counts"]["independence_unestablished"] == 2
    assert report["omitted_relationship_count"] == 2
    assert report["excluded_after_cutoff_claim_ids"] == ["future"]


def test_reconciliation_preserves_conflicting_exact_values_without_selecting_a_winner(tmp_path):
    claims = [
        _claim("first", "12345678901234567890.1", origin="survey", review_status="reviewed"),
        _claim("revision", "12345678901234567890.2", origin="survey", revises_claim_id="first", published_on="2025-02-02"),
        _claim("same-as-first", "12345678901234567890.10"),
        _claim("different-method", "16", qualifiers=["Method B"]),
        _claim("unknown-period", "17", observed_from=None, observed_through=None),
        _claim("rejected", "18", review_status="rejected"),
    ]
    path = tmp_path / "documentary-claims.json"
    raw = json.dumps({"claims": claims}).replace('"12345678901234567890.1"', "12345678901234567890.1")
    path.write_text(raw, encoding="utf-8")
    report = _assess(tmp_path, "claim_reconciliation", path)
    conflicts = [item for item in report["findings"] if item["finding"] == "documentary_conflict"]
    assert len(conflicts) == 1
    assert conflicts[0]["values"] == [
        {"value": "12345678901234567890.1", "claim_ids": ["first", "same-as-first"]},
        {"value": "12345678901234567890.2", "claim_ids": ["revision"]},
    ]
    retained = {claim["claim_id"]: claim for claim in report["claims"]}
    assert set(retained) == {claim["claim_id"] for claim in claims}
    assert retained["revision"]["revises_claim_id"] == "first"
    assert retained["first"]["citation"]["fragment_id"] == "fragment-first"
    assert any(item["finding"] == "scope_incomplete" for item in report["findings"])
    assert report["excluded_rejected_claim_ids"] == ["rejected"]


@pytest.mark.parametrize("capability", ["source_relationship_assessment", "claim_reconciliation"])
def test_invalid_or_scope_mismatched_relationship_declarations_fail_closed(tmp_path, capability):
    with pytest.raises(ValueError, match="repeated report must preserve the value"):
        _report(tmp_path, capability, [
            _claim("source", "14", origin="shared"),
            _claim("misquote", "15", origin="shared", reports_claim_id="source"),
        ])
    with pytest.raises(ValueError, match="same quantity, unit, geography"):
        _report(tmp_path, capability, [
            _claim("source", "14", origin="shared"),
            _claim("mismatch", "14", origin="shared", reports_claim_id="source", area_ids=["different-area"]),
        ])

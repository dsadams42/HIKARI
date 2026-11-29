from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from hikari.evidence.models import ArtifactType, EvidenceFragment, EvidenceLocation, SourceArtifact
from hikari.inventory.feasibility import assess_feasibility
from hikari.persistence.database import Database
from hikari.persistence.repository import ScientificRepository


def _citation(label: str) -> dict:
    return {
        "artifact_id": f"artifact-{label}",
        "artifact_sha256": hashlib.sha256(label.encode()).hexdigest(),
        "fragment_id": f"fragment-{label}",
        "source_uri": f"https://bulletin.example/{label}",
        "location": {"page": 2},
    }


def _claim(label: str, value: int, **changes) -> dict:
    return {
        "claim_id": label,
        "area_ids": ["north"],
        "quantity": "arrivals",
        "unit": "people",
        "value": value,
        "observed_from": "2026-01-01",
        "observed_through": "2026-01-05",
        "published_on": "2026-01-06",
        "origin_id": "registry-one",
        "review_status": "reviewed",
        "citation": _citation(label),
    } | changes


def _write_inputs(tmp_path: Path, claims: list[dict], **policy_changes) -> tuple[Path, Path]:
    policy = {
        "objective": "Could the fictional district account for changes in people present?",
        "as_of": "2026-01-10",
        "window_start": "2026-01-01",
        "window_end": "2026-01-05",
        "area_ids": ["north", "south"],
        "requirements": [{
            "requirement_id": "arrival-count", "quantity": "arrivals", "unit": "people",
            "min_independent_sources": 2,
        }],
        "methodologies": [{
            "method_id": "balance", "description": "Compare separately measured flow series.",
            "required_requirements": ["arrival-count"], "required_sampled_datasets": ["extent"],
            "assumptions": ["Geographic definitions align."],
            "unresolved_requirements": ["The departure series still needs collection."],
        }],
    } | policy_changes
    evidence = {
        "claims": claims,
        "datasets": [{
            "dataset_id": "extent", "title": "Fictional extent collection",
            "publisher": "Fictional reporting office",
            "coverage": "north and south",
            "documentation_citation": _citation("dataset"),
            "access_status": "documented", "access_conditions": "Registration required.",
        }],
    }
    paths = tmp_path / "policy.json", tmp_path / "evidence.json"
    for path, payload in zip(paths, (policy, evidence), strict=True):
        path.write_text(json.dumps(payload), encoding="utf-8")
    return paths


def test_report_preserves_event_claims_and_can_conclude_insufficient(tmp_path: Path) -> None:
    policy, evidence = _write_inputs(tmp_path, [
        _claim("original", 10),
        _claim("revision", 12, revises_claim_id="original", published_on="2026-01-07"),
        _claim("repeated", 12, reports_claim_id="revision", published_on="2026-01-08"),
        _claim("discordant", 15, origin_id="registry-two"),
        _claim("households", 5, unit="households"),
        _claim("overlap", 20, area_ids=["north", "south"], origin_id="regional-survey"),
        _claim("undated", 3, observed_from=None, observed_through=None, origin_id="undated"),
        _claim("after-cutoff", 12, published_on="2026-01-11", origin_id="future"),
    ])

    report = assess_feasibility(policy, evidence).model_dump(mode="json")

    assert report["finding"] == "insufficient_evidence"
    claims = {row["claim"]["claim_id"]: row for row in report["evidence_table"]}
    assert set(claims) == {"original", "revision", "repeated", "discordant", "households", "overlap", "undated", "after-cutoff"}
    assert claims["revision"]["claim"]["citation"]["location"]["page"] == 2
    assert {"superseded"} <= set(claims["original"]["limitations"])
    assert {"repeated_report"} <= set(claims["repeated"]["limitations"])
    assert {"publication_after_cutoff"} <= set(claims["after-cutoff"]["limitations"])
    assert {"observation_dates_unknown"} <= set(claims["undated"]["limitations"])
    assert {"overlapping_geography", "combined_geography"} <= set(claims["overlap"]["limitations"])
    assert {"quantity_or_unit_outside_scope"} <= set(claims["households"]["limitations"])
    by_area = {item["area_id"]: item for item in report["requirements"]}
    assert by_area["north"]["finding"] == "conflicting_evidence"
    assert by_area["north"]["evidence_claim_ids"] == ["discordant", "revision"]
    assert by_area["south"]["finding"] == "insufficient_evidence"
    assert report["dataset_inventory"][0]["access_status"] == "documented"
    assert report["methodologies"][0]["finding"] == "prerequisites_unmet"
    assert report["policy_sha256"] == hashlib.sha256(policy.read_bytes()).hexdigest()
    assert report["evidence_sha256"] == hashlib.sha256(evidence.read_bytes()).hexdigest()


def test_matching_reviewed_evidence_can_satisfy_a_precondition(tmp_path: Path) -> None:
    policy, evidence = _write_inputs(
        tmp_path,
        [
            _claim("independent-one", 10),
            _claim("independent-two", 10, origin_id="registry-two"),
            _claim("same-artifact", 10, origin_id="duplicated", citation=_citation("independent-two")),
            _claim("unreviewed-source", 99, origin_id="other", review_status="unreviewed"),
        ],
        area_ids=["north"],
        methodologies=[{
            "method_id": "flow", "description": "Use two independent record systems.",
            "required_requirements": ["arrival-count"],
        }],
    )

    report = assess_feasibility(policy, evidence).model_dump(mode="json")

    assert report["finding"] == "evidence_ready_for_review"
    assert report["requirements"][0]["independent_source_count"] == 2
    assert report["methodologies"][0]["finding"] == "candidate_for_review"
    assert report["scientific_approval_required"] is True


def test_revisions_must_link_compatible_claims(tmp_path: Path) -> None:
    policy, evidence = _write_inputs(
        tmp_path,
        [_claim("base", 5), _claim("bad", 12, revises_claim_id="base", unit="households")],
    )

    with pytest.raises(ValueError, match="Revision or repeated report must refer to the same quantity"):
        assess_feasibility(policy, evidence)


def test_sensitive_url_and_invalid_bundle_shape_are_rejected(tmp_path: Path) -> None:
    citation = _citation("with-secret") | {"source_uri": "https://example.org/report?token=secret"}
    policy, evidence = _write_inputs(tmp_path, [_claim("bad", 12, citation=citation)])

    with pytest.raises(ValueError, match="safe public HTTP URL") as error:
        assess_feasibility(policy, evidence)
    assert "token=secret" not in str(error.value)


def test_later_publication_cannot_remove_evidence_available_as_of_the_report(tmp_path: Path) -> None:
    policy, evidence = _write_inputs(
        tmp_path,
        [
            _claim("original", 12),
            _claim("revision", 15, revises_claim_id="original", published_on="2026-01-11"),
            _claim("independent", 12, origin_id="second"),
        ],
        area_ids=["north"],
        methodologies=[],
    )

    report = assess_feasibility(policy, evidence).model_dump(mode="json")

    assert report["requirements"][0]["evidence_claim_ids"] == ["independent", "original"]
    assert report["finding"] == "evidence_ready_for_review"


def test_alternative_method_requirements_can_remain_unresolved(tmp_path: Path) -> None:
    policy, evidence = _write_inputs(
        tmp_path, [_claim("arrivals", 12)], area_ids=["north"],
        requirements=[
            {"requirement_id": "arrival-count", "quantity": "arrivals", "unit": "people"},
            {
                "requirement_id": "household-count", "quantity": "arrivals", "unit": "households",
                "required_for_overall_assessment": False,
            },
        ],
        methodologies=[
            {"method_id": "arrivals", "description": "Review arrival registers.", "required_requirements": ["arrival-count"]},
            {"method_id": "households", "description": "Review households separately.", "required_requirements": ["household-count"]},
        ],
    )

    report = assess_feasibility(policy, evidence)

    assert report.finding == "evidence_ready_for_review"
    assert [item.finding for item in report.methodologies] == ["candidate_for_review", "prerequisites_unmet"]


def test_feasibility_can_cross_check_report_citations_against_saved_lineage(tmp_path: Path) -> None:
    repository = ScientificRepository(Database(tmp_path / "hikari.sqlite3"))
    raw_citation = _citation("archived")
    with repository.atomic() as records:
        records.add_artifact(SourceArtifact(
            artifact_id=raw_citation["artifact_id"], source_uri=raw_citation["source_uri"],
            artifact_type=ArtifactType.DOCUMENT, content_hash=raw_citation["artifact_sha256"],
            local_path="objects/archived.bin",
        ))
        records.add_fragment(EvidenceFragment(
            fragment_id=raw_citation["fragment_id"], artifact_id=raw_citation["artifact_id"],
            content="The archived report recorded 12 arrivals.",
            location=EvidenceLocation(page=2, section="Summary"), extraction_method="fixture",
        ))
    policy, evidence = _write_inputs(tmp_path, [_claim("archived", 12)])
    bundle = json.loads(evidence.read_bytes())
    bundle["datasets"] = []
    bundle["claims"][0]["citation"]["excerpt"] = "12 arrivals."
    evidence.write_text(json.dumps(bundle), encoding="utf-8")

    assert assess_feasibility(policy, evidence, repository=repository).citation_verification == "repository_links_checked"

    bundle["claims"][0]["citation"]["location"]["page"] = 99
    evidence.write_text(json.dumps(bundle), encoding="utf-8")
    with pytest.raises(ValueError, match="match the stored evidence"):
        assess_feasibility(policy, evidence, repository=repository)

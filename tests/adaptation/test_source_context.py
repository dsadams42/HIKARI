from __future__ import annotations

import json

import pytest

from hikari.adaptation.single_pass import _context
from hikari.adaptation.source_context import SourceContextLimits, build_source_context
from hikari.demonstrations.models import (
    DatasetPartition,
    DemonstrationCollection,
    ProjectDemonstration,
    TaskInputArtifact,
    TaskOutputArtifact,
)
from hikari.demonstrations.profiling import profile_csv
from hikari.demonstrations.sources import (
    EvidenceRelationshipStatus,
    EvidenceVerificationStatus,
    HistoricalCandidateClaim,
    HistoricalCitationScope,
    HistoricalEvidenceLink,
    HistoricalSource,
    HistoricalSourcePacket,
)

HASH = "1" * 64


def _source(source_id: str, *, media_type: str = "text/markdown") -> HistoricalSource:
    return HistoricalSource.model_validate(
        {
            "source_id": source_id,
            "cited_uri": f"https://example.org/{source_id}",
            "media_type": media_type,
            "provider": "historical-corpus",
            "fidelity": "normalized_source",
            "status": "archived",
            "artifact_id": f"artifact-{source_id}",
        }
    )


def _claim(
    claim_id: str,
    observation_id: str,
    field_name: str,
    *,
    row_index: int = 0,
) -> HistoricalCandidateClaim:
    return HistoricalCandidateClaim.model_validate(
        {
            "claim_id": claim_id,
            "observation_id": observation_id,
            "row_index": row_index,
            "field_name": field_name,
            "reported_value": "42",
            "unit": "people",
        }
    )


def _scope(scope_id: str, claim_ids: tuple[str, ...], source_ids: tuple[str, ...]) -> HistoricalCitationScope:
    return HistoricalCitationScope(
        scope_id=scope_id,
        observation_id="facility-one",
        claim_ids=claim_ids,
        source_ids=source_ids,
    )


def _link(
    link_id: str,
    claim_id: str,
    source_id: str,
    *,
    relationship: EvidenceRelationshipStatus = EvidenceRelationshipStatus.SUPPORTED,
    verification: EvidenceVerificationStatus = EvidenceVerificationStatus.VERIFIED,
) -> HistoricalEvidenceLink:
    verified = verification is EvidenceVerificationStatus.VERIFIED
    return HistoricalEvidenceLink(
        link_id=link_id,
        claim_id=claim_id,
        source_id=source_id,
        segment_id="segment-one" if verified else None,
        supporting_quote="reported 42 people" if verified else None,
        excerpt="Example Plant reported 42 people at the facility." if verified else None,
        relationship_status=relationship,
        verification_status=verification,
        character_start=14 if verified else None,
        character_end=32 if verified else None,
        value_match=True if verified else None,
        unit_match=True if verified else None,
        provider="mock-linker",
    )


def _demo(
    packet: HistoricalSourcePacket | None,
    *,
    partition: DatasetPartition = DatasetPartition.ADAPTATION,
    metadata: dict[str, object] | None = None,
) -> ProjectDemonstration:
    return ProjectDemonstration(
        demonstration_id="demo-one",
        project_id="project-one",
        task_input=TaskInputArtifact(
            artifact_id="artifact-input",
            original_name="input.json",
            file_format="json",
            content_hash=HASH,
            original_content='{"country": "Germany"}',
            parsed={"country": "Germany"},
            profile={"leaf_paths": []},
        ),
        task_output=TaskOutputArtifact(
            artifact_id="artifact-output",
            original_name="output.csv",
            file_format="csv",
            content_hash=HASH,
            profile=profile_csv(
                "item_id,employee_count,source_url\n"
                "facility-one,42,https://example.org/source-one\n"
            ).model_dump(mode="json"),
        ),
        source_packet=packet,
        metadata=metadata or {},
        partition=partition,
    )


def test_builds_claim_linked_source_context() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"),),
        claims=(_claim("claim-one", "facility-one", "employee_count"),),
        citation_scopes=(_scope("scope-one", ("claim-one",), ("source-one",)),),
        evidence_links=(_link("link-one", "claim-one", "source-one"),),
    )

    context = build_source_context(_demo(packet))

    assert context["source_count"] == 1
    assert context["candidate_claim_count"] == 1
    assert context["verified_link_count"] == 1
    assert context["unresolved_claim_count"] == 0
    assert context["sources"][0]["uri"] == "https://example.org/source-one"
    claim = context["claims"][0]
    assert claim["claim_id"] == "claim-one"
    assert claim["field_name"] == "employee_count"
    assert claim["verified_evidence"] == [{
        "link_id": "link-one",
        "source_id": "source-one",
        "source_uri": "https://example.org/source-one",
        "source_fidelity": "normalized_source",
        "relationship_status": "supported",
        "verification_status": "verified",
        "supporting_quote": "reported 42 people",
        "excerpt": "Example Plant reported 42 people at the facility.",
        "provider": "mock-linker",
    }]
    assert claim["review_outcomes"] == []


def test_source_context_exposes_operational_linking_readiness() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"),),
        claims=(_claim("claim-one", "facility-one", "employee_count"),),
    )
    readiness = {
        "demonstration_id": "example-001",
        "status": "ready",
        "candidate_claim_count": 1,
        "selected_claim_count": 1,
        "verified_selected_claim_count": 1,
        "verified_observation_count": 1,
        "required_verified_claim_count": 1,
        "required_verified_observation_count": 1,
        "batch_count": 1,
        "completed_batch_count": 1,
    }

    context = build_source_context(
        _demo(packet, metadata={"historical_evidence_readiness": readiness})
    )

    assert context["operational_readiness"] == readiness


def test_unverified_or_unsupported_links_never_masquerade_as_verified_evidence() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"),),
        claims=(_claim("claim-one", "facility-one", "employee_count"),),
        citation_scopes=(_scope("scope-one", ("claim-one",), ("source-one",)),),
        evidence_links=(
            _link(
                "link-one",
                "claim-one",
                "source-one",
                relationship=EvidenceRelationshipStatus.UNSUPPORTED,
                verification=EvidenceVerificationStatus.UNVERIFIED,
            ),
        ),
    )

    context = build_source_context(_demo(packet))

    assert context["verified_link_count"] == 0
    assert context["unsupported_link_count"] == 1
    assert context["unresolved_claim_count"] == 1
    assert context["claims"][0]["verified_evidence"] == []
    assert context["claims"][0]["review_outcomes"] == [{
        "link_id": "link-one",
        "source_id": "source-one",
        "relationship_status": "unsupported",
        "verification_status": "unverified",
    }]
    assert build_source_context(_demo(packet), verified_only=True) == {
        "sources": [], "claims": [], "truncated": False,
    }


def test_isolated_grounding_exposes_only_verified_links_for_projected_fields() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"), _source("source-hidden")),
        claims=(_claim("claim-one", "facility-one", "employee_count"), _claim("claim-hidden", "facility-one", "review-note")),
        citation_scopes=(_scope("scope-one", ("claim-one", "claim-hidden"), ("source-one", "source-hidden")),),
        evidence_links=(_link("link-one", "claim-one", "source-one"), _link("link-hidden", "claim-hidden", "source-hidden")),
    )
    collection = DemonstrationCollection(
        collection_id="collection-one", project_id="project-one", demonstrations=(_demo(packet),),
        partition=DatasetPartition.ADAPTATION, metadata={"isolated_supervision": True},
    )
    result = _context(collection)["demonstrations"][0]["historical_source_evidence"]
    assert result["claims"][0]["verified_evidence"][0]["supporting_quote"] == "reported 42 people"
    wire = json.dumps(result)
    assert all(label not in wire for label in ("source-hidden", "review_outcomes", "excerpt"))


def test_claim_selection_preserves_field_and_observation_diversity() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"), _source("source-two"), _source("source-three")),
        claims=(
            _claim("claim-one", "facility-one", "employee_count"),
            _claim("claim-two", "facility-one", "employee_count"),
            _claim("claim-three", "facility-two", "reported_area"),
        ),
    )

    context = build_source_context(
        _demo(packet), limits=SourceContextLimits(max_claims=2, max_sources=3)
    )

    assert {item["field_name"] for item in context["claims"]} == {
        "employee_count",
        "reported_area",
    }
    assert {item["observation_id"] for item in context["claims"]} == {
        "facility-one",
        "facility-two",
    }


def test_claim_selection_prioritizes_verified_evidence_over_unresolved_candidates() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"),),
        claims=(
            _claim("claim-a-unresolved", "facility-one", "alpha_field"),
            _claim("claim-z-verified", "facility-two", "zeta_field"),
        ),
        citation_scopes=(
            _scope(
                "scope-one",
                ("claim-a-unresolved", "claim-z-verified"),
                ("source-one",),
            ),
        ),
        evidence_links=(
            _link("link-one", "claim-z-verified", "source-one"),
        ),
    )

    context = build_source_context(
        _demo(packet), limits=SourceContextLimits(max_claims=1)
    )

    assert [item["claim_id"] for item in context["claims"]] == ["claim-z-verified"]
    assert context["claims"][0]["verified_evidence"]


def test_context_limits_are_deterministic_and_bound_excerpts_and_total_size() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"), _source("source-two"), _source("source-three")),
        claims=tuple(
            _claim(
                f"claim-{name}",
                f"facility-{name}",
                f"field-{name}",
            )
            for name in ("one", "two", "three")
        ),
    )
    limits = SourceContextLimits(
        max_claims=2,
        max_sources=2,
        max_excerpt_characters=24,
        max_total_characters=1800,
    )

    first = build_source_context(_demo(packet), limits=limits)
    second = build_source_context(_demo(packet), limits=limits)

    assert first == second
    assert len(first["claims"]) == 2
    assert all(not item["verified_evidence"] for item in first["claims"])
    assert len(json.dumps(first, sort_keys=True)) <= 1800
    assert first["truncated"] is True


def test_binary_sources_expose_metadata_without_attempting_to_decode_content() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one", media_type="application/pdf"),),
        claims=(
            HistoricalCandidateClaim(
                claim_id="claim-one",
                observation_id="facility-one",
                row_index=0,
                field_name="employee_count",
                reported_value="42",
            ),
        ),
    )

    context = build_source_context(_demo(packet))

    assert context["sources"][0]["media_type"] == "application/pdf"
    assert "content" not in context["sources"][0]
    assert context["claims"][0]["verified_evidence"] == []


def test_holdout_source_packets_cannot_enter_adaptation_context() -> None:
    packet = HistoricalSourcePacket(sources=(_source("source-one"),))

    with pytest.raises(ValueError, match="adaptation partition"):
        build_source_context(_demo(packet, partition=DatasetPartition.HOLDOUT))


def test_single_pass_context_includes_bounded_historical_source_evidence() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"),),
        claims=(_claim("claim-one", "facility-one", "employee_count"),),
    )
    demo = _demo(packet)
    collection = DemonstrationCollection(
        collection_id="collection-one",
        project_id="project-one",
        partition=DatasetPartition.ADAPTATION,
        demonstrations=(demo,),
    )

    context = _context(collection)

    evidence = context["demonstrations"][0]["historical_source_evidence"]
    assert evidence["source_count"] == 1
    assert evidence["claims"][0]["field_name"] == "employee_count"
    assert evidence["unresolved_claim_count"] == 1

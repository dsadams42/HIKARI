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
from hikari.demonstrations.sources import (
    HistoricalClaimLink,
    HistoricalSource,
    HistoricalSourcePacket,
)
from hikari.demonstrations.profiling import profile_csv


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
    source_id: str,
    observation_id: str,
    field_name: str,
    *,
    excerpt: str | None = None,
) -> HistoricalClaimLink:
    return HistoricalClaimLink.model_validate(
        {
            "claim_id": claim_id,
            "source_id": source_id,
            "observation_id": observation_id,
            "field_name": field_name,
            "reported_value": "42",
            "unit": "people",
            "supporting_quote": "reported 42 people",
            "excerpt": excerpt,
            "quote_located": True,
            "review_status": "verified_in_snapshot",
        }
    )


def _demo(
    packet: HistoricalSourcePacket | None,
    *,
    partition: DatasetPartition = DatasetPartition.ADAPTATION,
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
        partition=partition,
    )


def test_builds_claim_linked_source_context() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"),),
        claims=(
            _claim(
                "claim-one",
                "source-one",
                "facility-one",
                "employee_count",
                excerpt="Example Plant reported 42 people at the facility.",
            ),
        ),
    )

    context = build_source_context(_demo(packet))

    assert context["source_count"] == 1
    assert context["claim_count"] == 1
    assert context["sources"][0]["uri"] == "https://example.org/source-one"
    assert context["claims"][0] == {
        "claim_id": "claim-one",
        "observation_id": "facility-one",
        "field_name": "employee_count",
        "reported_value": "42",
        "unit": "people",
        "supporting_quote": "reported 42 people",
        "excerpt": "Example Plant reported 42 people at the facility.",
        "source_id": "source-one",
        "quote_located": True,
        "review_status": "verified_in_snapshot",
    }


def test_claim_selection_preserves_field_and_observation_diversity() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"), _source("source-two"), _source("source-three")),
        claims=(
            _claim("claim-one", "source-one", "facility-one", "employee_count"),
            _claim("claim-two", "source-two", "facility-one", "employee_count"),
            _claim("claim-three", "source-three", "facility-two", "reported_area"),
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


def test_context_limits_are_deterministic_and_bound_excerpts_and_total_size() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"), _source("source-two"), _source("source-three")),
        claims=tuple(
            _claim(
                f"claim-{name}",
                f"source-{name}",
                f"facility-{name}",
                f"field-{name}",
                excerpt=name * 200,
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
    assert all(len(item["excerpt"]) <= 24 for item in first["claims"])
    assert len(json.dumps(first, sort_keys=True)) <= 1800
    assert first["truncated"] is True


def test_binary_sources_expose_metadata_without_attempting_to_decode_content() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one", media_type="application/pdf"),),
        claims=(
            HistoricalClaimLink(
                claim_id="claim-one",
                source_id="source-one",
                observation_id="facility-one",
                field_name="employee_count",
                reported_value="42",
            ),
        ),
    )

    context = build_source_context(_demo(packet))

    assert context["sources"][0]["media_type"] == "application/pdf"
    assert "content" not in context["sources"][0]
    assert context["claims"][0]["excerpt"] is None


def test_holdout_source_packets_cannot_enter_adaptation_context() -> None:
    packet = HistoricalSourcePacket(sources=(_source("source-one"),))

    with pytest.raises(ValueError, match="adaptation partition"):
        build_source_context(_demo(packet, partition=DatasetPartition.HOLDOUT))


def test_single_pass_context_includes_bounded_historical_source_evidence() -> None:
    packet = HistoricalSourcePacket(
        sources=(_source("source-one"),),
        claims=(_claim("claim-one", "source-one", "facility-one", "employee_count"),),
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

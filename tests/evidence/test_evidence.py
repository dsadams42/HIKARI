from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from pydantic import ValidationError

from hikari.evidence.lineage import LineageGraph
from hikari.evidence.models import (
    ArtifactType,
    Derivation,
    EvidenceFragment,
    EvidenceLocation,
    Observation,
    ReviewDecision,
    ReviewState,
)
from hikari.evidence.store import ArtifactStore


def test_artifact_store_deduplicates_bytes_and_persists_metadata(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    first = store.put_bytes(
        b"synthetic measurement: 12 C",
        source_uri="https://example.test/a",
        artifact_type=ArtifactType.DOCUMENT,
        media_type="text/plain",
        publisher="publisher-a",
    )
    second = store.put_bytes(
        b"synthetic measurement: 12 C",
        source_uri="https://example.test/b",
        artifact_type=ArtifactType.DOCUMENT,
        media_type="text/plain",
        publisher="publisher-b",
    )

    assert first.artifact_id != second.artifact_id
    assert first.content_hash == second.content_hash
    assert store.get(first.artifact_id).source_uri == "https://example.test/a"
    assert store.get(second.artifact_id).source_uri == "https://example.test/b"
    assert store.get(first.artifact_id).publisher == "publisher-a"
    assert store.get(second.artifact_id).publisher == "publisher-b"
    assert store.read_bytes(first.artifact_id) == b"synthetic measurement: 12 C"
    assert store.get(first.artifact_id).content_hash == first.content_hash
    assert len(list((tmp_path / "objects").rglob("*.bin"))) == 1


def test_fragment_supports_precise_locations() -> None:
    fragment = EvidenceFragment(
        fragment_id="fragment-001",
        artifact_id="artifact-001",
        content="12 C",
        location=EvidenceLocation(page=2, section="Results", table="T1", row=3, column="Value"),
        extraction_method="synthetic-fixture",
    )

    assert fragment.location.page == 2
    assert fragment.location.column == "Value"


def test_observations_support_many_to_many_evidence_conflicts_and_missingness() -> None:
    first = Observation(
        observation_id="observation-001",
        entity_id="station-alpha",
        attribute_id="temperature",
        value=12.0,
        unit="Cel",
        evidence_fragment_ids=["fragment-001", "fragment-002"],
        conflict_group="temperature-alpha-2026-01",
    )
    second = Observation(
        observation_id="observation-002",
        entity_id="station-alpha",
        attribute_id="humidity",
        value=None,
        missing_reason="not reported",
        evidence_fragment_ids=["fragment-001"],
    )

    assert len(first.evidence_fragment_ids) == 2
    assert second.value is None and second.missing_reason == "not reported"


def test_missing_observation_requires_reason() -> None:
    with pytest.raises(ValidationError):
        Observation(
            observation_id="observation-001",
            entity_id="station-alpha",
            attribute_id="temperature",
            value=None,
        )


def test_derivation_and_review_states_are_explicit() -> None:
    derivation = Derivation(
        derivation_id="derivation-001",
        input_observation_ids=["observation-001", "observation-002"],
        output_observation_id="observation-003",
        rule_id="mean-temperature",
        computation="(10 + 14) / 2",
    )
    review = ReviewDecision(
        decision_id="review-001",
        target_id="observation-003",
        state=ReviewState.REQUIRES_HUMAN_REVIEW,
        rationale="Inputs conflict with another source.",
        reviewer_type="automated",
    )

    assert derivation.input_observation_ids == ("observation-001", "observation-002")
    assert review.state is ReviewState.REQUIRES_HUMAN_REVIEW


def test_lineage_reconstructs_transitive_observation_dependencies() -> None:
    fragments = [
        EvidenceFragment(
            fragment_id="fragment-a",
            artifact_id="artifact-a",
            content="10 C",
            extraction_method="fixture",
        ),
        EvidenceFragment(
            fragment_id="fragment-b",
            artifact_id="artifact-b",
            content="14 C",
            extraction_method="fixture",
        ),
    ]
    observations = [
        Observation(
            observation_id="observation-a",
            entity_id="station",
            attribute_id="temperature",
            value=10,
            evidence_fragment_ids=["fragment-a"],
        ),
        Observation(
            observation_id="observation-b",
            entity_id="station",
            attribute_id="temperature",
            value=14,
            evidence_fragment_ids=["fragment-b"],
        ),
        Observation(
            observation_id="observation-c",
            entity_id="station",
            attribute_id="mean",
            value=12,
        ),
        Observation(
            observation_id="observation-d",
            entity_id="station",
            attribute_id="normalized_mean",
            value=12,
        ),
    ]
    graph = LineageGraph(
        observations=observations,
        fragments=fragments,
        derivations=[
            Derivation(
                derivation_id="derive-c",
                input_observation_ids=["observation-a", "observation-b"],
                output_observation_id="observation-c",
                rule_id="combine-ab",
            ),
            Derivation(
                derivation_id="derive-d",
                input_observation_ids=["observation-c"],
                output_observation_id="observation-d",
                rule_id="normalize-c",
            ),
        ]
    )

    lineage = graph.trace_observation("observation-d")

    assert lineage.observation_ids == (
        "observation-a",
        "observation-b",
        "observation-c",
        "observation-d",
    )
    assert lineage.derivation_ids == ("derive-c", "derive-d")
    assert lineage.evidence_fragment_ids == ("fragment-a", "fragment-b")
    assert lineage.artifact_ids == ("artifact-a", "artifact-b")


def test_lineage_rejects_missing_fragment_mapping() -> None:
    graph = LineageGraph(
        derivations=[],
        observations=[
            Observation(
                observation_id="observation-a",
                entity_id="station",
                attribute_id="temperature",
                value=10,
                evidence_fragment_ids=["missing-fragment"],
            )
        ],
        fragments=[],
    )

    with pytest.raises(ValueError, match="unknown fragments"):
        graph.trace_observation("observation-a")


def test_lineage_rejects_duplicate_observation_and_fragment_ids() -> None:
    observation = Observation(
        observation_id="observation-a",
        entity_id="station",
        attribute_id="temperature",
        value=10,
    )
    fragment = EvidenceFragment(
        fragment_id="fragment-a",
        artifact_id="artifact-a",
        content="10 C",
        extraction_method="fixture",
    )
    with pytest.raises(ValueError, match="duplicate observation"):
        LineageGraph(
            derivations=[],
            observations=[observation, observation],
            fragments=[fragment],
        )
    with pytest.raises(ValueError, match="duplicate fragment"):
        LineageGraph(
            derivations=[],
            observations=[observation],
            fragments=[fragment, fragment],
        )


def test_artifact_store_closes_sqlite_handles_on_windows() -> None:
    with TemporaryDirectory() as directory:
        store = ArtifactStore(Path(directory))
        artifact = store.put_bytes(
            b"content",
            source_uri="synthetic://close-test",
            artifact_type=ArtifactType.DOCUMENT,
        )
        assert store.get(artifact.artifact_id).artifact_id == artifact.artifact_id

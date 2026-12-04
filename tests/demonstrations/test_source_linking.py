from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.core.contracts import ReasoningRequest
from hikari.demonstrations.models import DatasetPartition
from hikari.demonstrations.source_linking import (
    EvidenceLinkProposal,
    EvidenceReadinessStatus,
    HistoricalSourceSegment,
    SourceLinkingLimits,
    link_prepared_sources,
    segment_source_text,
    verify_link_proposals,
)
from hikari.demonstrations.source_preparation import (
    prepare_source_packets,
    write_source_packet,
)
from hikari.demonstrations.sources import (
    HistoricalCandidateClaim,
    HistoricalCitationScope,
    HistoricalSource,
    HistoricalSourcePacket,
    HistoricalSourceStatus,
    SourceFidelity,
    load_source_packet,
)


def _packet() -> HistoricalSourcePacket:
    return HistoricalSourcePacket(
        sources=(
            HistoricalSource(
                source_id="source-one",
                cited_uri="https://example.org/report",
                provider="historical-corpus",
                fidelity="original_bytes",
                status="archived",
            ),
            HistoricalSource(
                source_id="source-two",
                cited_uri="https://example.org/second",
                provider="historical-corpus",
                fidelity="original_bytes",
                status="archived",
            ),
        ),
        claims=(
            HistoricalCandidateClaim(
                claim_id="claim-count",
                observation_id="observation-one",
                row_index=0,
                field_name="measurement",
                reported_value="42",
            ),
            HistoricalCandidateClaim(
                claim_id="claim-name",
                observation_id="observation-one",
                row_index=0,
                field_name="name",
                reported_value="Example Station",
            ),
        ),
        citation_scopes=(
            HistoricalCitationScope(
                scope_id="scope-one",
                observation_id="observation-one",
                claim_ids=("claim-count", "claim-name"),
                source_ids=("source-one", "source-two"),
            ),
        ),
    )


def test_source_segmentation_is_stable_and_bounded() -> None:
    text = "First paragraph reports 42 units.\n\nSecond paragraph adds context."
    digest = hashlib.sha256(text.encode()).hexdigest()
    limits = SourceLinkingLimits(max_segment_characters=36, segment_overlap=8)

    first = segment_source_text("source-one", text, digest, limits)
    second = segment_source_text("source-one", text, digest, limits)

    assert first == second
    assert all(len(item.content) <= 36 for item in first)
    assert all(item.segment_id.startswith("segment-") for item in first)
    assert first[0].character_start == 0
    assert first[-1].character_end == len(text)


def test_verifier_preserves_multi_source_and_multi_claim_links() -> None:
    packet = _packet()
    segments = (
        HistoricalSourceSegment(
            segment_id="segment-one",
            source_id="source-one",
            content="Example Station reports 42 units.",
            character_start=0,
            character_end=33,
        ),
        HistoricalSourceSegment(
            segment_id="segment-two",
            source_id="source-two",
            content="The measured value for Example Station is 42.",
            character_start=0,
            character_end=45,
        ),
    )
    proposals = (
        EvidenceLinkProposal(
            claim_id="claim-count",
            source_id="source-one",
            segment_id="segment-one",
            supporting_quote="reports 42 units",
            relationship_status="supported",
            value_match=True,
        ),
        EvidenceLinkProposal(
            claim_id="claim-count",
            source_id="source-two",
            segment_id="segment-two",
            supporting_quote="value for Example Station is 42",
            relationship_status="supported",
            value_match=True,
        ),
        EvidenceLinkProposal(
            claim_id="claim-name",
            source_id="source-one",
            segment_id="segment-one",
            supporting_quote="Example Station",
            relationship_status="supported",
        ),
    )

    links, errors = verify_link_proposals(packet, segments, proposals, "mock")

    assert errors == ()
    assert len([item for item in links if item.claim_id == "claim-count"]) == 2
    assert len([item for item in links if item.source_id == "source-one"]) == 2
    assert all(item.verification_status == "verified" for item in links)


@pytest.mark.parametrize(
    ("proposal", "message"),
    [
        (
            EvidenceLinkProposal(
                claim_id="claim-invented",
                source_id="source-one",
                segment_id="segment-one",
                supporting_quote="42",
                relationship_status="supported",
            ),
            "unknown claim",
        ),
        (
            EvidenceLinkProposal(
                claim_id="claim-count",
                source_id="source-invented",
                segment_id="segment-one",
                supporting_quote="42",
                relationship_status="supported",
            ),
            "unknown source",
        ),
        (
            EvidenceLinkProposal(
                claim_id="claim-count",
                source_id="source-two",
                segment_id="segment-one",
                supporting_quote="42",
                relationship_status="supported",
            ),
            "segment belongs to another source",
        ),
        (
            EvidenceLinkProposal(
                claim_id="claim-count",
                source_id="source-one",
                segment_id="segment-one",
                supporting_quote="not in the source",
                relationship_status="supported",
            ),
            "quote is absent",
        ),
        (
            EvidenceLinkProposal(
                claim_id="claim-count",
                source_id="source-one",
                segment_id="segment-one",
                supporting_quote="reports 43 units",
                relationship_status="supported",
                value_match=True,
            ),
            "contradicts numeric value",
        ),
    ],
)
def test_verifier_rejects_invalid_link_proposals(
    proposal: EvidenceLinkProposal, message: str
) -> None:
    segments = (
        HistoricalSourceSegment(
            segment_id="segment-one",
            source_id="source-one",
            content="Example Station reports 43 units.",
            character_start=0,
            character_end=33,
        ),
    )

    links, errors = verify_link_proposals(_packet(), segments, (proposal,), "mock")

    assert links == ()
    assert any(message in error for error in errors)


def _prepared_folder(root: Path, *, with_snapshot: bool = True) -> Path:
    folder = root / "demo-one"
    folder.mkdir(parents=True)
    (folder / "input.json").write_text('{"project": "synthetic"}', encoding="utf-8")
    with (folder / "output.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["name", "measurement", "reference"]
        )
        writer.writeheader()
        writer.writerow(
            {
                "name": "Example Station",
                "measurement": "42",
                "reference": "https://example.org/report",
            }
        )
    prepare_source_packets(root)
    if not with_snapshot:
        return folder
    packet = load_source_packet(folder)
    assert packet is not None
    content = b"Example Station reports 42 units."
    relative = Path("source_artifacts") / packet.sources[0].source_id / "snapshot.md"
    destination = folder / "evidence" / relative
    destination.parent.mkdir(parents=True)
    destination.write_bytes(content)
    source = packet.sources[0].model_copy(
        update={
            "snapshot_path": relative.as_posix(),
            "content_hash": hashlib.sha256(content).hexdigest(),
            "media_type": "text/markdown",
            "fidelity": SourceFidelity.ORIGINAL_BYTES,
            "status": HistoricalSourceStatus.ARCHIVED,
        }
    )
    write_source_packet(folder, packet.model_copy(update={"sources": (source,)}))
    return folder


def _multi_scope_folder(root: Path, scope_count: int = 5) -> Path:
    folder = root / "demo-many"
    folder.mkdir(parents=True)
    content = " ".join(f"Observation {index} reports {index + 10} units." for index in range(scope_count))
    relative = Path("source_artifacts") / "source-one" / "snapshot.md"
    destination = folder / "evidence" / relative
    destination.parent.mkdir(parents=True)
    destination.write_text(content, encoding="utf-8")
    source = HistoricalSource(
        source_id="source-one",
        cited_uri="https://example.org/report",
        snapshot_path=relative.as_posix(),
        content_hash=hashlib.sha256(content.encode()).hexdigest(),
        media_type="text/markdown",
        provider="historical-corpus",
        fidelity="original_bytes",
        status="archived",
    )
    claims = tuple(
        HistoricalCandidateClaim(
            claim_id=f"claim-{index}",
            observation_id=f"observation-{index}",
            row_index=index,
            field_name=f"field-{index}",
            reported_value=str(index + 10),
        )
        for index in range(scope_count)
    )
    scopes = tuple(
        HistoricalCitationScope(
            scope_id=f"scope-{index}",
            observation_id=f"observation-{index}",
            claim_ids=(f"claim-{index}",),
            source_ids=("source-one",),
        )
        for index in range(scope_count)
    )
    write_source_packet(
        folder,
        HistoricalSourcePacket(sources=(source,), claims=claims, citation_scopes=scopes),
    )
    return folder


def test_linker_writes_verified_links_and_retries_one_invalid_response(
    tmp_path: Path,
) -> None:
    root = tmp_path / "demonstrations"
    folder = _prepared_folder(root)
    calls = 0

    def response(request: ReasoningRequest) -> dict[str, object]:
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"invalid": []}
        context = request.context
        claim = next(
            item for item in context["claims"] if item["field_name"] == "measurement"
        )
        segment = context["segments"][0]
        return {
            "links": [
                {
                    "claim_id": claim["claim_id"],
                    "source_id": segment["source_id"],
                    "segment_id": segment["segment_id"],
                    "supporting_quote": "reports 42 units",
                    "relationship_status": "supported",
                    "value_match": True,
                    "unit_match": None,
                }
            ]
        }

    report = link_prepared_sources(
        root,
        tmp_path / "workspace",
        MockReasoningBackend(response),
    )

    packet = load_source_packet(folder)
    assert packet is not None
    assert calls == 2
    assert report.verified_link_count == 1
    assert len(packet.evidence_links) == 1
    assert packet.evidence_links[0].supporting_quote == "reports 42 units"
    assert (folder / "evidence" / "source-linking.json").is_file()


def test_linker_leaves_missing_snapshots_unresolved(tmp_path: Path) -> None:
    root = tmp_path / "demonstrations"
    folder = _prepared_folder(root, with_snapshot=False)

    report = link_prepared_sources(
        root,
        tmp_path / "workspace",
        MockReasoningBackend({"links": []}),
    )

    packet = load_source_packet(folder)
    assert packet is not None
    assert report.verified_link_count == 0
    assert report.unresolved_claim_count == len(packet.claims)
    assert packet.evidence_links == ()


def test_linker_exhausts_one_repair_and_leaves_claims_unresolved(
    tmp_path: Path,
) -> None:
    root = tmp_path / "demonstrations"
    folder = _prepared_folder(root)
    calls = 0

    def invalid_response(_request: ReasoningRequest) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"invalid": []}

    report = link_prepared_sources(
        root,
        tmp_path / "workspace",
        MockReasoningBackend(invalid_response),
    )

    packet = load_source_packet(folder)
    assert packet is not None
    assert calls == 2
    assert report.verified_link_count == 0
    assert report.unresolved_claim_count == len(packet.claims)
    assert packet.evidence_links == ()


def test_linker_batches_four_citation_scopes_per_reasoning_call(
    tmp_path: Path,
) -> None:
    root = tmp_path / "demonstrations"
    _multi_scope_folder(root)
    calls = 0

    def response(_request: ReasoningRequest) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"links": []}

    report = link_prepared_sources(
        root,
        tmp_path / "workspace",
        MockReasoningBackend(response),
    )

    assert calls == 2
    assert report.batch_count == 2
    assert report.completed_batch_count == 2
    assert report.skipped_batch_count == 0
    assert report.readiness[0].status is EvidenceReadinessStatus.UNAVAILABLE


def test_linker_reports_ready_when_representative_thresholds_are_verified(
    tmp_path: Path,
) -> None:
    root = tmp_path / "demonstrations"
    _multi_scope_folder(root)

    def response(request: ReasoningRequest) -> dict[str, object]:
        segment = request.context["segments"][0]
        return {
            "links": [
                {
                    "claim_id": claim["claim_id"],
                    "source_id": segment["source_id"],
                    "segment_id": segment["segment_id"],
                    "supporting_quote": (
                        f"Observation {claim['row_index']} reports "
                        f"{claim['reported_value']} units."
                    ),
                    "relationship_status": "supported",
                    "value_match": True,
                }
                for claim in request.context["claims"]
            ]
        }

    report = link_prepared_sources(
        root,
        tmp_path / "workspace",
        MockReasoningBackend(response),
    )

    readiness = report.readiness[0]
    assert readiness.status is EvidenceReadinessStatus.READY
    assert readiness.verified_selected_claim_count == 5
    assert readiness.verified_observation_count == 5


def test_linker_reports_partial_when_only_some_representative_claims_verify(
    tmp_path: Path,
) -> None:
    root = tmp_path / "demonstrations"
    _multi_scope_folder(root)
    calls = 0

    def response(request: ReasoningRequest) -> dict[str, object]:
        nonlocal calls
        calls += 1
        if calls > 1:
            return {"links": []}
        claim = request.context["claims"][0]
        segment = request.context["segments"][0]
        return {
            "links": [
                {
                    "claim_id": claim["claim_id"],
                    "source_id": segment["source_id"],
                    "segment_id": segment["segment_id"],
                    "supporting_quote": (
                        f"Observation {claim['row_index']} reports "
                        f"{claim['reported_value']} units."
                    ),
                    "relationship_status": "supported",
                    "value_match": True,
                }
            ]
        }

    report = link_prepared_sources(
        root,
        tmp_path / "workspace",
        MockReasoningBackend(response),
    )

    assert report.readiness[0].status is EvidenceReadinessStatus.PARTIAL


def test_linker_resumes_without_repeating_completed_batches(tmp_path: Path) -> None:
    root = tmp_path / "demonstrations"
    folder = _multi_scope_folder(root)
    initial_calls = 0

    def interrupted(request: ReasoningRequest) -> dict[str, object]:
        nonlocal initial_calls
        initial_calls += 1
        if initial_calls == 2:
            raise RuntimeError("simulated interruption")
        return {"links": []}

    with pytest.raises(RuntimeError, match="simulated interruption"):
        link_prepared_sources(
            root,
            tmp_path / "workspace",
            MockReasoningBackend(interrupted),
        )

    assert initial_calls == 2
    assert (folder / "evidence" / "source-linking-checkpoint.json").is_file()

    resumed_calls = 0

    def resumed(_request: ReasoningRequest) -> dict[str, object]:
        nonlocal resumed_calls
        resumed_calls += 1
        return {"links": []}

    report = link_prepared_sources(
        root,
        tmp_path / "workspace",
        MockReasoningBackend(resumed),
    )

    assert resumed_calls == 1
    assert report.completed_batch_count == 2
    assert report.skipped_batch_count == 1


def test_resumed_report_preserves_checkpointed_validation_error_counts(
    tmp_path: Path,
) -> None:
    root = tmp_path / "demonstrations"
    _multi_scope_folder(root)
    limits = SourceLinkingLimits(max_retries=0)
    first = link_prepared_sources(
        root,
        tmp_path / "workspace",
        MockReasoningBackend({"invalid": []}),
        limits=limits,
    )

    resumed = link_prepared_sources(
        root,
        tmp_path / "workspace",
        MockReasoningBackend({"links": []}),
        limits=limits,
    )

    assert first.rejected_proposal_count == 2
    assert resumed.rejected_proposal_count == 2
    assert resumed.skipped_batch_count == 2


def test_linker_rechecks_batches_when_source_content_changes(tmp_path: Path) -> None:
    root = tmp_path / "demonstrations"
    folder = _multi_scope_folder(root)
    link_prepared_sources(
        root,
        tmp_path / "workspace",
        MockReasoningBackend({"links": []}),
    )
    packet = load_source_packet(folder)
    assert packet is not None
    source = packet.sources[0]
    assert source.snapshot_path is not None
    snapshot = folder / "evidence" / source.snapshot_path
    changed = snapshot.read_text(encoding="utf-8") + " Updated source content."
    snapshot.write_text(changed, encoding="utf-8")
    changed_source = source.model_copy(
        update={"content_hash": hashlib.sha256(changed.encode()).hexdigest()}
    )
    write_source_packet(
        folder, packet.model_copy(update={"sources": (changed_source,)})
    )
    calls = 0

    def response(_request: ReasoningRequest) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"links": []}

    report = link_prepared_sources(
        root,
        tmp_path / "workspace",
        MockReasoningBackend(response),
    )

    assert calls == 2
    assert report.skipped_batch_count == 0


def test_holdout_linking_is_rejected_before_reasoning(tmp_path: Path) -> None:
    root = tmp_path / "demonstrations"
    _prepared_folder(root)

    with pytest.raises(ValueError, match="adaptation partition"):
        link_prepared_sources(
            root,
            tmp_path / "workspace",
            MockReasoningBackend({"links": []}),
            partition=DatasetPartition.HOLDOUT,
        )

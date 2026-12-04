"""Prepare and review cited historical sources from a guided intake."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from hikari.acquisition.base import AcquisitionProvider
from hikari.backends.base import ReasoningBackend
from hikari.demonstrations.source_linking import (
    EvidenceReadinessStatus,
    link_prepared_sources,
    load_evidence_readiness,
)
from hikari.demonstrations.source_preparation import (
    prepare_source_packets,
    review_prepared_sources,
)
from hikari.demonstrations.source_review import HistoricalSourceReview
from hikari.demonstrations.sources import (
    EvidenceRelationshipStatus,
    EvidenceVerificationStatus,
    SourceFidelity,
    load_source_packet,
)
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import IntakeSession
from hikari.initialization.guided import _ReviewedScopeBackend
from hikari.initialization.historical_sources import (
    historical_corpus_path,
    materialize_historical_pairs,
)
from hikari.initialization.material_review import validated_historical_pairs


def prepare_intake_source_packets(engine: Elicitation, session: IntakeSession) -> Path:
    """Prepare and publish packets for one authorized set of historical pairs."""
    engine.assert_current_transfer_scope(session)
    pairs = validated_historical_pairs(engine, session)
    corpus = historical_corpus_path(engine, session, pairs)
    if corpus.is_dir():
        return corpus
    corpus.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=corpus.parent) as staging:
        prepared = Path(staging) / "demonstrations"
        materialize_historical_pairs(engine, pairs, prepared)
        prepare_source_packets(prepared)
        prepared.rename(corpus)
    return corpus


def intake_source_review_status(corpus: Path) -> dict[str, Any]:
    """Summarize portable packets without exposing source text or local paths."""
    sources: dict[str, Any] = {}
    packet_count = 0
    candidate_claim_count = 0
    citation_scope_count = 0
    evidence_link_count = 0
    verified_link_count = 0
    ambiguous_link_count = 0
    unsupported_link_count = 0
    unresolved_claim_count = 0
    reviewed_source_ids: set[str] = set()
    unavailable_source_ids: set[str] = set()
    live_review_enabled = False
    semantic_linking_enabled = False
    readiness_counts = {item.value: 0 for item in EvidenceReadinessStatus}
    for folder in sorted(path for path in corpus.iterdir() if path.is_dir()):
        packet = load_source_packet(folder)
        if packet is None:
            continue
        packet_count += 1
        live_review_enabled = live_review_enabled or (
            folder / "evidence" / "source-review.json"
        ).is_file()
        semantic_linking_enabled = semantic_linking_enabled or (
            folder / "evidence" / "source-linking.json"
        ).is_file()
        readiness = load_evidence_readiness(folder, packet)
        if readiness is not None:
            readiness_counts[readiness.status.value] += 1
        review_path = folder / "evidence" / "source-review.json"
        if review_path.is_file():
            review = HistoricalSourceReview.model_validate_json(
                review_path.read_text(encoding="utf-8")
            )
            for recheck in review.rechecks:
                if recheck.content_artifact_id is None:
                    unavailable_source_ids.add(recheck.source_id)
                else:
                    reviewed_source_ids.add(recheck.source_id)
        for source in packet.sources:
            sources.setdefault(source.cited_uri, source)
        candidate_claim_count += len(packet.claims)
        citation_scope_count += len(packet.citation_scopes)
        evidence_link_count += len(packet.evidence_links)
        verified_claim_ids = {
            item.claim_id
            for item in packet.evidence_links
            if item.verification_status is EvidenceVerificationStatus.VERIFIED
        }
        verified_link_count += sum(
            item.verification_status is EvidenceVerificationStatus.VERIFIED
            for item in packet.evidence_links
        )
        ambiguous_link_count += sum(
            item.relationship_status is EvidenceRelationshipStatus.AMBIGUOUS
            for item in packet.evidence_links
        )
        unsupported_link_count += sum(
            item.relationship_status is EvidenceRelationshipStatus.UNSUPPORTED
            for item in packet.evidence_links
        )
        unresolved_claim_count += len(
            {item.claim_id for item in packet.claims} - verified_claim_ids
        )
    assessed_readiness_count = sum(readiness_counts.values())
    if assessed_readiness_count and readiness_counts[EvidenceReadinessStatus.READY.value] == packet_count:
        operational_readiness = EvidenceReadinessStatus.READY.value
    elif assessed_readiness_count == readiness_counts[EvidenceReadinessStatus.UNAVAILABLE.value]:
        operational_readiness = EvidenceReadinessStatus.UNAVAILABLE.value
    elif assessed_readiness_count:
        operational_readiness = EvidenceReadinessStatus.PARTIAL.value
    else:
        operational_readiness = EvidenceReadinessStatus.UNAVAILABLE.value
    return {
        "cited_source_count": len(sources),
        "candidate_claim_count": candidate_claim_count,
        "citation_scope_count": citation_scope_count,
        "evidence_link_count": evidence_link_count,
        "verified_link_count": verified_link_count,
        "ambiguous_link_count": ambiguous_link_count,
        "unsupported_link_count": unsupported_link_count,
        "unresolved_claim_count": unresolved_claim_count,
        "reviewed_source_count": len(reviewed_source_ids),
        "unavailable_source_count": len(unavailable_source_ids),
        "provider": "codex-web",
        "fidelity": SourceFidelity.MODEL_MEDIATED_PROVISIONAL.value,
        "human_review_required": True,
        "live_review_enabled": live_review_enabled,
        "semantic_linking_enabled": semantic_linking_enabled,
        "operational_readiness": operational_readiness,
        "readiness_counts": readiness_counts,
    }


def empty_intake_source_review_status() -> dict[str, Any]:
    return {
        "cited_source_count": 0,
        "candidate_claim_count": 0,
        "citation_scope_count": 0,
        "evidence_link_count": 0,
        "verified_link_count": 0,
        "ambiguous_link_count": 0,
        "unsupported_link_count": 0,
        "unresolved_claim_count": 0,
        "reviewed_source_count": 0,
        "unavailable_source_count": 0,
        "provider": "codex-web",
        "fidelity": SourceFidelity.MODEL_MEDIATED_PROVISIONAL.value,
        "human_review_required": True,
        "live_review_enabled": False,
        "semantic_linking_enabled": False,
        "operational_readiness": EvidenceReadinessStatus.UNAVAILABLE.value,
        "readiness_counts": {item.value: 0 for item in EvidenceReadinessStatus},
    }


def prepare_intake_source_review(
    engine: Elicitation,
    session: IntakeSession,
) -> dict[str, Any]:
    pairs = validated_historical_pairs(engine, session)
    corpus = historical_corpus_path(engine, session, pairs)
    if corpus.is_dir():
        return intake_source_review_status(corpus)
    with TemporaryDirectory() as staging:
        preview = Path(staging) / "demonstrations"
        materialize_historical_pairs(engine, pairs, preview)
        prepare_source_packets(preview)
        return intake_source_review_status(preview)


def run_intake_source_review(
    engine: Elicitation,
    session: IntakeSession,
    workspace: Path,
    provider: AcquisitionProvider,
    *,
    allow_search: bool = True,
) -> dict[str, Any]:
    corpus = prepare_intake_source_packets(engine, session)
    report = review_prepared_sources(
        corpus,
        workspace,
        provider,
        allow_search=allow_search,
        assert_scope=lambda: engine.assert_current_transfer_scope(session),
    )
    status = intake_source_review_status(corpus)
    return {
        **status,
        "replacement_candidate_count": report.replacement_candidate_count,
        "review_report": json.loads(report.model_dump_json()),
    }


def run_intake_source_linking(
    engine: Elicitation,
    session: IntakeSession,
    workspace: Path,
    backend: ReasoningBackend,
) -> dict[str, Any]:
    """Link historical candidate claims to reviewed evidence through reasoning."""
    corpus = prepare_intake_source_packets(engine, session)
    report = link_prepared_sources(corpus, workspace, _ReviewedScopeBackend(engine, session, backend))
    return {
        **intake_source_review_status(corpus),
        "linking_report": json.loads(report.model_dump_json()),
    }


__all__ = [
    "empty_intake_source_review_status",
    "intake_source_review_status",
    "prepare_intake_source_packets",
    "prepare_intake_source_review",
    "run_intake_source_linking",
    "run_intake_source_review",
]

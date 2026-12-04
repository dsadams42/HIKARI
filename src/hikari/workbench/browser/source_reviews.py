"""Prepare and review cited historical sources from a guided intake."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from hikari.acquisition.base import AcquisitionProvider
from hikari.demonstrations.source_preparation import (
    prepare_source_packets,
    review_prepared_sources,
)
from hikari.demonstrations.source_review import HistoricalSourceReview
from hikari.demonstrations.sources import (
    SourceFidelity,
    load_source_packet,
)
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import IntakeSession
from hikari.initialization.material_review import validated_historical_pairs


def _corpus_root(workspace: Path, session: IntakeSession) -> Path:
    return (
        workspace.resolve()
        / "historical-source-review"
        / "intakes"
        / session.session_id
        / f"revision-{session.revision}"
        / "demonstrations"
    )


def prepare_intake_source_packets(
    engine: Elicitation,
    session: IntakeSession,
    workspace: Path,
) -> Path:
    """Materialize eligible pairs into a revision-scoped source-review corpus."""
    corpus = _corpus_root(workspace, session)
    corpus.mkdir(parents=True, exist_ok=True)
    pairs = validated_historical_pairs(engine, session)
    for index, pair in enumerate(pairs, 1):
        folder = corpus / f"example-{index:03d}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "input.json").write_bytes(engine.approved_content(pair.task_input))
        (folder / "output.csv").write_bytes(engine.approved_content(pair.task_output))
    prepare_source_packets(corpus)
    return corpus


def intake_source_review_status(corpus: Path) -> dict[str, Any]:
    """Summarize portable packets without exposing source text or local paths."""
    sources: dict[str, Any] = {}
    claims: dict[str, Any] = {}
    reviewed_source_ids: set[str] = set()
    unavailable_source_ids: set[str] = set()
    live_review_enabled = False
    for folder in sorted(path for path in corpus.iterdir() if path.is_dir()):
        packet = load_source_packet(folder)
        if packet is None:
            continue
        live_review_enabled = live_review_enabled or (
            folder / "evidence" / "source-review.json"
        ).is_file()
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
        for claim in packet.claims:
            claims[claim.claim_id] = claim
    return {
        "cited_source_count": len(sources),
        "claim_count": len(claims),
        "reviewed_source_count": len(reviewed_source_ids),
        "unavailable_source_count": len(unavailable_source_ids),
        "quote_located_count": sum(claim.quote_located is True for claim in claims.values()),
        "provider": "codex-web",
        "fidelity": SourceFidelity.MODEL_MEDIATED_PROVISIONAL.value,
        "human_review_required": True,
        "live_review_enabled": live_review_enabled,
    }


def empty_intake_source_review_status() -> dict[str, Any]:
    return {
        "cited_source_count": 0,
        "claim_count": 0,
        "reviewed_source_count": 0,
        "unavailable_source_count": 0,
        "quote_located_count": 0,
        "provider": "codex-web",
        "fidelity": SourceFidelity.MODEL_MEDIATED_PROVISIONAL.value,
        "human_review_required": True,
        "live_review_enabled": False,
    }


def prepare_intake_source_review(
    engine: Elicitation,
    session: IntakeSession,
    workspace: Path,
) -> dict[str, Any]:
    corpus = prepare_intake_source_packets(engine, session, workspace)
    return intake_source_review_status(corpus)


def run_intake_source_review(
    engine: Elicitation,
    session: IntakeSession,
    workspace: Path,
    provider: AcquisitionProvider,
    *,
    allow_search: bool = True,
) -> dict[str, Any]:
    corpus = prepare_intake_source_packets(engine, session, workspace)
    report = review_prepared_sources(
        corpus,
        workspace,
        provider,
        allow_search=allow_search,
    )
    status = intake_source_review_status(corpus)
    return {
        **status,
        "replacement_candidate_count": report.replacement_candidate_count,
        "review_report": json.loads(report.model_dump_json()),
    }


__all__ = [
    "empty_intake_source_review_status",
    "intake_source_review_status",
    "prepare_intake_source_packets",
    "prepare_intake_source_review",
    "run_intake_source_review",
]

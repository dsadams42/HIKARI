"""Bind reviewed historical sources to the approved intake examples."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from hikari.demonstrations.source_linking import load_evidence_readiness
from hikari.demonstrations.sources import load_source_packet
from hikari.initialization.material_review import validated_historical_pairs

if TYPE_CHECKING:
    from hikari.initialization.elicitation import Elicitation
    from hikari.initialization.elicitation_models import IntakeSession
    from hikari.initialization.material_review import HistoricalPair


def _output_filename(pair: HistoricalPair) -> str:
    return "output" + Path(pair.task_output.resource.name).suffix.lower()


def historical_corpus_path(
    engine: Elicitation, session: IntakeSession, pairs: tuple[HistoricalPair, ...],
) -> Path:
    identity = [
        session.transfer_scope_revision,
        [(pair.task_input.resource_id, pair.task_input.sha256,
          pair.task_output.resource_id, pair.task_output.sha256) for pair in pairs],
    ]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    return engine.root / "historical-source-review" / session.session_id / key


def materialize_historical_pairs(
    engine: Elicitation, pairs: tuple[HistoricalPair, ...], corpus: Path,
) -> None:
    corpus.mkdir(parents=True, exist_ok=False)
    for index, pair in enumerate(pairs, 1):
        folder = corpus / f"example-{index:03d}"
        folder.mkdir()
        (folder / "input.json").write_bytes(engine.approved_content(pair.task_input))
        (folder / _output_filename(pair)).write_bytes(engine.approved_content(pair.task_output))


def reviewed_historical_corpus(
    engine: Elicitation, session: IntakeSession, pairs: tuple[HistoricalPair, ...],
) -> tuple[Path | None, str | None]:
    """Resolve and fingerprint locally linked packets for the exact authorized pairs."""
    corpus = historical_corpus_path(engine, session, pairs)
    if not pairs or not corpus.is_dir():
        return None, None
    engine.assert_current_transfer_scope(session)
    expected = {f"example-{index:03d}" for index in range(1, len(pairs) + 1)}
    if {folder.name for folder in corpus.iterdir() if folder.is_dir()} != expected:
        raise ValueError("The reviewed historical corpus does not match the approved pairs.")
    reviewed = []
    for index, pair in enumerate(pairs, 1):
        folder = corpus / f"example-{index:03d}"
        for filename, record in (("input.json", pair.task_input), (_output_filename(pair), pair.task_output)):
            if (folder / filename).read_bytes() != engine.approved_content(record):
                raise ValueError("A reviewed historical pair differs from the approved upload.")
        packet = load_source_packet(folder)
        readiness = load_evidence_readiness(folder, packet)
        reviewed.append([
            packet.model_dump(mode="json") if packet is not None else None,
            readiness.model_dump(mode="json") if readiness is not None else None,
        ])
    if not any(readiness is not None for _, readiness in reviewed):
        return None, None
    digest = hashlib.sha256(json.dumps(reviewed, sort_keys=True).encode()).hexdigest()
    return corpus, digest


def historical_evidence_changed(
    engine: Elicitation, session: IntakeSession, prior_digest: str | None,
) -> bool:
    pairs = validated_historical_pairs(engine, session)
    _, digest = reviewed_historical_corpus(engine, session, pairs)
    return digest != prior_digest

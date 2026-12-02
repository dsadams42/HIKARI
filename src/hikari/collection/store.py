"""SQLite persistence for multi-round collection coordination."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Generator
from contextlib import contextmanager

from hikari.acquisition.base import AcquisitionBudgetExceeded
from hikari.acquisition.models import RetrievedArtifact
from hikari.collection.models import TERMINAL_COLLECTION_STATES, CollectionRun
from hikari.discovery.service import DiscoveryResult
from hikari.persistence.database import Database


_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS collection_runs (
        collection_id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        state TEXT NOT NULL,
        content_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
)

_ATTEMPTS_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS collection_round_acquisition (
        collection_id TEXT NOT NULL REFERENCES collection_runs(collection_id),
        round_number INTEGER NOT NULL,
        acquisition_requests INTEGER NOT NULL DEFAULT 0,
        search_requests INTEGER NOT NULL DEFAULT 0,
        retrieval_requests INTEGER NOT NULL DEFAULT 0,
        acquisition_results INTEGER NOT NULL DEFAULT 0,
        acquisition_bytes INTEGER NOT NULL DEFAULT 0,
        discovery_json TEXT,
        PRIMARY KEY(collection_id, round_number)
    )
    """,
)

_METRICS = {
    "request": ("acquisition_requests",),
    "search": ("acquisition_requests", "search_requests"),
    "retrieval": ("acquisition_requests", "retrieval_requests"),
    "results": ("acquisition_results",),
    "bytes": ("acquisition_bytes",),
}
_RETRIEVAL_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS collection_staged_retrievals (
        collection_id TEXT NOT NULL,
        round_number INTEGER NOT NULL,
        requested_uri TEXT NOT NULL,
        artifact_json TEXT NOT NULL,
        content BLOB NOT NULL,
        PRIMARY KEY(collection_id, round_number, requested_uri),
        FOREIGN KEY(collection_id, round_number)
            REFERENCES collection_round_acquisition(collection_id, round_number) ON DELETE CASCADE
    )
    """,
)
_COUNTERS = tuple(dict.fromkeys(name for fields in _METRICS.values() for name in fields))


class CollectionStore:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.database.migrate("collection", 1, _SCHEMA)
        self.database.migrate("collection", 2, _ATTEMPTS_SCHEMA)
        self.database.migrate("collection", 3, _RETRIEVAL_SCHEMA)

    @contextmanager
    def exclusive(self, collection_id: str) -> Generator[None]:
        """Prevent two workers from dispatching the same collection at once."""
        locks = self.database.path.parent / "collection-locks"
        locks.mkdir(exist_ok=True)
        key = hashlib.sha256(collection_id.encode("utf-8")).hexdigest()
        with (locks / f"{key}.lock").open("a+b") as handle:
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError("This collection already has an active worker.") from exc
            yield

    def create(self, run: CollectionRun) -> None:
        with self.database.transaction() as connection:
            existing = connection.execute(
                "SELECT 1 FROM collection_runs WHERE collection_id = ?",
                (run.collection_id,),
            ).fetchone()
            if existing is not None:
                raise ValueError(f"collection run already exists: {run.collection_id}")
            connection.execute(
                "INSERT INTO collection_runs VALUES (?, ?, ?, ?, ?)",
                (
                    run.collection_id,
                    run.project_id,
                    run.state.value,
                    run.model_dump_json(),
                    run.updated_at.isoformat(),
                ),
            )

    def save(self, run: CollectionRun) -> None:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE collection_runs
                SET state = ?, content_json = ?, updated_at = ?
                WHERE collection_id = ?
                """,
                (
                    run.state.value,
                    run.model_dump_json(),
                    run.updated_at.isoformat(),
                    run.collection_id,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(run.collection_id)
            if run.state in TERMINAL_COLLECTION_STATES:
                connection.execute(
                    "DELETE FROM collection_round_acquisition WHERE collection_id = ?",
                    (run.collection_id,),
                )
            else:
                connection.execute(
                    "DELETE FROM collection_round_acquisition WHERE collection_id = ? AND round_number <= ?",
                    (run.collection_id, len(run.rounds)),
                )

    def debit_acquisition(self, collection_id: str, round_number: int, metric: str, count: int) -> None:
        if count <= 0:
            raise ValueError("acquisition debits must be positive")
        columns = _METRICS[metric]
        with self.database.transaction() as connection:
            parameters = (collection_id, round_number)
            parent = connection.execute(
                "SELECT content_json FROM collection_runs WHERE collection_id = ?", (collection_id,)
            ).fetchone()
            run = CollectionRun.model_validate_json(parent["content_json"])
            if run.state in TERMINAL_COLLECTION_STATES or round_number != len(run.rounds) + 1:
                raise AcquisitionBudgetExceeded("collection round is no longer pending")
            connection.execute(
                "INSERT OR IGNORE INTO collection_round_acquisition (collection_id, round_number) VALUES (?, ?)",
                parameters,
            )
            checkpoint = connection.execute(
                "SELECT * FROM collection_round_acquisition WHERE collection_id = ? AND round_number = ?",
                parameters,
            ).fetchone()
            budget_metric = columns[0]
            if (getattr(run, budget_metric) + checkpoint[budget_metric] + count
                    > getattr(run.budget, f"max_{budget_metric}")):
                raise AcquisitionBudgetExceeded(f"collection {budget_metric.replace('_', ' ')} budget exhausted")
            updates = ", ".join(f"{name} = {name} + ?" for name in columns)
            connection.execute(
                f"UPDATE collection_round_acquisition SET {updates} WHERE collection_id = ? AND round_number = ?",
                (*([count] * len(columns)), *parameters),
            )

    def record_discovery(self, collection_id: str, round_number: int, discovery: DiscoveryResult) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                """
                UPDATE collection_round_acquisition SET discovery_json = ?
                WHERE collection_id = ? AND round_number = ?
                """,
                (discovery.model_dump_json(), collection_id, round_number),
            )

    def acquisition_checkpoint(self, collection_id: str, round_number: int) -> tuple[dict[str, int], DiscoveryResult | None]:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM collection_round_acquisition WHERE collection_id = ? AND round_number = ?",
                (collection_id, round_number),
            ).fetchone()
        if row is None:
            return dict.fromkeys(_COUNTERS, 0), None
        discovery = DiscoveryResult.model_validate_json(row["discovery_json"]) if row["discovery_json"] else None
        return {name: row[name] for name in _COUNTERS}, discovery

    def stage_retrieval(
        self, collection_id: str, round_number: int, requested_uri: str, artifact: RetrievedArtifact,
    ) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO collection_staged_retrievals VALUES (?, ?, ?, ?, ?)",
                (collection_id, round_number, requested_uri,
                 artifact.model_dump_json(exclude={"content"}), artifact.content),
            )

    def staged_retrievals(self, collection_id: str, round_number: int) -> dict[str, RetrievedArtifact]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM collection_staged_retrievals WHERE collection_id = ? AND round_number = ?",
                (collection_id, round_number),
            ).fetchall()
        artifacts = {
            row["requested_uri"]: RetrievedArtifact.model_validate(
                {**json.loads(row["artifact_json"]), "content": row["content"]}
            )
            for row in rows
        }
        if any(hashlib.sha256(item.content).hexdigest() != item.content_hash for item in artifacts.values()):
            raise ValueError("Staged scientific retrieval failed its integrity check.")
        return artifacts

    def get(self, collection_id: str) -> CollectionRun:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT content_json FROM collection_runs WHERE collection_id = ?",
                (collection_id,),
            ).fetchone()
        if row is None:
            raise KeyError(collection_id)
        return CollectionRun.model_validate_json(row["content_json"])


__all__ = ["CollectionStore"]

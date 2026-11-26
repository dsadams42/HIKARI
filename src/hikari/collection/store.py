"""SQLite persistence for multi-round collection coordination."""

from __future__ import annotations

from hikari.collection.models import CollectionRun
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


class CollectionStore:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.database.migrate("collection", 1, _SCHEMA)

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

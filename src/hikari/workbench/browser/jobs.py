"""Durable browser-job bookkeeping separate from scientific workflow state."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from hikari.core.processes import ProcessScope


JobAction = Callable[[Callable[[str], None]], dict[str, Any]]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Jobs:
    def __init__(self, root: Path) -> None:
        self.path = root / "browser-jobs.sqlite3"
        self._lifecycle = Lock()
        self._processes = ProcessScope()
        self.stopping = False
        with self._connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL,
                    state TEXT NOT NULL, stage TEXT NOT NULL, updated_at TEXT NOT NULL,
                    result TEXT, error TEXT, metadata TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_browser_job_per_project
                ON jobs(project_id) WHERE state IN ('queued', 'running');
            """)
            if "metadata" not in {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}:
                db.execute("ALTER TABLE jobs ADD COLUMN metadata TEXT")
            db.execute("""
                UPDATE jobs SET state='interrupted', stage='Interrupted',
                error='The workbench stopped before this job recorded a result.',
                updated_at=? WHERE state IN ('queued', 'running')
            """, (_now(),))
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="hikari-workbench")

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def close(self) -> None:
        self.interrupt()
        self.executor.shutdown(wait=True)

    def interrupt(self) -> int:
        with self._lifecycle:
            if self.stopping:
                return 0
            with self._connection() as db:
                interrupted = db.execute("""
                    UPDATE jobs SET state='interrupted', stage='Interrupted', updated_at=?,
                    result=NULL, error='HIKARI quit before this job finished.'
                    WHERE state IN ('queued', 'running')
                """, (_now(),)).rowcount
            self.stopping = True
            self.executor.shutdown(wait=False, cancel_futures=True)
            self._processes.stop()
        return interrupted

    def get(self, project_id: str, job_id: str) -> dict[str, Any]:
        with self._connection() as db:
            row = db.execute(
                "SELECT * FROM jobs WHERE project_id=? AND id=?", (project_id, job_id)
            ).fetchone()
        if row is None:
            raise KeyError("Job not found.")
        return self._document(row)

    def for_project(self, project_id: str) -> list[dict[str, Any]]:
        with self._connection() as db:
            rows = db.execute(
                "SELECT * FROM jobs WHERE project_id=? ORDER BY rowid DESC", (project_id,)
            ).fetchall()
        return [self._document(row) for row in rows]

    @staticmethod
    def _document(row: sqlite3.Row) -> dict[str, Any]:
        document = dict(row)
        if document["result"] is not None:
            document["result"] = json.loads(document["result"])
        if document["metadata"] is not None:
            document["metadata"] = json.loads(document["metadata"])
        return document

    def submit(
        self, project_id: str, job_id: str, kind: str, action: JobAction, *, metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lifecycle:
            if self.stopping:
                raise ValueError("HIKARI is shutting down.")
            try:
                with self._connection() as db:
                    db.execute("""
                        INSERT INTO jobs (id, project_id, kind, state, stage, updated_at, metadata)
                        VALUES (?, ?, ?, 'queued', 'Queued', ?, ?)
                    """, (job_id, project_id, kind, _now(), json.dumps(metadata) if metadata is not None else None))
            except sqlite3.IntegrityError as exc:
                try:
                    existing = self.get(project_id, job_id)
                    if existing["kind"] == kind:
                        return existing
                except KeyError:
                    pass
                raise ValueError("A job is already active for this project, or that job ID is in use.") from exc
            self.executor.submit(self._run, job_id, action)
        return self.get(project_id, job_id)

    def _run(self, job_id: str, action: JobAction) -> None:
        def progress(stage: str) -> None:
            if not self._update(job_id, "running", stage):
                raise InterruptedError("HIKARI interrupted the job.")

        try:
            progress("Starting")
            with self._processes.bind():
                result = action(progress)
        except (ValueError, RuntimeError, OSError, KeyError) as exc:
            self._update(job_id, "failed", "Needs attention", error=str(exc)[:1500])
        except Exception:
            self._update(job_id, "failed", "Needs attention", error="An unexpected workbench error occurred.")
            logging.getLogger(__name__).exception("Workbench job failed: %s", job_id)
        else:
            self._update(job_id, "finished", "Ready", result=json.dumps(result))

    def _update(
        self, job_id: str, state: str, stage: str, *, result: str | None = None, error: str | None = None,
    ) -> bool:
        with self._connection() as db:
            return bool(db.execute("""
                UPDATE jobs SET state=?, stage=?, updated_at=?, result=?, error=?
                WHERE id=? AND state IN ('queued', 'running')
            """, (state, stage, _now(), result, error, job_id)).rowcount)

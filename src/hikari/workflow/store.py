"""Transactional persistence for workflow definitions, state, and attempts."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from hikari.compiler.models import WorkflowDefinition
from hikari.persistence.database import Database
from hikari.workflow.models import OperationContext, OperationRecord, WorkflowRun, WorkflowState


_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS workflow_runs (
        run_id TEXT PRIMARY KEY,
        workflow_json TEXT NOT NULL,
        state TEXT NOT NULL,
        reasoning_calls INTEGER NOT NULL DEFAULT 0,
        tool_calls INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS workflow_operations (
        run_id TEXT NOT NULL,
        operation_id TEXT NOT NULL,
        state TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        output_json TEXT,
        error TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (run_id, operation_id),
        FOREIGN KEY (run_id) REFERENCES workflow_runs(run_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS workflow_attempts (
        run_id TEXT NOT NULL,
        operation_id TEXT NOT NULL,
        attempt_number INTEGER NOT NULL,
        idempotency_key TEXT NOT NULL,
        state TEXT NOT NULL,
        result_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (run_id, operation_id, attempt_number),
        FOREIGN KEY (run_id, operation_id)
            REFERENCES workflow_operations(run_id, operation_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS workflow_dispatches (
        dispatch_id INTEGER PRIMARY KEY,
        run_id TEXT NOT NULL,
        operation_id TEXT NOT NULL,
        attempt_number INTEGER NOT NULL,
        request_id TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('reasoning', 'tool')),
        usage_json TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY (run_id, operation_id)
            REFERENCES workflow_operations (run_id, operation_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS workflow_dispatch_attempt_idx
    ON workflow_dispatches (run_id, operation_id, attempt_number)
    """,
)


class WorkflowStore:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.database.initialize(_SCHEMA)

    def create_run(self, run_id: str, workflow: WorkflowDefinition) -> WorkflowRun:
        now = _now()
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO workflow_runs
                    (run_id, workflow_json, state, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    _json(workflow.model_dump(mode="json")),
                    WorkflowState.PENDING.value,
                    now,
                    now,
                ),
            )
            for operation in workflow.operations:
                connection.execute(
                    """
                    INSERT INTO workflow_operations
                        (run_id, operation_id, state, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (run_id, operation.operation_id, WorkflowState.PENDING.value, now),
                )
        return self.get_run(run_id)

    def get_run(self, run_id: str) -> WorkflowRun:
        with self.database.connect() as connection:
            run = connection.execute(
                "SELECT * FROM workflow_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if run is None:
                raise KeyError(f"unknown workflow run: {run_id}")
            rows = connection.execute(
                """
                SELECT * FROM workflow_operations
                WHERE run_id = ? ORDER BY rowid
                """,
                (run_id,),
            ).fetchall()
        operations = {
            row["operation_id"]: OperationRecord(
                operation_id=row["operation_id"],
                state=WorkflowState(row["state"]),
                attempts=row["attempts"],
                output=json.loads(row["output_json"]) if row["output_json"] else None,
                error=row["error"],
                updated_at=datetime.fromisoformat(row["updated_at"]),
            )
            for row in rows
        }
        return WorkflowRun(
            run_id=run["run_id"],
            workflow=WorkflowDefinition.model_validate(json.loads(run["workflow_json"])),
            state=WorkflowState(run["state"]),
            operations=operations,
            reasoning_calls=run["reasoning_calls"],
            tool_calls=run["tool_calls"],
            error=run["error"],
            created_at=datetime.fromisoformat(run["created_at"]),
            updated_at=datetime.fromisoformat(run["updated_at"]),
        )

    def record_attempt(
        self,
        run_id: str,
        operation_id: str,
        *,
        attempt_number: int,
        idempotency_key: str,
        state: WorkflowState,
        result: dict[str, Any],
        output: dict[str, Any] | None,
        error: str | None,
        reasoning_calls: int,
        tool_calls: int,
    ) -> None:
        now = _now()
        with self.database.transaction() as connection:
            reasoning_calls, tool_calls = _unreserved_counts(
                connection, run_id, operation_id, attempt_number, reasoning_calls, tool_calls,
            )
            connection.execute(
                """
                INSERT INTO workflow_attempts
                    (run_id, operation_id, attempt_number, idempotency_key,
                     state, result_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    operation_id,
                    attempt_number,
                    idempotency_key,
                    state.value,
                    _json(result),
                    now,
                ),
            )
            connection.execute(
                """
                UPDATE workflow_operations
                SET state = ?, attempts = ?, output_json = ?, error = ?, updated_at = ?
                WHERE run_id = ? AND operation_id = ?
                """,
                (
                    state.value,
                    attempt_number,
                    _json(output) if output is not None else None,
                    error,
                    now,
                    run_id,
                    operation_id,
                ),
            )
            connection.execute(
                """
                UPDATE workflow_runs
                SET reasoning_calls = reasoning_calls + ?,
                    tool_calls = tool_calls + ?, updated_at = ?
                WHERE run_id = ?
                """,
                (reasoning_calls, tool_calls, now, run_id),
            )

    def reserve_dispatch(self, context: OperationContext, *, kind: str, request_id: str) -> int | None:
        """Debit an external call before dispatch, including when the process is interrupted."""
        column, limit = {
            "reasoning": ("reasoning_calls", context.workflow.budget.max_reasoning_calls),
            "tool": ("tool_calls", context.workflow.budget.max_tool_calls),
        }[kind]
        with self.database.transaction() as connection:
            changed = connection.execute(
                f"UPDATE workflow_runs SET {column} = {column} + 1 WHERE run_id = ? AND {column} < ?",
                (context.run_id, limit),
            )
            if changed.rowcount != 1:
                return None
            row = connection.execute(
                """
                INSERT INTO workflow_dispatches
                    (run_id, operation_id, attempt_number, request_id, kind, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (context.run_id, context.operation.operation_id, context.attempt_number, request_id, kind, _now()),
            )
            return row.lastrowid

    def record_dispatch_usage(self, dispatch_id: int, usage: dict[str, Any]) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                "UPDATE workflow_dispatches SET usage_json = ? WHERE dispatch_id = ?",
                (_json(usage), dispatch_id),
            )

    def dispatch_adjusted_calls(self, context: OperationContext, *, reasoning: int, tool: int) -> tuple[int, int]:
        with self.database.connect() as connection:
            return _unreserved_counts(
                connection, context.run_id, context.operation.operation_id, context.attempt_number, reasoning, tool,
            )

    def set_operation_state(
        self,
        run_id: str,
        operation_id: str,
        state: WorkflowState,
        *,
        output: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                """
                UPDATE workflow_operations
                SET state = ?, output_json = ?, error = ?, updated_at = ?
                WHERE run_id = ? AND operation_id = ?
                """,
                (
                    state.value,
                    _json(output) if output is not None else None,
                    error,
                    _now(),
                    run_id,
                    operation_id,
                ),
            )

    def set_run_state(
        self, run_id: str, state: WorkflowState, *, error: str | None = None
    ) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                """
                UPDATE workflow_runs
                SET state = ?, error = ?, updated_at = ? WHERE run_id = ?
                """,
                (state.value, error, _now(), run_id),
            )

    def record_waiting_review(self, run_id: str, operation_id: str, decision: dict[str, Any]) -> bool:
        """Persist one decision against an awaiting review operation."""
        with self.database.transaction() as connection:
            updated = connection.execute(
                """UPDATE workflow_operations SET state = ?, output_json = ?, error = NULL, updated_at = ?
                   WHERE run_id = ? AND operation_id = ? AND state = ?""",
                (WorkflowState.COMPLETED.value, _json(decision), _now(), run_id, operation_id,
                 WorkflowState.REQUIRES_HUMAN_INPUT.value),
            )
            return updated.rowcount == 1

    def attempt_count(self, run_id: str, operation_id: str) -> int:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS count FROM workflow_attempts
                WHERE run_id = ? AND operation_id = ?
                """,
                (run_id, operation_id),
            ).fetchone()
        return int(row["count"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _unreserved_counts(
    connection: sqlite3.Connection, run_id: str, operation_id: str, attempt: int,
    reasoning: int, tool: int,
) -> tuple[int, int]:
    if not reasoning and not tool:
        return 0, 0
    rows = connection.execute(
        """
        SELECT kind, COUNT(*) AS count FROM workflow_dispatches
        WHERE run_id = ? AND operation_id = ? AND attempt_number = ? GROUP BY kind
        """,
        (run_id, operation_id, attempt),
    ).fetchall()
    reserved = {row["kind"]: row["count"] for row in rows}
    return max(0, reasoning - reserved.get("reasoning", 0)), max(0, tool - reserved.get("tool", 0))


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


__all__ = ["WorkflowStore"]

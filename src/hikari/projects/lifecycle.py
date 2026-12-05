"""Immutable, research-oriented project-package lifecycle registry."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from hikari.persistence.database import Database
from hikari.projects.loader import (
    PackageComparison,
    compare_packages,
    package_content_digest,
    package_digest,
    package_document,
)
from hikari.projects.models import KnowledgeStatus, ProjectPackage


class LifecycleModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PackageState(str, Enum):
    CANDIDATE = "candidate"
    VALIDATED = "validated"
    EXECUTABLE = "executable"
    APPROVED_PILOT = "approved_for_bounded_pilot"
    APPROVED_SUPERVISED = "approved_for_supervised_experimentation"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"
    FROZEN_EVALUATION = "frozen_for_independent_evaluation"


class SelectionAction(str, Enum):
    SELECT = "select"
    ROLLBACK = "rollback"


class PackageDescriptor(LifecycleModel):
    package_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    project_id: str = Field(min_length=1)
    package_version: str = Field(min_length=1)
    contract_version: str = Field(min_length=1)
    parent_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    state: PackageState
    tentative_assertion_ids: tuple[str, ...] = ()
    created_at: datetime


class PackageStateEvent(LifecycleModel):
    event_id: str = Field(min_length=1)
    package_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    from_state: PackageState | None
    to_state: PackageState
    actor: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PackageSelectionEvent(LifecycleModel):
    event_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    package_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    action: SelectionAction
    actor: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class InvalidPackageTransition(RuntimeError):
    pass


_SCHEMA = (
    """CREATE TABLE package_lifecycle_versions (
        package_digest TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        package_version TEXT NOT NULL,
        contract_version TEXT NOT NULL,
        parent_digest TEXT,
        state TEXT NOT NULL,
        content_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(project_id, package_version),
        FOREIGN KEY(parent_digest) REFERENCES package_lifecycle_versions(package_digest)
    )""",
    """CREATE TABLE package_lifecycle_events (
        event_id TEXT PRIMARY KEY,
        package_digest TEXT NOT NULL,
        from_state TEXT,
        to_state TEXT NOT NULL,
        actor TEXT NOT NULL,
        rationale TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        FOREIGN KEY(package_digest) REFERENCES package_lifecycle_versions(package_digest)
    )""",
    """CREATE TABLE active_project_packages (
        project_id TEXT PRIMARY KEY,
        package_digest TEXT NOT NULL,
        selected_by TEXT NOT NULL,
        selected_at TEXT NOT NULL,
        FOREIGN KEY(package_digest) REFERENCES package_lifecycle_versions(package_digest)
    )""",
    """CREATE TABLE package_run_associations (
        run_id TEXT NOT NULL,
        run_kind TEXT NOT NULL,
        package_digest TEXT NOT NULL,
        associated_at TEXT NOT NULL,
        PRIMARY KEY(run_id, run_kind),
        FOREIGN KEY(package_digest) REFERENCES package_lifecycle_versions(package_digest)
    )""",
)

_SELECTION_EVENT_SCHEMA = (
    """CREATE TABLE package_selection_events (
        event_id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        package_digest TEXT NOT NULL,
        action TEXT NOT NULL,
        actor TEXT NOT NULL,
        rationale TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        FOREIGN KEY(package_digest) REFERENCES package_lifecycle_versions(package_digest)
    )""",
)

_COLLECTION_REVIEW_SCHEMA = (
    """CREATE TABLE package_collection_graph_reviews (
        package_digest TEXT NOT NULL REFERENCES package_lifecycle_versions(package_digest),
        graph_digest TEXT NOT NULL,
        actor TEXT NOT NULL,
        rationale TEXT NOT NULL,
        reviewed_at TEXT NOT NULL,
        PRIMARY KEY(package_digest, graph_digest)
    )""",
)


_TRANSITIONS = {
    PackageState.CANDIDATE: {PackageState.VALIDATED, PackageState.REJECTED},
    PackageState.VALIDATED: {PackageState.EXECUTABLE, PackageState.REJECTED},
    PackageState.EXECUTABLE: {
        PackageState.APPROVED_PILOT,
        PackageState.APPROVED_SUPERVISED,
        PackageState.REJECTED,
    },
    PackageState.APPROVED_PILOT: {PackageState.APPROVED_SUPERVISED, PackageState.SUPERSEDED},
    PackageState.APPROVED_SUPERVISED: {
        PackageState.FROZEN_EVALUATION,
        PackageState.SUPERSEDED,
    },
    PackageState.FROZEN_EVALUATION: {PackageState.SUPERSEDED},
    PackageState.SUPERSEDED: set(),
    PackageState.REJECTED: set(),
}


class PackageLifecycleRegistry:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.database.migrate("package_lifecycle", 1, _SCHEMA)
        self.database.migrate("package_lifecycle", 2, _SELECTION_EVENT_SCHEMA)
        self.database.migrate("package_lifecycle", 3, _COLLECTION_REVIEW_SCHEMA)

    def register(
        self, package: ProjectPackage, *, parent_digest: str | None = None
    ) -> PackageDescriptor:
        digest = package_digest(package)
        now = datetime.now(timezone.utc)
        with self.database.transaction() as connection:
            existing_version = connection.execute(
                """SELECT package_digest FROM package_lifecycle_versions
                   WHERE project_id = ? AND package_version = ?""",
                (package.project_id, package.package_version),
            ).fetchone()
            if existing_version is not None:
                if existing_version["package_digest"] == digest:
                    return self.describe(digest)
                raise ValueError(
                    "package versions are immutable; create a new package_version"
                )
            if parent_digest is not None:
                parent_row = connection.execute(
                    "SELECT * FROM package_lifecycle_versions WHERE package_digest = ?",
                    (parent_digest,),
                ).fetchone()
                if parent_row is None:
                    raise ValueError("parent package does not exist")
                if parent_row["project_id"] != package.project_id:
                    raise ValueError("parent and child must belong to the same project")
                if _version_key(package.package_version) <= _version_key(
                    parent_row["package_version"]
                ):
                    raise ValueError("child version must be greater than parent version")
                if (
                    parent_row["contract_version"].split(".")[0]
                    != package.contract_version.split(".")[0]
                ):
                    raise ValueError("parent and child contract major versions are incompatible")
            connection.execute(
                """INSERT INTO package_lifecycle_versions
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    digest,
                    package.project_id,
                    package.package_version,
                    package.contract_version,
                    parent_digest,
                    PackageState.CANDIDATE.value,
                    json.dumps(package_document(package)),
                    now.isoformat(),
                ),
            )
            event = PackageStateEvent(
                event_id=f"package-event-{uuid4().hex}",
                package_digest=digest,
                from_state=None,
                to_state=PackageState.CANDIDATE,
                actor="hikari",
                rationale="Registered immutable candidate package.",
                occurred_at=now,
            )
            self._insert_event(connection, event)
        return self.describe(digest)

    def validate(self, digest: str, *, actor: str, rationale: str) -> PackageDescriptor:
        self.load(digest)
        return self._transition(
            digest, PackageState.VALIDATED, actor=actor, rationale=rationale
        )

    def mark_executable(
        self,
        digest: str,
        *,
        available_capabilities: set[str],
        actor: str,
        rationale: str,
    ) -> PackageDescriptor:
        package = self.load(digest)
        missing = set(package.required_capabilities) - available_capabilities
        if missing:
            raise ValueError(f"missing capabilities: {sorted(missing)}")
        return self._transition(
            digest, PackageState.EXECUTABLE, actor=actor, rationale=rationale
        )

    def approve(
        self, digest: str, *, actor: str, rationale: str, workflow_review_digest: str | None = None,
    ) -> PackageDescriptor:
        package = self.load(digest)
        if package.has_provisional_induced_rules:
            raise InvalidPackageTransition("Confirm induced scientific rules before approving recurring runs.")
        return self._transition(
            digest,
            PackageState.APPROVED_SUPERVISED,
            actor=actor,
            rationale=self._approval_rationale(package, rationale, workflow_review_digest),
        )

    def approve_pilot(
        self, digest: str, *, actor: str, rationale: str, workflow_review_digest: str | None = None,
    ) -> PackageDescriptor:
        return self._transition(
            digest, PackageState.APPROVED_PILOT, actor=actor,
            rationale=self._approval_rationale(self.load(digest), rationale, workflow_review_digest),
        )

    @staticmethod
    def _approval_rationale(package: ProjectPackage, rationale: str, workflow_review_digest: str | None) -> str:
        if not rationale.strip():
            raise ValueError("package state changes require a rationale")
        if package.extensions.get("scientific_intent", {}).get("pre_induction_proposal") is not None:
            from hikari.initialization.workflow_feasibility import require_candidate_workflow_review

            if require_candidate_workflow_review(package, workflow_review_digest):
                return f"{rationale.strip()} (Compiled workflow review {workflow_review_digest})"
        return rationale

    def reject(self, digest: str, *, actor: str, rationale: str) -> PackageDescriptor:
        return self._transition(
            digest, PackageState.REJECTED, actor=actor, rationale=rationale
        )

    def freeze_for_evaluation(
        self, digest: str, *, actor: str, rationale: str
    ) -> PackageDescriptor:
        if self.load(digest).has_provisional_induced_rules:
            raise InvalidPackageTransition("Confirm induced scientific rules before freezing a package.")
        return self._transition(
            digest,
            PackageState.FROZEN_EVALUATION,
            actor=actor,
            rationale=rationale,
        )

    def supersede(
        self, digest: str, *, actor: str, rationale: str
    ) -> PackageDescriptor:
        return self._transition(
            digest, PackageState.SUPERSEDED, actor=actor, rationale=rationale
        )

    def select_for_execution(
        self,
        digest: str,
        *,
        actor: str,
        rationale: str = "Selected package for supervised execution.",
        action: SelectionAction = SelectionAction.SELECT,
    ) -> PackageDescriptor:
        descriptor = self.describe(digest)
        selectable = {
            PackageState.APPROVED_PILOT,
            PackageState.APPROVED_SUPERVISED,
            PackageState.FROZEN_EVALUATION,
            PackageState.SUPERSEDED,
        }
        if descriptor.state not in selectable:
            raise InvalidPackageTransition(
                f"cannot select a {descriptor.state.value} package for execution"
            )
        _require_bound_capabilities(self.load(digest))
        if not rationale.strip():
            raise ValueError("package selection requires a rationale")
        now = datetime.now(timezone.utc)
        with self.database.transaction() as connection:
            connection.execute(
                """INSERT INTO active_project_packages VALUES (?, ?, ?, ?)
                   ON CONFLICT(project_id) DO UPDATE SET
                   package_digest=excluded.package_digest,
                   selected_by=excluded.selected_by,
                   selected_at=excluded.selected_at""",
                (
                    descriptor.project_id,
                    digest,
                    actor,
                    now.isoformat(),
                ),
            )
            connection.execute(
                "INSERT INTO package_selection_events VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    f"selection-event-{uuid4().hex}",
                    descriptor.project_id,
                    digest,
                    action.value,
                    actor,
                    rationale,
                    now.isoformat(),
                ),
            )
        return descriptor

    def rollback(
        self,
        *,
        project_id: str,
        target_digest: str,
        actor: str,
        rationale: str,
    ) -> PackageDescriptor:
        descriptor = self.describe(target_digest)
        if descriptor.project_id != project_id:
            raise ValueError("rollback target belongs to another project")
        if not rationale.strip():
            raise ValueError("rollback requires a rationale")
        return self.select_for_execution(
            target_digest,
            actor=actor,
            rationale=rationale,
            action=SelectionAction.ROLLBACK,
        )

    def active(self, project_id: str) -> PackageDescriptor:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT package_digest FROM active_project_packages WHERE project_id = ?",
                (project_id,),
            ).fetchone()
        if row is None:
            raise KeyError(project_id)
        return self.describe(row["package_digest"])

    def record_collection_graph_review(self, digest: str, graph_digest: str, *, actor: str, rationale: str) -> None:
        if re.fullmatch(r"[a-f0-9]{64}", graph_digest) is None or not actor.strip() or not rationale.strip():
            raise ValueError("A collection graph review requires its digest, reviewer and rationale.")
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT state FROM package_lifecycle_versions WHERE package_digest = ?", (digest,),
            ).fetchone()
            if row is None or row["state"] not in {
                PackageState.APPROVED_PILOT.value, PackageState.APPROVED_SUPERVISED.value,
                PackageState.FROZEN_EVALUATION.value,
            }:
                raise ValueError("Collection graph review requires an approved package version.")
            connection.execute(
                "INSERT OR IGNORE INTO package_collection_graph_reviews VALUES (?, ?, ?, ?, ?)",
                (digest, graph_digest, actor, rationale, datetime.now(timezone.utc).isoformat()),
            )

    def has_collection_graph_review(self, digest: str, graph_digest: str) -> bool:
        with self.database.connect() as connection:
            return connection.execute(
                "SELECT 1 FROM package_collection_graph_reviews WHERE package_digest = ? AND graph_digest = ?",
                (digest, graph_digest),
            ).fetchone() is not None

    def associate_run(
        self, *, run_id: str, run_kind: str, package_digest: str
    ) -> None:
        self.describe(package_digest)
        with self.database.transaction() as connection:
            existing = connection.execute(
                """SELECT package_digest FROM package_run_associations
                   WHERE run_id = ? AND run_kind = ?""",
                (run_id, run_kind),
            ).fetchone()
            if existing is not None and existing["package_digest"] != package_digest:
                raise ValueError("a run cannot be reassociated with another package")
            connection.execute(
                """INSERT OR IGNORE INTO package_run_associations
                   VALUES (?, ?, ?, ?)""",
                (
                    run_id,
                    run_kind,
                    package_digest,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    def package_for_run(self, run_id: str, run_kind: str) -> ProjectPackage:
        with self.database.connect() as connection:
            row = connection.execute(
                """SELECT package_digest FROM package_run_associations
                   WHERE run_id = ? AND run_kind = ?""",
                (run_id, run_kind),
            ).fetchone()
        if row is None:
            raise KeyError((run_id, run_kind))
        return self.load(row["package_digest"])

    def selection_history(self, project_id: str) -> tuple[PackageSelectionEvent, ...]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """SELECT * FROM package_selection_events
                   WHERE project_id = ? ORDER BY rowid""",
                (project_id,),
            ).fetchall()
        return tuple(
            PackageSelectionEvent(
                event_id=row["event_id"],
                project_id=row["project_id"],
                package_digest=row["package_digest"],
                action=SelectionAction(row["action"]),
                actor=row["actor"],
                rationale=row["rationale"],
                occurred_at=datetime.fromisoformat(row["occurred_at"]),
            )
            for row in rows
        )

    def describe(self, digest: str) -> PackageDescriptor:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM package_lifecycle_versions WHERE package_digest = ?",
                (digest,),
            ).fetchone()
        if row is None:
            raise KeyError(digest)
        package = ProjectPackage.model_validate_json(row["content_json"])
        tentative = tuple(
            rule.rule_id
            for rule in package.knowledge_rules
            if rule.status is KnowledgeStatus.TENTATIVELY_INFERRED
        )
        return PackageDescriptor(
            package_digest=digest,
            project_id=row["project_id"],
            package_version=row["package_version"],
            contract_version=row["contract_version"],
            parent_digest=row["parent_digest"],
            state=PackageState(row["state"]),
            tentative_assertion_ids=tentative,
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def load(self, digest: str) -> ProjectPackage:
        return ProjectPackage.model_validate(self.content(digest))

    def content(self, digest: str) -> dict[str, Any]:
        """Return the verified immutable document exactly as it was registered."""

        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT content_json FROM package_lifecycle_versions WHERE package_digest = ?",
                (digest,),
            ).fetchone()
        if row is None:
            raise KeyError(digest)
        raw_content = json.loads(row["content_json"])
        if not isinstance(raw_content, dict) or package_content_digest(raw_content) != digest:
            raise IOError("stored package content does not match its digest")
        return raw_content

    def history(self, digest: str) -> tuple[PackageStateEvent, ...]:
        self.describe(digest)
        with self.database.connect() as connection:
            rows = connection.execute(
                """SELECT * FROM package_lifecycle_events
                   WHERE package_digest = ? ORDER BY rowid""",
                (digest,),
            ).fetchall()
        return tuple(
            PackageStateEvent(
                event_id=row["event_id"],
                package_digest=row["package_digest"],
                from_state=PackageState(row["from_state"])
                if row["from_state"]
                else None,
                to_state=PackageState(row["to_state"]),
                actor=row["actor"],
                rationale=row["rationale"],
                occurred_at=datetime.fromisoformat(row["occurred_at"]),
            )
            for row in rows
        )

    def compare(self, left_digest: str, right_digest: str) -> PackageComparison:
        return compare_packages(self.load(left_digest), self.load(right_digest))

    def _transition(
        self,
        digest: str,
        target: PackageState,
        *,
        actor: str,
        rationale: str,
    ) -> PackageDescriptor:
        if not rationale.strip():
            raise ValueError("package state changes require a rationale")
        if target in {
            PackageState.EXECUTABLE, PackageState.APPROVED_PILOT,
            PackageState.APPROVED_SUPERVISED, PackageState.FROZEN_EVALUATION,
        }:
            _require_bound_capabilities(self.load(digest))
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT state FROM package_lifecycle_versions WHERE package_digest = ?",
                (digest,),
            ).fetchone()
            if row is None:
                raise KeyError(digest)
            current = PackageState(row["state"])
            if target not in _TRANSITIONS[current]:
                raise InvalidPackageTransition(
                    f"cannot transition {current.value} package to {target.value}"
                )
            now = datetime.now(timezone.utc)
            connection.execute(
                "UPDATE package_lifecycle_versions SET state = ? WHERE package_digest = ?",
                (target.value, digest),
            )
            self._insert_event(
                connection,
                PackageStateEvent(
                    event_id=f"package-event-{uuid4().hex}",
                    package_digest=digest,
                    from_state=current,
                    to_state=target,
                    actor=actor,
                    rationale=rationale,
                    occurred_at=now,
                ),
            )
        return self.describe(digest)

    @staticmethod
    def _insert_event(connection: Any, event: PackageStateEvent) -> None:
        connection.execute(
            "INSERT INTO package_lifecycle_events VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                event.event_id,
                event.package_digest,
                event.from_state.value if event.from_state else None,
                event.to_state.value,
                event.actor,
                event.rationale,
                event.occurred_at.isoformat(),
            ),
        )


def _require_bound_capabilities(package: ProjectPackage) -> None:
    missing = sorted({
        gap.capability_id for gap in package.capability_gaps
        if gap.capability_id not in package.required_capabilities
    })
    if missing:
        raise ValueError(f"Unresolved required capabilities: {', '.join(missing)}")


def _version_key(version: str) -> tuple[int, int, int, int, str]:
    without_build = version.split("+", 1)[0]
    main, separator, prerelease = without_build.partition("-")
    major, minor, patch = (int(part) for part in main.split("."))
    return major, minor, patch, 0 if separator else 1, prerelease


__all__ = [
    "InvalidPackageTransition",
    "PackageDescriptor",
    "PackageLifecycleRegistry",
    "PackageSelectionEvent",
    "PackageState",
    "PackageStateEvent",
    "SelectionAction",
]

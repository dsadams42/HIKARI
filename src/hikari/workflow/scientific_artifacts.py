"""Immutable, scoped references to scientific workflow artifacts."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.evidence.models import ArtifactType
from hikari.evidence.store import ArtifactStore
from hikari.persistence.database import Database


MAX_SCIENTIFIC_ARTIFACT_BYTES = 8 * 1024 * 1024
_ARTIFACT_ID_PATTERN = r"^scientific-artifact-[0-9a-f]{64}$"
_HASH_PATTERN = r"^[0-9a-f]{64}$"
_Identifier = Annotated[str, Field(pattern=IDENTIFIER_PATTERN)]
_ArtifactIdentifier = Annotated[str, Field(pattern=_ARTIFACT_ID_PATTERN)]

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS workflow_scientific_artifacts (
        artifact_id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        package_digest TEXT NOT NULL,
        task_id TEXT NOT NULL,
        run_id TEXT NOT NULL,
        access TEXT NOT NULL,
        object_id TEXT NOT NULL,
        artifact_json TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS workflow_scientific_artifact_scope_idx
    ON workflow_scientific_artifacts(project_id, package_digest, task_id, run_id, access, artifact_id)
    """,
)
_SCOPED_SELECTION = """
    SELECT artifact_id, object_id, artifact_json FROM workflow_scientific_artifacts
    WHERE project_id = ? AND package_digest = ? AND task_id = ? AND run_id = ? AND access = ?
"""


class ArtifactAccess(StrEnum):
    RUNTIME = "runtime"
    EVALUATION_ONLY = "evaluation_only"
    OPERATOR_ONLY = "operator_only"


class ArtifactScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_id: _Identifier
    package_digest: str = Field(pattern=_HASH_PATTERN)
    task_id: _Identifier
    run_id: _Identifier

    def _query_parameters(self) -> tuple[str, ...]:
        return self.project_id, self.package_digest, self.task_id, self.run_id


class ArtifactRef(ArtifactScope):
    artifact_id: _ArtifactIdentifier
    artifact_type: _Identifier
    content_hash: str = Field(pattern=_HASH_PATTERN)
    media_type: str = Field(min_length=3, max_length=200, pattern=r"^[!-~]+/[!-~]+(?:[ -~]*)$")
    producing_operation: _Identifier | None = None
    capability_id: _Identifier | None = None
    capability_version: str | None = Field(default=None, min_length=1, max_length=100)
    input_ids: tuple[_ArtifactIdentifier, ...] = ()
    configuration: dict[str, JsonValue] = Field(default_factory=dict)
    access: ArtifactAccess = ArtifactAccess.RUNTIME
    review_status: Literal["draft"] = "draft"


def _canonical(payload: dict[str, JsonValue]) -> str:
    return json.dumps(payload, allow_nan=False, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _identifier(payload: dict[str, JsonValue]) -> str:
    return "scientific-artifact-" + hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


class ScientificArtifactStore:
    """Persist trusted artifact declarations alongside opaque, content-addressed bytes."""

    def __init__(self, database: Database, objects: ArtifactStore) -> None:
        if database.path.resolve() == objects.database.resolve():
            raise ValueError("scientific artifact metadata and the object store need separate SQLite databases")
        self.database = database
        self.objects = objects
        self.database.migrate("scientific_artifacts", 1, _SCHEMA)

    def put(
        self,
        content: bytes,
        *,
        artifact_type: str,
        media_type: str,
        project_id: str,
        package_digest: str,
        task_id: str,
        run_id: str,
        producing_operation: str | None = None,
        capability_id: str | None = None,
        capability_version: str | None = None,
        input_ids: tuple[str, ...] = (),
        configuration: dict[str, JsonValue] | None = None,
        access: ArtifactAccess | str = ArtifactAccess.RUNTIME,
        review_status: Literal["draft"] = "draft",
    ) -> ArtifactRef:
        if not isinstance(content, bytes):
            raise TypeError("scientific artifact content must be bytes")
        if len(content) > MAX_SCIENTIFIC_ARTIFACT_BYTES:
            raise ValueError("scientific artifact exceeds 8 MiB")
        ref = ArtifactRef(
            artifact_id="scientific-artifact-" + "0" * 64,
            artifact_type=artifact_type, media_type=media_type,
            content_hash=hashlib.sha256(content).hexdigest(),
            project_id=project_id, package_digest=package_digest, task_id=task_id, run_id=run_id,
            producing_operation=producing_operation, capability_id=capability_id,
            capability_version=capability_version, input_ids=input_ids,
            configuration=configuration if configuration is not None else {}, access=access, review_status=review_status,
        )
        ref = ref.model_copy(update={"artifact_id": _identifier(ref.model_dump(mode="json", exclude={"artifact_id"}))})
        with self.database.transaction() as connection:
            for input_id in ref.input_ids:
                self._scoped_ref(connection, input_id, ref)
            existing = connection.execute(
                "SELECT artifact_id, object_id, artifact_json FROM workflow_scientific_artifacts WHERE artifact_id = ?",
                (ref.artifact_id,),
            ).fetchone()
            if existing is not None:
                self._read_content(self._decode(existing), existing["object_id"])
                return ref
            stored = self.objects.put_bytes(
                content, source_uri=f"hikari:{ref.artifact_id}", artifact_type=ArtifactType.OTHER,
                media_type=ref.media_type,
            )
            self._read_content(ref, stored.artifact_id)
            connection.execute(
                "INSERT INTO workflow_scientific_artifacts VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ref.artifact_id, *ref._query_parameters(), ref.access, stored.artifact_id, ref.model_dump_json()),
            )
        return ref

    def resolve(self, artifact_id: str, *, scope: ArtifactScope) -> ArtifactRef:
        with closing(self.database.connect()) as connection:
            ref, _ = self._scoped_ref(connection, artifact_id, scope)
        return ref

    def read(self, artifact_id: str, *, scope: ArtifactScope) -> bytes:
        with closing(self.database.connect()) as connection:
            ref, object_id = self._scoped_ref(connection, artifact_id, scope)
        return self._read_content(ref, object_id)

    def list_run(self, scope: ArtifactScope) -> tuple[ArtifactRef, ...]:
        with closing(self.database.connect()) as connection:
            rows = connection.execute(
                _SCOPED_SELECTION + " ORDER BY artifact_id", (*scope._query_parameters(), ArtifactAccess.RUNTIME),
            ).fetchall()
        refs = (self._decode(row) for row in rows)
        return tuple(ref for ref in refs if _runtime_visible(ref, scope))

    def _scoped_ref(
        self, connection: sqlite3.Connection, artifact_id: str, scope: ArtifactScope,
    ) -> tuple[ArtifactRef, str]:
        if re.fullmatch(_ARTIFACT_ID_PATTERN, artifact_id) is None:
            raise KeyError(artifact_id)
        row = connection.execute(
            _SCOPED_SELECTION + " AND artifact_id = ?", (*scope._query_parameters(), ArtifactAccess.RUNTIME, artifact_id),
        ).fetchone()
        if row is None:
            raise KeyError(artifact_id)
        ref = self._decode(row)
        if not _runtime_visible(ref, scope):
            raise KeyError(artifact_id)
        return ref, row["object_id"]

    @staticmethod
    def _decode(row: sqlite3.Row) -> ArtifactRef:
        ref = ArtifactRef.model_validate_json(row["artifact_json"])
        expected = _identifier(ref.model_dump(mode="json", exclude={"artifact_id"}))
        if row["artifact_id"] != ref.artifact_id or ref.artifact_id != expected:
            raise IOError(f"artifact metadata hash mismatch for {row['artifact_id']}")
        return ref

    def _read_content(self, ref: ArtifactRef, object_id: str) -> bytes:
        stored = self.objects.get(object_id)
        digest = ref.content_hash
        path = self.objects.objects.resolve() / digest[:2] / f"{digest}.bin"
        configured = (self.objects.root / stored.local_path).resolve()
        if (stored.content_hash != digest or stored.source_uri != f"hikari:{ref.artifact_id}"
                or configured != path or path.resolve() != path):
            raise IOError(f"artifact object reference mismatch for {ref.artifact_id}")
        with path.open("rb") as handle:
            content = handle.read(MAX_SCIENTIFIC_ARTIFACT_BYTES + 1)
        if len(content) > MAX_SCIENTIFIC_ARTIFACT_BYTES:
            raise IOError(f"artifact {ref.artifact_id} exceeds 8 MiB")
        if hashlib.sha256(content).hexdigest() != digest:
            raise IOError(f"artifact content hash mismatch for {ref.artifact_id}")
        return content


def _runtime_visible(ref: ArtifactRef, scope: ArtifactScope) -> bool:
    return ref.access is ArtifactAccess.RUNTIME and ref._query_parameters() == scope._query_parameters()


__all__ = ["ArtifactAccess", "ArtifactRef", "ArtifactScope", "MAX_SCIENTIFIC_ARTIFACT_BYTES", "ScientificArtifactStore"]

"""Local content-addressed artifact storage with lightweight SQLite metadata."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from hikari.evidence.models import ArtifactType, SourceArtifact


class ArtifactStore:
    """Persists immutable source bytes and reconstructable acquisition metadata."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.objects = root / "objects"
        self.database = root / "evidence.sqlite3"
        self.objects.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS artifacts (
                        artifact_id TEXT PRIMARY KEY,
                        source_uri TEXT NOT NULL,
                        retrieved_at TEXT NOT NULL,
                        artifact_type TEXT NOT NULL,
                        content_hash TEXT NOT NULL,
                        media_type TEXT,
                        local_path TEXT NOT NULL,
                        publisher TEXT,
                        language TEXT,
                        metadata_json TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS document_processing (
                        processing_id TEXT PRIMARY KEY,
                        original_artifact_id TEXT NOT NULL,
                        derived_artifact_id TEXT NOT NULL,
                        content_json TEXT NOT NULL,
                        FOREIGN KEY(original_artifact_id) REFERENCES artifacts(artifact_id),
                        FOREIGN KEY(derived_artifact_id) REFERENCES artifacts(artifact_id)
                    )
                    """
                )

    def _object_path(self, digest: str) -> Path:
        return self.objects / digest[:2] / f"{digest}.bin"

    def put_bytes(
        self,
        content: bytes,
        *,
        source_uri: str,
        artifact_type: ArtifactType,
        media_type: str | None = None,
        publisher: str | None = None,
        language: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> SourceArtifact:
        digest = hashlib.sha256(content).hexdigest()
        artifact_id = f"artifact-{uuid.uuid4()}"

        object_path = self._object_path(digest)
        object_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = object_path.with_suffix(".tmp")
        if not object_path.exists():
            temporary.write_bytes(content)
            os.replace(temporary, object_path)
        retrieved_at = datetime.now(timezone.utc)
        relative_path = object_path.relative_to(self.root).as_posix()
        artifact = SourceArtifact(
            artifact_id=artifact_id,
            source_uri=source_uri,
            retrieved_at=retrieved_at,
            artifact_type=artifact_type,
            content_hash=digest,
            media_type=media_type,
            local_path=relative_path,
            publisher=publisher,
            language=language,
            metadata=metadata or {},
        )
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO artifacts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        artifact.artifact_id,
                        artifact.source_uri,
                        artifact.retrieved_at.isoformat(),
                        artifact.artifact_type.value,
                        artifact.content_hash,
                        artifact.media_type,
                        artifact.local_path,
                        artifact.publisher,
                        artifact.language,
                        json.dumps(artifact.metadata, sort_keys=True),
                    ),
                )
        return artifact

    def get(self, artifact_id: str) -> SourceArtifact:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM artifacts WHERE artifact_id = ?", (artifact_id,)
            ).fetchone()
        if row is None:
            raise KeyError(artifact_id)
        return SourceArtifact(
            artifact_id=row["artifact_id"],
            source_uri=row["source_uri"],
            retrieved_at=row["retrieved_at"],
            artifact_type=row["artifact_type"],
            content_hash=row["content_hash"],
            media_type=row["media_type"],
            local_path=row["local_path"],
            publisher=row["publisher"],
            language=row["language"],
            metadata=json.loads(row["metadata_json"]),
        )

    def read_bytes(self, artifact_id: str) -> bytes:
        artifact = self.get(artifact_id)
        content = (self.root / artifact.local_path).read_bytes()
        actual = hashlib.sha256(content).hexdigest()
        if actual != artifact.content_hash:
            raise IOError(
                f"artifact content hash mismatch for {artifact_id}: "
                f"expected {artifact.content_hash}, found {actual}"
            )
        return content

    def record_document_processing(self, record: Any) -> str:
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    "INSERT INTO document_processing VALUES (?, ?, ?, ?)",
                    (
                        record.processing_id,
                        record.original_artifact_id,
                        record.derived_artifact_id,
                        record.model_dump_json(),
                    ),
                )
        return str(record.processing_id)

    def get_document_processing(self, processing_id: str) -> Any:
        from hikari.ocr.models import DocumentProcessingRecord

        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT content_json FROM document_processing WHERE processing_id = ?",
                (processing_id,),
            ).fetchone()
        if row is None:
            raise KeyError(processing_id)
        return DocumentProcessingRecord.model_validate_json(row["content_json"])

"""Transactional repository for scientific evidence, history, and lineage."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from datetime import datetime
from typing import Any

from hikari.evidence.models import (
    Claim,
    Derivation,
    Entity,
    EvidenceFragment,
    Observation,
    ReviewDecision,
    SourceArtifact,
)
from hikari.multilingual.models import (
    LanguageIdentification,
    TranslationInterpretation,
    TranslationRecord,
)
from hikari.persistence.database import Database
from hikari.persistence.lineage import PersistedLineage, reconstruct_lineage
from hikari.persistence.models import (
    AdaptationRunRecord,
    CorrectionRecord,
    EvaluationRunRecord,
    PackageRecord,
    ResolutionRecord,
    ScientificRecordContext,
    ScientificTaskRecord,
    ValidationRecord,
)


class IdempotencyConflictError(RuntimeError):
    pass


_SCHEMA = (
    """CREATE TABLE project_packages (
        package_digest TEXT PRIMARY KEY, project_id TEXT NOT NULL,
        package_version TEXT NOT NULL, content_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(project_id, package_version)
    )""",
    """CREATE TABLE scientific_tasks (
        task_id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
        package_digest TEXT NOT NULL, configuration_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(package_digest) REFERENCES project_packages(package_digest)
    )""",
    """CREATE TABLE source_artifacts (
        artifact_id TEXT PRIMARY KEY, content_json TEXT NOT NULL,
        content_hash TEXT NOT NULL, source_uri TEXT NOT NULL
    )""",
    """CREATE TABLE evidence_fragments (
        fragment_id TEXT PRIMARY KEY, artifact_id TEXT NOT NULL,
        content_json TEXT NOT NULL,
        FOREIGN KEY(artifact_id) REFERENCES source_artifacts(artifact_id)
    )""",
    """CREATE TABLE entities (
        entity_id TEXT PRIMARY KEY, content_json TEXT NOT NULL
    )""",
    """CREATE TABLE claims (
        claim_id TEXT PRIMARY KEY, entity_id TEXT NOT NULL,
        content_json TEXT NOT NULL, context_json TEXT NOT NULL,
        package_digest TEXT NOT NULL, workflow_run_id TEXT NOT NULL,
        FOREIGN KEY(entity_id) REFERENCES entities(entity_id),
        FOREIGN KEY(package_digest) REFERENCES project_packages(package_digest)
    )""",
    """CREATE TABLE claim_fragments (
        claim_id TEXT NOT NULL, fragment_id TEXT NOT NULL,
        PRIMARY KEY(claim_id, fragment_id),
        FOREIGN KEY(claim_id) REFERENCES claims(claim_id),
        FOREIGN KEY(fragment_id) REFERENCES evidence_fragments(fragment_id)
    )""",
    """CREATE TABLE scientific_observations (
        observation_id TEXT PRIMARY KEY, entity_id TEXT NOT NULL,
        content_json TEXT NOT NULL, context_json TEXT NOT NULL,
        task_id TEXT NOT NULL, package_digest TEXT NOT NULL,
        workflow_run_id TEXT NOT NULL, operation_id TEXT NOT NULL,
        origin TEXT NOT NULL, scientific_rule_id TEXT,
        idempotency_key TEXT NOT NULL UNIQUE,
        FOREIGN KEY(entity_id) REFERENCES entities(entity_id),
        FOREIGN KEY(task_id) REFERENCES scientific_tasks(task_id),
        FOREIGN KEY(package_digest) REFERENCES project_packages(package_digest)
    )""",
    """CREATE TABLE observation_fragments (
        observation_id TEXT NOT NULL, fragment_id TEXT NOT NULL,
        PRIMARY KEY(observation_id, fragment_id),
        FOREIGN KEY(observation_id) REFERENCES scientific_observations(observation_id),
        FOREIGN KEY(fragment_id) REFERENCES evidence_fragments(fragment_id)
    )""",
    """CREATE TABLE derivations (
        derivation_id TEXT PRIMARY KEY, output_observation_id TEXT NOT NULL UNIQUE,
        content_json TEXT NOT NULL, context_json TEXT NOT NULL,
        rule_id TEXT NOT NULL, package_digest TEXT NOT NULL,
        workflow_run_id TEXT NOT NULL,
        FOREIGN KEY(output_observation_id) REFERENCES scientific_observations(observation_id),
        FOREIGN KEY(package_digest) REFERENCES project_packages(package_digest)
    )""",
    """CREATE TABLE derivation_inputs (
        derivation_id TEXT NOT NULL, input_observation_id TEXT NOT NULL,
        PRIMARY KEY(derivation_id, input_observation_id),
        FOREIGN KEY(derivation_id) REFERENCES derivations(derivation_id),
        FOREIGN KEY(input_observation_id) REFERENCES scientific_observations(observation_id)
    )""",
    """CREATE TABLE derivation_fragments (
        derivation_id TEXT NOT NULL, fragment_id TEXT NOT NULL,
        PRIMARY KEY(derivation_id, fragment_id),
        FOREIGN KEY(derivation_id) REFERENCES derivations(derivation_id),
        FOREIGN KEY(fragment_id) REFERENCES evidence_fragments(fragment_id)
    )""",
    """CREATE TABLE validation_records (
        validation_id TEXT PRIMARY KEY, target_id TEXT NOT NULL,
        content_json TEXT NOT NULL
    )""",
    """CREATE TABLE review_decisions (
        decision_id TEXT PRIMARY KEY, target_id TEXT NOT NULL,
        content_json TEXT NOT NULL
    )""",
    """CREATE TABLE corrections (
        correction_id TEXT PRIMARY KEY,
        original_observation_id TEXT NOT NULL,
        corrected_observation_id TEXT NOT NULL,
        review_decision_id TEXT NOT NULL,
        content_json TEXT NOT NULL,
        FOREIGN KEY(original_observation_id) REFERENCES scientific_observations(observation_id),
        FOREIGN KEY(corrected_observation_id) REFERENCES scientific_observations(observation_id),
        FOREIGN KEY(review_decision_id) REFERENCES review_decisions(decision_id)
    )""",
    """CREATE TABLE adaptation_runs (
        adaptation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
        package_digest TEXT NOT NULL, content_json TEXT NOT NULL,
        FOREIGN KEY(package_digest) REFERENCES project_packages(package_digest)
    )""",
    """CREATE TABLE evaluation_runs (
        evaluation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
        package_digest TEXT NOT NULL, content_json TEXT NOT NULL,
        FOREIGN KEY(package_digest) REFERENCES project_packages(package_digest)
    )""",
)

_RESOLUTION_SCHEMA = (
    """CREATE TABLE resolution_records (
        resolution_id TEXT PRIMARY KEY,
        resolution_type TEXT NOT NULL,
        target_id TEXT NOT NULL,
        content_json TEXT NOT NULL,
        workflow_run_id TEXT NOT NULL,
        package_digest TEXT NOT NULL,
        FOREIGN KEY(package_digest) REFERENCES project_packages(package_digest)
    )""",
)

_MULTILINGUAL_SCHEMA = (
    """CREATE TABLE language_identifications (
        identification_id TEXT PRIMARY KEY,
        fragment_id TEXT NOT NULL,
        content_json TEXT NOT NULL,
        FOREIGN KEY(fragment_id) REFERENCES evidence_fragments(fragment_id)
    )""",
    """CREATE TABLE translations (
        translation_id TEXT PRIMARY KEY,
        fragment_id TEXT NOT NULL,
        identification_id TEXT NOT NULL,
        content_json TEXT NOT NULL,
        FOREIGN KEY(fragment_id) REFERENCES evidence_fragments(fragment_id),
        FOREIGN KEY(identification_id) REFERENCES language_identifications(identification_id)
    )""",
    """CREATE TABLE translation_interpretations (
        interpretation_id TEXT PRIMARY KEY,
        translation_id TEXT NOT NULL,
        content_json TEXT NOT NULL,
        FOREIGN KEY(translation_id) REFERENCES translations(translation_id)
    )""",
    """CREATE TABLE observation_translations (
        observation_id TEXT NOT NULL,
        translation_id TEXT NOT NULL,
        PRIMARY KEY(observation_id, translation_id),
        FOREIGN KEY(observation_id) REFERENCES scientific_observations(observation_id),
        FOREIGN KEY(translation_id) REFERENCES translations(translation_id)
    )""",
    """CREATE TABLE observation_translation_interpretations (
        observation_id TEXT NOT NULL,
        interpretation_id TEXT NOT NULL,
        PRIMARY KEY(observation_id, interpretation_id),
        FOREIGN KEY(observation_id) REFERENCES scientific_observations(observation_id),
        FOREIGN KEY(interpretation_id) REFERENCES translation_interpretations(interpretation_id)
    )""",
    """CREATE TABLE claim_translations (
        claim_id TEXT NOT NULL,
        translation_id TEXT NOT NULL,
        PRIMARY KEY(claim_id, translation_id),
        FOREIGN KEY(claim_id) REFERENCES claims(claim_id),
        FOREIGN KEY(translation_id) REFERENCES translations(translation_id)
    )""",
    """CREATE TABLE claim_translation_interpretations (
        claim_id TEXT NOT NULL,
        interpretation_id TEXT NOT NULL,
        PRIMARY KEY(claim_id, interpretation_id),
        FOREIGN KEY(claim_id) REFERENCES claims(claim_id),
        FOREIGN KEY(interpretation_id) REFERENCES translation_interpretations(interpretation_id)
    )""",
)


_EXTRACTION_CHECKPOINT_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS scientific_extraction_checkpoints (
        idempotency_key TEXT PRIMARY KEY,
        result_json TEXT NOT NULL
    )""",
)


_FIXED_EVIDENCE_SCHEMA = (
    """CREATE TABLE fixed_evidence_sources (
        source_key TEXT PRIMARY KEY,
        artifact_id TEXT NOT NULL UNIQUE REFERENCES source_artifacts(artifact_id)
    )""",
    "CREATE INDEX evidence_fragments_by_artifact ON evidence_fragments (artifact_id)",
)


class ScientificTransaction:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def extraction_checkpoint(self, idempotency_key: str) -> dict[str, Any] | None:
        row = self.connection.execute(
            "SELECT result_json FROM scientific_extraction_checkpoints WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        return json.loads(row["result_json"]) if row is not None else None

    def add_extraction_checkpoint(
        self, idempotency_key: str, result: dict[str, Any],
    ) -> None:
        self.connection.execute(
            "INSERT INTO scientific_extraction_checkpoints VALUES (?, ?)",
            (idempotency_key, _dump_value(result)),
        )

    def register_package(self, package: PackageRecord) -> str:
        self.connection.execute(
            "INSERT OR IGNORE INTO project_packages VALUES (?, ?, ?, ?, ?)",
            (
                package.package_digest,
                package.project_id,
                package.package_version,
                _dump_value(package.content),
                package.created_at.isoformat(),
            ),
        )
        row = self.connection.execute(
            "SELECT project_id, package_version, content_json FROM project_packages "
            "WHERE package_digest = ?",
            (package.package_digest,),
        ).fetchone()
        expected = _dump_value(package.content)
        if row is None or (
            row["project_id"], row["package_version"], row["content_json"]
        ) != (package.project_id, package.package_version, expected):
            raise IdempotencyConflictError(
                "project package version is already registered with different content"
            )
        return package.package_digest

    def register_task(self, task: ScientificTaskRecord) -> str:
        self.connection.execute(
            "INSERT OR IGNORE INTO scientific_tasks VALUES (?, ?, ?, ?, ?)",
            (
                task.task_id,
                task.project_id,
                task.package_digest,
                _dump_value(task.configuration),
                task.created_at.isoformat(),
            ),
        )
        row = self.connection.execute(
            "SELECT project_id, package_digest, configuration_json "
            "FROM scientific_tasks WHERE task_id = ?",
            (task.task_id,),
        ).fetchone()
        expected = _dump_value(task.configuration)
        if row is None or (
            row["project_id"], row["package_digest"], row["configuration_json"]
        ) != (task.project_id, task.package_digest, expected):
            raise IdempotencyConflictError(
                f"scientific task {task.task_id} is already registered differently"
            )
        return task.task_id

    def fixed_source_artifact(self, source_key: str) -> SourceArtifact | None:
        row = self.connection.execute(
            "SELECT source_artifacts.content_json FROM fixed_evidence_sources "
            "JOIN source_artifacts USING (artifact_id) WHERE source_key = ?",
            (source_key,),
        ).fetchone()
        return SourceArtifact.model_validate_json(row["content_json"]) if row is not None else None

    def artifact_for_fragment(self, fragment_id: str) -> tuple[SourceArtifact, str | None] | None:
        row = self.connection.execute(
            "SELECT source_artifacts.content_json, fixed_evidence_sources.source_key "
            "FROM evidence_fragments JOIN source_artifacts USING (artifact_id) "
            "LEFT JOIN fixed_evidence_sources USING (artifact_id) WHERE fragment_id = ?",
            (fragment_id,),
        ).fetchone()
        if row is None:
            return None
        return SourceArtifact.model_validate_json(row["content_json"]), row["source_key"]

    def fragments_for_artifact(self, artifact_id: str) -> tuple[EvidenceFragment, ...]:
        rows = self.connection.execute(
            "SELECT content_json FROM evidence_fragments WHERE artifact_id = ?",
            (artifact_id,),
        )
        return tuple(EvidenceFragment.model_validate_json(row["content_json"]) for row in rows)

    def bind_fixed_source(self, source_key: str, artifact_id: str) -> None:
        self.connection.execute(
            "INSERT INTO fixed_evidence_sources (source_key, artifact_id) VALUES (?, ?)",
            (source_key, artifact_id),
        )

    def add_artifact(self, artifact: SourceArtifact) -> str:
        self.connection.execute(
            "INSERT INTO source_artifacts VALUES (?, ?, ?, ?)",
            (
                artifact.artifact_id,
                _dump(artifact),
                artifact.content_hash,
                artifact.source_uri,
            ),
        )
        return artifact.artifact_id

    def add_fragment(self, fragment: EvidenceFragment) -> str:
        self.connection.execute(
            "INSERT INTO evidence_fragments VALUES (?, ?, ?)",
            (fragment.fragment_id, fragment.artifact_id, _dump(fragment)),
        )
        return fragment.fragment_id

    def _add_immutable(
        self, table: str, key_column: str, identifier: str, values: tuple[Any, ...]
    ) -> str:
        content = str(values[-1])
        existing = self.connection.execute(
            f"SELECT content_json FROM {table} WHERE {key_column} = ?",
            (identifier,),
        ).fetchone()
        if existing is not None:
            if existing["content_json"] == content:
                return identifier
            raise IdempotencyConflictError(
                f"{table} identifier {identifier} already represents different content"
            )
        placeholders = ", ".join("?" for _ in values)
        self.connection.execute(
            f"INSERT INTO {table} VALUES ({placeholders})",
            values,
        )
        return identifier

    def add_language_identification(
        self, identification: LanguageIdentification
    ) -> str:
        return self._add_immutable(
            "language_identifications",
            "identification_id",
            identification.identification_id,
            (
                identification.identification_id,
                identification.fragment_id,
                _dump(identification),
            ),
        )

    def add_translation(self, translation: TranslationRecord) -> str:
        return self._add_immutable(
            "translations",
            "translation_id",
            translation.translation_id,
            (
                translation.translation_id,
                translation.fragment_id,
                translation.language_identification_id,
                _dump(translation),
            ),
        )

    def add_translation_interpretation(
        self, interpretation: TranslationInterpretation
    ) -> str:
        return self._add_immutable(
            "translation_interpretations",
            "interpretation_id",
            interpretation.interpretation_id,
            (
                interpretation.interpretation_id,
                interpretation.translation_id,
                _dump(interpretation),
            ),
        )

    def get_entity(self, entity_id: str) -> Entity:
        row = self.connection.execute(
            "SELECT content_json FROM entities WHERE entity_id = ?", (entity_id,),
        ).fetchone()
        if row is None:
            raise KeyError(entity_id)
        return Entity.model_validate_json(row["content_json"])

    def add_entity(self, entity: Entity) -> str:
        content = _dump(entity)
        existing = self.connection.execute(
            "SELECT content_json FROM entities WHERE entity_id = ?",
            (entity.entity_id,),
        ).fetchone()
        if existing is not None:
            if existing["content_json"] == content:
                return entity.entity_id
            raise IdempotencyConflictError(
                f"entity identifier {entity.entity_id} already represents different content"
            )
        self.connection.execute(
            "INSERT INTO entities VALUES (?, ?)",
            (entity.entity_id, content),
        )
        return entity.entity_id

    def add_claim(self, claim: Claim, context: ScientificRecordContext) -> str:
        self.connection.execute(
            "INSERT INTO claims VALUES (?, ?, ?, ?, ?, ?)",
            (
                claim.claim_id,
                claim.subject_entity_id,
                _dump(claim),
                _dump(context),
                context.package_digest,
                context.workflow_run_id,
            ),
        )
        for fragment_id in claim.evidence_fragment_ids:
            self.connection.execute(
                "INSERT INTO claim_fragments VALUES (?, ?)",
                (claim.claim_id, fragment_id),
            )
        for translation_id in claim.translation_record_ids:
            self.connection.execute(
                "INSERT INTO claim_translations VALUES (?, ?)",
                (claim.claim_id, translation_id),
            )
        for interpretation_id in claim.translation_interpretation_ids:
            self.connection.execute(
                "INSERT INTO claim_translation_interpretations VALUES (?, ?)",
                (claim.claim_id, interpretation_id),
            )
        return claim.claim_id

    def add_observation(
        self,
        observation: Observation,
        context: ScientificRecordContext,
        *,
        idempotency_key: str,
    ) -> str:
        existing = self.connection.execute(
            """
            SELECT observation_id, content_json, context_json
            FROM scientific_observations WHERE idempotency_key = ?
            """,
            (idempotency_key,),
        ).fetchone()
        content_json = _dump(observation)
        context_json = _dump(context)
        if existing is not None:
            if (
                existing["observation_id"] == observation.observation_id
                and existing["content_json"] == content_json
                and existing["context_json"] == context_json
            ):
                return existing["observation_id"]
            raise IdempotencyConflictError(
                f"idempotency key already represents observation {existing['observation_id']}"
            )
        self.connection.execute(
            """
            INSERT INTO scientific_observations VALUES
                (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                observation.observation_id,
                observation.entity_id,
                content_json,
                context_json,
                context.task_id,
                context.package_digest,
                context.workflow_run_id,
                context.operation_id,
                context.origin.value,
                context.scientific_rule_id,
                idempotency_key,
            ),
        )
        for fragment_id in observation.evidence_fragment_ids:
            self.connection.execute(
                "INSERT INTO observation_fragments VALUES (?, ?)",
                (observation.observation_id, fragment_id),
            )
        for translation_id in observation.translation_record_ids:
            self.connection.execute(
                "INSERT INTO observation_translations VALUES (?, ?)",
                (observation.observation_id, translation_id),
            )
        for interpretation_id in observation.translation_interpretation_ids:
            self.connection.execute(
                "INSERT INTO observation_translation_interpretations VALUES (?, ?)",
                (observation.observation_id, interpretation_id),
            )
        return observation.observation_id

    def add_derivation(
        self, derivation: Derivation, context: ScientificRecordContext
    ) -> str:
        content, provenance = _dump(derivation), _dump(context)
        existing = self.connection.execute(
            "SELECT content_json, context_json FROM derivations WHERE derivation_id = ?",
            (derivation.derivation_id,),
        ).fetchone()
        if existing is not None:
            if existing["content_json"] == content and existing["context_json"] == provenance:
                return derivation.derivation_id
            raise IdempotencyConflictError(f"derivation {derivation.derivation_id} already represents other inputs")
        self.connection.execute(
            "INSERT INTO derivations VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                derivation.derivation_id,
                derivation.output_observation_id,
                content,
                provenance,
                derivation.rule_id,
                context.package_digest,
                context.workflow_run_id,
            ),
        )
        for observation_id in derivation.input_observation_ids:
            self.connection.execute(
                "INSERT INTO derivation_inputs VALUES (?, ?)",
                (derivation.derivation_id, observation_id),
            )
        for fragment_id in derivation.evidence_fragment_ids:
            self.connection.execute(
                "INSERT INTO derivation_fragments VALUES (?, ?)",
                (derivation.derivation_id, fragment_id),
            )
        return derivation.derivation_id

    def add_review_event(self, event: Any) -> str:
        self.connection.execute(
            "INSERT INTO review_decisions VALUES (?, ?, ?)",
            (event.event_id, event.observation_id, _dump(event)),
        )
        return event.event_id

    def flag_collection_dependents(
        self, observation_id: str, context: ScientificRecordContext, *, review_event_id: str,
    ) -> None:
        if context.collection_id is None:
            return
        rows = self.connection.execute(
            """
            WITH RECURSIVE dependent(id) AS (
                SELECT ?
                UNION
                SELECT d.output_observation_id
                FROM dependent p JOIN derivation_inputs i ON i.input_observation_id = p.id
                JOIN derivations d USING (derivation_id)
                WHERE d.package_digest = ? AND json_extract(d.context_json, '$.collection_id') = ?
            )
            SELECT id FROM dependent WHERE id != ?
            """,
            (observation_id, context.package_digest, context.collection_id, observation_id),
        ).fetchall()
        for row in rows:
            record = ValidationRecord(
                validation_id=f"revalidation-{review_event_id}:{row['id']}",
                target_id=row["id"], technical_valid=True,
                scientific_outcome="requires_human_review",
                details={"collection_revalidation": True, "changed_claim_ids": [observation_id],
                         "review_event_id": review_event_id},
            )
            self.connection.execute(
                "INSERT INTO validation_records VALUES (?, ?, ?)",
                (record.validation_id, record.target_id, _dump(record)),
            )

    def add_correction(self, correction: CorrectionRecord) -> str:
        self.connection.execute(
            "INSERT INTO corrections VALUES (?, ?, ?, ?, ?)",
            (
                correction.correction_id,
                correction.original_observation_id,
                correction.corrected_observation_id,
                correction.review_decision_id,
                _dump(correction),
            ),
        )
        return correction.correction_id


class ScientificRepository:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.database.migrate("scientific_repository", 1, _SCHEMA)
        self.database.migrate("scientific_repository", 2, _RESOLUTION_SCHEMA)
        self.database.migrate("scientific_repository", 3, _MULTILINGUAL_SCHEMA)
        self.database.migrate("scientific_repository", 4, _EXTRACTION_CHECKPOINT_SCHEMA)
        self.database.migrate("scientific_repository", 5, _FIXED_EVIDENCE_SCHEMA)

    @contextmanager
    def atomic(self) -> Generator[ScientificTransaction]:
        with self.database.transaction() as connection:
            yield ScientificTransaction(connection)

    def extraction_checkpoint(self, idempotency_key: str) -> dict[str, Any] | None:
        with closing(self.database.connect()) as connection:
            return ScientificTransaction(connection).extraction_checkpoint(idempotency_key)

    def register_package(self, package: PackageRecord) -> str:
        with self.atomic() as transaction:
            return transaction.register_package(package)

    def register_task(self, task: ScientificTaskRecord) -> str:
        with self.atomic() as transaction:
            return transaction.register_task(task)

    def add_entity(self, entity: Entity) -> str:
        with self.atomic() as transaction:
            return transaction.add_entity(entity)

    def add_language_identification(
        self, identification: LanguageIdentification
    ) -> str:
        with self.atomic() as transaction:
            return transaction.add_language_identification(identification)

    def add_translation(self, translation: TranslationRecord) -> str:
        with self.atomic() as transaction:
            return transaction.add_translation(translation)

    def add_translation_interpretation(
        self, interpretation: TranslationInterpretation
    ) -> str:
        with self.atomic() as transaction:
            return transaction.add_translation_interpretation(interpretation)

    def add_observation(
        self,
        observation: Observation,
        context: ScientificRecordContext,
        *,
        idempotency_key: str,
    ) -> str:
        with self.atomic() as transaction:
            return transaction.add_observation(
                observation, context, idempotency_key=idempotency_key
            )

    def add_review(self, decision: ReviewDecision) -> str:
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO review_decisions VALUES (?, ?, ?)",
                (decision.decision_id, decision.target_id, _dump(decision)),
            )
        return decision.decision_id

    def add_correction(self, correction: CorrectionRecord) -> str:
        with self.atomic() as transaction:
            return transaction.add_correction(correction)

    def add_review_event(self, event: Any) -> str:
        with self.atomic() as transaction:
            return transaction.add_review_event(event)

    def add_validation(self, validation: ValidationRecord) -> str:
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO validation_records VALUES (?, ?, ?)",
                (validation.validation_id, validation.target_id, _dump(validation)),
            )
        return validation.validation_id

    def add_resolution(self, resolution: ResolutionRecord) -> str:
        with self.database.transaction() as connection:
            content = _dump(resolution)
            existing = connection.execute(
                "SELECT content_json FROM resolution_records WHERE resolution_id = ?",
                (resolution.resolution_id,),
            ).fetchone()
            if existing is not None:
                prior = ResolutionRecord.model_validate_json(existing["content_json"])
                if prior.model_dump(exclude={"created_at"}) != resolution.model_dump(
                    exclude={"created_at"}
                ):
                    raise IdempotencyConflictError(
                        f"resolution {resolution.resolution_id} is already recorded differently"
                    )
                return resolution.resolution_id
            connection.execute(
                "INSERT INTO resolution_records VALUES (?, ?, ?, ?, ?, ?)",
                (
                    resolution.resolution_id,
                    resolution.resolution_type,
                    resolution.target_id,
                    content,
                    resolution.context.workflow_run_id,
                    resolution.context.package_digest,
                ),
            )
        return resolution.resolution_id

    def list_resolutions(
        self, *, workflow_run_id: str | None = None
    ) -> tuple[ResolutionRecord, ...]:
        query = "SELECT content_json FROM resolution_records"
        parameters: tuple[str, ...] = ()
        if workflow_run_id is not None:
            query += " WHERE workflow_run_id = ?"
            parameters = (workflow_run_id,)
        query += " ORDER BY resolution_id"
        with self.database.connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return tuple(
            ResolutionRecord.model_validate_json(row["content_json"]) for row in rows
        )

    def record_adaptation(self, record: AdaptationRunRecord) -> str:
        return self._record_run("adaptation_runs", "adaptation_id", record.adaptation_id, record.project_id, record.package_digest, _dump(record))

    def record_evaluation(self, record: EvaluationRunRecord) -> str:
        return self._record_run("evaluation_runs", "evaluation_id", record.evaluation_id, record.project_id, record.package_digest, _dump(record))

    def _record_run(self, table: str, id_column: str, identifier: str, project_id: str, package_digest: str, content: str) -> str:
        if table not in {"adaptation_runs", "evaluation_runs"}:
            raise ValueError("unsupported run table")
        with self.database.transaction() as connection:
            connection.execute(
                f"INSERT INTO {table} ({id_column}, project_id, package_digest, content_json) VALUES (?, ?, ?, ?)",
                (identifier, project_id, package_digest, content),
            )
        return identifier

    def get_entity(self, entity_id: str) -> Entity:
        return self._get_model("entities", "entity_id", entity_id, Entity)

    def get_claim(self, claim_id: str) -> Claim:
        return self._get_model("claims", "claim_id", claim_id, Claim)

    def get_fragment(self, fragment_id: str) -> EvidenceFragment:
        return self._get_model(
            "evidence_fragments", "fragment_id", fragment_id, EvidenceFragment
        )

    def get_artifact(self, artifact_id: str) -> SourceArtifact:
        return self._get_model(
            "source_artifacts", "artifact_id", artifact_id, SourceArtifact
        )

    def get_language_identification(
        self, identification_id: str
    ) -> LanguageIdentification:
        return self._get_model(
            "language_identifications",
            "identification_id",
            identification_id,
            LanguageIdentification,
        )

    def get_translation(self, translation_id: str) -> TranslationRecord:
        return self._get_model(
            "translations", "translation_id", translation_id, TranslationRecord
        )

    def translation_for_request(self, request_id: str) -> TranslationRecord | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT content_json FROM translations "
                "WHERE json_extract(content_json, '$.request_id') = ?",
                (request_id,),
            ).fetchone()
        return None if row is None else TranslationRecord.model_validate_json(row["content_json"])

    def get_translation_interpretation(
        self, interpretation_id: str
    ) -> TranslationInterpretation:
        return self._get_model(
            "translation_interpretations",
            "interpretation_id",
            interpretation_id,
            TranslationInterpretation,
        )

    def derivation_for_output(self, observation_id: str) -> Derivation | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT content_json FROM derivations WHERE output_observation_id = ?",
                (observation_id,),
            ).fetchone()
        return None if row is None else Derivation.model_validate_json(row["content_json"])

    def entity_normalization_input_ids(
        self, *, workflow_run_id: str
    ) -> tuple[str, ...]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT inputs.input_observation_id
                FROM derivation_inputs AS inputs
                JOIN derivations AS derivation
                  ON derivation.derivation_id = inputs.derivation_id
                WHERE derivation.workflow_run_id = ?
                  AND length(derivation.rule_id) = 38
                  AND substr(derivation.rule_id, 1, 18) = 'resolution-entity-'
                  AND substr(derivation.rule_id, 19) NOT GLOB '*[^0-9a-f]*'
                ORDER BY inputs.input_observation_id
                """,
                (workflow_run_id,),
            ).fetchall()
        return tuple(row["input_observation_id"] for row in rows)

    def entity_normalization_output_id(self, observation_id: str) -> str | None:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT derivation.output_observation_id
                FROM derivation_inputs AS inputs
                JOIN derivations AS derivation
                  ON derivation.derivation_id = inputs.derivation_id
                WHERE inputs.input_observation_id = ?
                  AND length(derivation.rule_id) = 38
                  AND substr(derivation.rule_id, 1, 18) = 'resolution-entity-'
                  AND substr(derivation.rule_id, 19) NOT GLOB '*[^0-9a-f]*'
                """,
                (observation_id,),
            ).fetchone()
        return None if row is None else str(row["output_observation_id"])

    def validations_for(self, observation_id: str) -> tuple[ValidationRecord, ...]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT content_json FROM validation_records WHERE target_id = ? ORDER BY rowid",
                (observation_id,),
            ).fetchall()
        return tuple(ValidationRecord.model_validate_json(row["content_json"]) for row in rows)

    def get_observation(self, observation_id: str) -> Observation:
        return self._get_model(
            "scientific_observations", "observation_id", observation_id, Observation
        )

    def get_observation_context(self, observation_id: str) -> ScientificRecordContext:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT context_json FROM scientific_observations WHERE observation_id = ?",
                (observation_id,),
            ).fetchone()
        if row is None:
            raise KeyError(observation_id)
        return ScientificRecordContext.model_validate_json(row["context_json"])

    def list_observations(
        self,
        *,
        workflow_run_id: str | None = None,
        project_id: str | None = None,
        package_digest: str | None = None,
        task_id: str | None = None,
    ) -> tuple[Observation, ...]:
        clauses: list[str] = []
        parameters: list[str] = []
        for column, value in (
            ("workflow_run_id", workflow_run_id),
            ("project_id", project_id),
            ("package_digest", package_digest),
            ("task_id", task_id),
        ):
            if value is not None:
                clauses.append(f"json_extract(context_json, '$.{column}') = ?")
                parameters.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT content_json FROM scientific_observations"
                + where
                + " ORDER BY observation_id",
                parameters,
            ).fetchall()
        return tuple(Observation.model_validate_json(row["content_json"]) for row in rows)

    def review_event_payloads(self, observation_id: str) -> tuple[str, ...]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT content_json FROM review_decisions WHERE target_id = ? ORDER BY rowid",
                (observation_id,),
            ).fetchall()
        return tuple(row["content_json"] for row in rows if '"event_id"' in row["content_json"])

    def list_corrections(self) -> tuple[CorrectionRecord, ...]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT content_json FROM corrections ORDER BY rowid"
            ).fetchall()
        return tuple(
            CorrectionRecord.model_validate_json(row["content_json"]) for row in rows
        )

    def _get_model(self, table: str, key: str, value: str, model: Any) -> Any:
        allowed = {
            ("entities", "entity_id"),
            ("claims", "claim_id"),
            ("scientific_observations", "observation_id"),
            ("evidence_fragments", "fragment_id"),
            ("source_artifacts", "artifact_id"),
            ("language_identifications", "identification_id"),
            ("translations", "translation_id"),
            ("translation_interpretations", "interpretation_id"),
        }
        if (table, key) not in allowed:
            raise ValueError("unsupported repository lookup")
        with self.database.connect() as connection:
            row = connection.execute(
                f"SELECT content_json FROM {table} WHERE {key} = ?", (value,)
            ).fetchone()
        if row is None:
            raise KeyError(value)
        return model.model_validate_json(row["content_json"])

    def observation_count(self) -> int:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM scientific_observations"
            ).fetchone()
        return int(row["count"])

    def corrections_for(self, observation_id: str) -> tuple[CorrectionRecord, ...]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT content_json FROM corrections
                WHERE original_observation_id = ? ORDER BY rowid
                """,
                (observation_id,),
            ).fetchall()
        return tuple(CorrectionRecord.model_validate_json(row["content_json"]) for row in rows)

    def reconstruct_lineage(self, observation_id: str) -> PersistedLineage:
        return reconstruct_lineage(self.database, observation_id)


def _dump(value: Any) -> str:
    return value.model_dump_json()


def _dump_value(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


__all__ = [
    "IdempotencyConflictError",
    "ScientificRepository",
    "ScientificTransaction",
]

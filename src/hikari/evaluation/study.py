"""Execution-side contracts and artifacts for a fixed-evidence scientific study."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Any, Literal

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from hikari.compiler.models import ScientificTask
from hikari.core.contracts import ExecutionBudget, IDENTIFIER_PATTERN, ReasoningUsage
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage


Identifier = Annotated[str, Field(pattern=IDENTIFIER_PATTERN)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
StudyTreatment = Literal[
    "t0_external_reference", "t1_schema_only", "t2_raw_demonstrations", "t3_learned_package",
    "t5_explicit_rule_reference",
]
StudyRoute = Literal["compiled", "bounded_codex", "search_corpus", "captured_external"]
ComparisonKind = Literal["mechanistic", "practical"]
MAX_CORPUS_SEARCH_FRAGMENT_CHARS = 2_000


def canonical_digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def write_study_artifact(path: Path, value: BaseModel) -> None:
    """Publish a complete artifact without replacing an earlier run."""
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(value.model_dump_json(indent=2).encode("utf-8") + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


class StudyModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class NamedStudyArmModel(StudyModel):
    arm_id: Identifier | None = None

    @model_serializer(mode="wrap")
    def omit_unnamed_arm(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload = handler(self)
        if self.arm_id is None:
            payload.pop("arm_id", None)
        return payload


class StudySource(StudyModel):
    uri: str = Field(min_length=1)
    text: str = Field(min_length=1)

    @model_validator(mode="after")
    def require_evidence(self) -> StudySource:
        if not self.text.strip() or self.text.startswith("\ufeff"):
            raise ValueError("Use nonempty UTF-8 text without a byte order mark")
        return self

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    def fragments(self) -> tuple[dict[str, str], ...]:
        digest = self.sha256
        return tuple(
            {
                "fragment_id": "fragment-" + canonical_digest([self.uri, digest, index])[:32],
                "source_uri": self.uri,
                "source_sha256": digest,
                "content": line.strip(),
            }
            for index, line in enumerate(self.text.splitlines()) if line.strip()
        )


class StudyCorpus(StudyModel):
    corpus_id: Identifier
    preparer: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    declaration: str = Field(min_length=1)
    sources: tuple[StudySource, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def require_unique_sources(self) -> StudyCorpus:
        if len({item.uri for item in self.sources}) != len(self.sources):
            raise ValueError("Study source URIs must be unique within a corpus")
        return self

    @property
    def digest(self) -> str:
        return canonical_digest(self.model_dump(mode="json"))

    def fragments(self) -> tuple[dict[str, str], ...]:
        return tuple(fragment for source in self.sources for fragment in source.fragments())


class StudyModelConfiguration(StudyModel):
    backend: str = Field(min_length=1)
    version: str | None = None
    model: str | None = None
    tool_permissions: tuple[str, ...] = ()


class StudyPreparation(StudyModel):
    demonstration_preparation_seconds: float | None = Field(default=None, ge=0)
    adaptation_usage: ReasoningUsage | None = None
    clarification_seconds: float | None = Field(default=None, ge=0)
    engineering_seconds: float | None = Field(default=None, ge=0)
    interventions: tuple[str, ...] = ()
    acquisition_cost: float | None = Field(default=None, ge=0)
    acquisition_cost_currency: str | None = None


class StudyApproval(StudyModel):
    actor: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    pilot_only: bool = False
    workflow_review_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class StudyRecords(StudyModel):
    records: tuple[dict[str, Any], ...] = ()
    abstention_keys: tuple[tuple[Any, ...], ...] = ()
    diagnostics: tuple[str, ...] = ()
    schema_valid: int | None = Field(default=None, ge=0)
    unprojected_observation_count: int = Field(default=0, ge=0)


class ExternalTreatmentCapture(StudyModel):
    implementation_version: str = Field(min_length=1)
    source_artifact_sha256: Digest
    original_run_id: str = Field(min_length=1)
    task_id: Identifier
    corpus_digest: Digest
    draft: StudyRecords
    reviewed: StudyRecords | None = None
    state: Literal["completed", "partial", "failed"]
    reasoning_calls: int | None = Field(default=None, ge=0)
    tool_calls: int | None = Field(default=None, ge=0)
    runtime_seconds: float | None = Field(default=None, ge=0)
    review_seconds: float | None = Field(default=None, ge=0)


class StudyRunIdentity(NamedStudyArmModel):
    experiment_id: Identifier
    comparison: ComparisonKind
    treatment: StudyTreatment
    route: StudyRoute
    task_id: Identifier
    replicate: int = Field(ge=1)
    framework_version: str = Field(min_length=1)
    framework_digest: Digest
    package_version: str | None = None
    package_digest: Digest | None = None
    model_configuration: StudyModelConfiguration | None = None
    corpus_id: Identifier
    corpus_digest: Digest
    exposure_digest: Digest

    @property
    def arm_key(self) -> tuple[StudyTreatment, StudyRoute, str | None]:
        return self.treatment, self.route, self.arm_id

    @property
    def run_id(self) -> str:
        return "study-" + canonical_digest(self.model_dump(mode="json"))


class StudyRunSpec(NamedStudyArmModel):
    experiment_id: Identifier
    comparison: ComparisonKind
    treatment: StudyTreatment
    route: StudyRoute
    partition: Literal["development", "holdout"] = "development"
    replicate: int = Field(ge=1)
    framework_version: str = Field(min_length=1)
    framework_digest: Digest
    task: ScientificTask
    corpus: StudyCorpus
    output_schema: dict[str, Any]
    abstention_key_fields: tuple[str, ...] = ()
    model_configuration: StudyModelConfiguration | None = None
    budget: ExecutionBudget = Field(default_factory=ExecutionBudget)
    preparations: StudyPreparation = Field(default_factory=StudyPreparation)
    package: ProjectPackage | None = None
    approval: StudyApproval | None = None
    demonstrations: tuple[dict[str, Any], ...] = ()
    external_capture: ExternalTreatmentCapture | None = None
    evaluator_canary_digest: Digest | None = None

    @model_validator(mode="after")
    def enforce_treatment(self) -> StudyRunSpec:
        Draft202012Validator.check_schema(self.output_schema)
        if self.output_schema.get("type") != "object":
            raise ValueError("A study must define an object schema for scientific records")
        if self.task.evidence_artifact_ids:
            raise ValueError("In a fixed-evidence study, declare all evidence in the corpus")
        if self.partition == "holdout" and self.evaluator_canary_digest is None:
            raise ValueError("A holdout run requires an evaluator-owned isolation canary")
        if self.route == "captured_external":
            if self.treatment != "t0_external_reference" or self.external_capture is None:
                raise ValueError("The external capture route requires a T0 capture")
            if self.external_capture.task_id != self.task.task_id or self.external_capture.corpus_digest != self.corpus.digest:
                raise ValueError("The external capture must match the study task and corpus")
            if self.package is not None or self.approval is not None or self.demonstrations:
                raise ValueError("A captured result cannot also supply HIKARI execution context")
            return self
        if self.treatment == "t0_external_reference" or self.external_capture is not None:
            raise ValueError("T0 uses the external capture route")
        if self.route == "search_corpus":
            if (self.treatment not in {"t1_schema_only", "t2_raw_demonstrations"} or self.comparison != "practical"
                    or self.model_configuration is None or self.model_configuration.tool_permissions != ("search_corpus",)
                    or not 1 <= self.budget.max_tool_calls <= min(8, self.budget.max_reasoning_calls - 1)):
                raise ValueError("A search_corpus arm requires T1 or T2, practical comparison, declared corpus search, "
                                 "one to eight tool calls and one additional reasoning call for the answer")
            if any(len(line.strip()) > MAX_CORPUS_SEARCH_FRAGMENT_CHARS
                   for source in self.corpus.sources for line in source.text.splitlines()):
                raise ValueError("Split frozen corpus passages into lines of at most 2,000 characters before the study.")
        else:
            if self.model_configuration is None or self.model_configuration.tool_permissions:
                raise ValueError("This execution route requires a bounded, tool-free reasoning configuration")
            if self.budget.max_tool_calls != 0:
                raise ValueError("This fixed-evidence route cannot use a tool-call budget")
        if (self.treatment == "t2_raw_demonstrations") != bool(self.demonstrations):
            raise ValueError("T2 requires demonstrations, and the other routes exclude raw demonstrations")
        requires_package = self.route == "compiled" or self.treatment in (
            "t3_learned_package", "t5_explicit_rule_reference",
        )
        if requires_package != (self.package is not None):
            raise ValueError("Supply a package for compiled execution or package-context arms only")
        if self.package is not None and self.treatment in ("t1_schema_only", "t2_raw_demonstrations"):
            if (
                self.package.knowledge_rules or self.package.knowledge_ledger_refs
                or self.package.induced_scientific_rules or self.package.declarative_rules
                or self.package.demonstration_ids or self.package.conditional_requirements
            ):
                raise ValueError("Schema-only and raw-demonstration compiled arms require a neutral scaffold")
        if (self.route == "compiled") != (self.approval is not None):
            raise ValueError("Compiled execution requires a recorded approval")
        if self.approval is not None and self.approval.pilot_only and self.partition == "holdout":
            raise ValueError("A provisional pilot cannot be used for holdout")
        return self

    @property
    def identity(self) -> StudyRunIdentity:
        return StudyRunIdentity(
            experiment_id=self.experiment_id,
            comparison=self.comparison,
            treatment=self.treatment,
            route=self.route,
            arm_id=self.arm_id,
            task_id=self.task.task_id,
            replicate=self.replicate,
            framework_version=self.framework_version,
            framework_digest=self.framework_digest,
            package_version=self.package.package_version if self.package else None,
            package_digest=package_digest(self.package) if self.package else None,
            model_configuration=self.model_configuration,
            corpus_id=self.corpus.corpus_id,
            corpus_digest=self.corpus.digest,
            exposure_digest=canonical_digest(self.model_dump(mode="json")),
        )


class StudyIsolation(StudyModel):
    probe: Literal["unverified", "permission_denied", "absent_in_runtime"]
    canary_path_digest: Digest | None = None
    process_principal: str


class StudyCapture(StudyModel):
    identity: StudyRunIdentity
    partition: Literal["development", "holdout"]
    isolation: StudyIsolation
    evidence_fragments: tuple[str, ...]
    state: str
    draft: StudyRecords
    reasoning_calls: int | None = Field(default=None, ge=0)
    tool_calls: int | None = Field(default=None, ge=0)
    runtime_seconds: float | None = Field(default=None, ge=0)
    failures: tuple[str, ...] = ()
    provenance_path: str | None = None
    actual_backend_versions: tuple[str, ...] = ()
    actual_models: tuple[str, ...] = ()
    acquisition_cost: float | None = Field(default=None, ge=0)
    acquisition_cost_currency: str | None = None
    recorded_run_id: str | None = None


class StudyReviewCapture(StudyModel):
    identity: StudyRunIdentity
    reviewed: StudyRecords
    review_seconds: float | None = Field(default=None, ge=0)
    apply_seconds: float | None = Field(default=None, ge=0)
    provenance_path: str | None = None
    workflow_state: str | None = None
    remaining_review_observation_ids: tuple[str, ...] = ()


class StudyReviewDecision(StudyModel):
    observation_id: str = Field(min_length=1)
    action: Literal["accept", "reject", "defer"]
    rationale: str = Field(min_length=1)


class StudyReviewPlan(StudyModel):
    reviewer_id: str = Field(min_length=1)
    decisions: tuple[StudyReviewDecision, ...] = Field(min_length=1)
    scientist_review_seconds: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def enforce_one_decision(self) -> StudyReviewPlan:
        if len({item.observation_id for item in self.decisions}) != len(self.decisions):
            raise ValueError("A review plan can decide each observation only once")
        return self

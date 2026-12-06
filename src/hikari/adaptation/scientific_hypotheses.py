"""Gate bounded mutation hypotheses on sealed development observations and archived execution."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from pydantic import Field, StringConstraints, model_validator

from hikari.evaluation.scientific_review import (
    ClaimJudgment,
    SealedDiagnosis,
    SealedJudgment,
)
from hikari.evaluation.study import Digest, StudyModel, canonical_digest
from hikari.transformations.models import RequirementState

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
MutationComponent = Literal[
    "add_extraction_guidance",
    "add_provisional_knowledge",
    "revise_provisional_knowledge",
    "revise_provisional_task_argument",
    "require_literal_source_quote",
]
EligibleStatus = Literal["established_configuration_deficiency", "plausible_configuration_hypothesis"]

_OUTSIDE_CONFIGURATION = frozenset({
    "software_defect", "evaluation_projection_error", "conflicting_scientific_requirements",
    "missing_scientific_authority", "unavailable_evidence",
})
_OPERATION_COMPONENTS: dict[str, frozenset[MutationComponent]] = {
    "task-binding": frozenset({"revise_provisional_task_argument"}),
    "evidence-extraction": frozenset({
        "add_extraction_guidance", "add_provisional_knowledge", "revise_provisional_knowledge",
    }),
    "deterministic-transformation": frozenset({"revise_provisional_task_argument"}),
    "scientific-validation": frozenset({"require_literal_source_quote"}),
}
_OPERATION_SIGNALS = {
    "task-binding": ("parameters",),
    "evidence-extraction": ("observation_ids", "abstained_fragment_ids", "extraction_diagnostics"),
    "deterministic-transformation": ("derivation_ids", "rule_abstentions", "rule_diagnostics"),
    "scientific-validation": ("validation_ids", "validation_dispositions"),
}
_ADVERSE_ABSTENTIONS = frozenset({"unnecessary", "inadequate", "contradictory"})
_DEFICIENT_CLAIMS = frozenset({"partial_scientifically_useful", "rejected"})


class ScientificTraceArtifact(StudyModel):
    path: Text
    sha256: Digest

    @model_validator(mode="after")
    def relative_archive_path(self) -> ScientificTraceArtifact:
        path = Path(self.path)
        if path.is_absolute() or not path.parts or ".." in path.parts:
            raise ValueError("Scientific trace artifacts require a relative archive path.")
        return self


class ScientificTraceReference(StudyModel):
    trace_id: Text
    kind: Literal["workflow_operation", "runtime_status", "configuration_check"]
    artifact: ScientificTraceArtifact
    pointer: tuple[str | Annotated[int, Field(ge=0, strict=True)], ...] = ()
    requirement_ids: tuple[Text, ...]


class ScientificTraceManifest(StudyModel):
    schema_version: Literal[1] = 1
    partition: Literal["development"] = "development"
    task_id: Text
    package_digest: Digest
    runtime_package_digest: Digest
    context_digest: Digest
    case_digest: Digest
    submission_digest: Digest
    judgment_digest: Digest
    capture: ScientificTraceArtifact
    envelope: ScientificTraceArtifact | None = None
    references: tuple[ScientificTraceReference, ...]

    @model_validator(mode="after")
    def unique_trace_ids(self) -> ScientificTraceManifest:
        if len({ref.trace_id for ref in self.references}) != len(self.references):
            raise ValueError("Duplicate scientific trace identifiers.")
        return self

    @property
    def digest(self) -> str:
        return canonical_digest(self.model_dump(mode="json"))


class ScientificHypothesisTarget(StudyModel):
    """A custodian's operation and object binding for one post-judgment diagnosis."""

    feedback_id: Text
    component: MutationComponent
    target_id: Text | None = None
    expected_behavior: Annotated[str, StringConstraints(strip_whitespace=True, min_length=16)]

    @model_validator(mode="after")
    def operation_target(self) -> ScientificHypothesisTarget:
        if (self.target_id is None) != (self.component == "add_provisional_knowledge"):
            raise ValueError("Only adding new provisional knowledge has no existing target identifier.")
        return self


class ScientificConfigurationCheck(StudyModel):
    """An independently pinned check of a configuration's observed and required behavior."""

    task_id: Text
    package_digest: Digest
    requirement_id: Text
    component: MutationComponent
    target_id: Text | None
    observed_behavior: Text
    expected_behavior: Text
    verification_method: Literal["deterministic_check", "human_adjudication"]

    @model_validator(mode="after")
    def distinct_behavior(self) -> ScientificConfigurationCheck:
        if self.observed_behavior.casefold() == self.expected_behavior.casefold():
            raise ValueError("The archived check does not show a configuration discrepancy.")
        return self


class _HypothesisDecision(StudyModel):
    feedback_id: Text
    diagnosis_feedback_id: Text
    task_id: Text
    requirement_id: Text
    judgment_digest: Digest
    reason: Text
    evidence_refs: tuple[Text, ...] = ()
    trace_refs: tuple[Text, ...] = ()


class _DecisionIdentity(TypedDict):
    feedback_id: str
    diagnosis_feedback_id: str
    task_id: str
    requirement_id: str
    judgment_digest: str


class EligibleScientificHypothesis(_HypothesisDecision):
    status: EligibleStatus
    authorized_targets: tuple[ScientificHypothesisTarget, ...] = Field(min_length=1)
    confirmation_digests: tuple[Digest, ...] = ()

    @property
    def allowed_components(self) -> tuple[MutationComponent, ...]:
        return tuple(dict.fromkeys(target.component for target in self.authorized_targets))


class IneligibleScientificHypothesis(_HypothesisDecision):
    status: Literal["ineligible"] = "ineligible"


class ScientificHypothesisReceipt(StudyModel):
    schema_version: Literal[1] = 1
    task_id: Text
    package_digest: Digest
    context_digest: Digest
    judgment_digest: Digest
    diagnosis_digest: Digest
    trace_digest: Digest
    decisions: tuple[EligibleScientificHypothesis | IneligibleScientificHypothesis, ...]

    @property
    def eligible(self) -> tuple[EligibleScientificHypothesis, ...]:
        return tuple(item for item in self.decisions if isinstance(item, EligibleScientificHypothesis))


def _local_path(root: Path, path: Path) -> Path:
    relative = path.relative_to(root) if path.is_absolute() else path
    current = root
    for part in relative.parts:
        if part == "..":
            raise ValueError("Scientific trace path escapes the experiment archive.")
        current /= part
        if current.is_symlink():
            raise ValueError("Scientific trace paths cannot traverse symlinks.")
    return current


def _capture_artifact(root: Path, path: Path) -> ScientificTraceArtifact:
    local = _local_path(root, path)
    return ScientificTraceArtifact(path=local.relative_to(root).as_posix(), sha256=sha256(local.read_bytes()).hexdigest())


def _read_artifact(root: Path, artifact: ScientificTraceArtifact) -> dict[str, Any]:
    raw = _local_path(root, Path(artifact.path)).read_bytes()
    if sha256(raw).hexdigest() != artifact.sha256:
        raise ValueError("Scientific trace archive hash mismatch.")
    document = json.loads(raw)
    if not isinstance(document, dict):
        raise TypeError("Scientific trace artifact must be a JSON object.")
    return document


def _runtime_identity(
    capture: dict[str, Any], envelope: dict[str, Any] | None, task_id: str,
) -> tuple[str, str]:
    identity = capture.get("identity")
    if not isinstance(identity, dict) or identity.get("task_id") != task_id:
        raise ValueError("Scientific trace capture belongs to a different task.")
    if capture.get("partition") != "development":
        raise ValueError("Scientific hypotheses require a development execution capture.")
    runtime = identity.get("package_digest")
    if not isinstance(runtime, str):
        raise TypeError("Scientific trace capture does not identify the runtime package.")
    if envelope is None:
        return runtime, runtime
    learned = envelope.get("learned_package_digest")
    if (
        envelope.get("scientific_partition") != "development"
        or envelope.get("runtime_package_digest") != runtime
        or not isinstance(learned, str)
        or (identity.get("corpus_digest") and envelope.get("corpus_digest") != identity["corpus_digest"])
    ):
        raise ValueError("Scientific execution envelope does not bind the learned and runtime packages.")
    return learned, runtime


def _workflow_operations(workflow: dict[str, Any], task_id: str, runtime_digest: str) -> dict[str, Any]:
    run = workflow.get("fixed_evidence")
    if (
        not isinstance(run, dict) or run.get("package_digest") != runtime_digest
        or not isinstance(run.get("task"), dict) or run["task"].get("task_id") != task_id
    ):
        raise ValueError("Scientific workflow trace belongs to a different task or runtime package.")
    workflow_run = workflow.get("workflow")
    operations = workflow_run.get("operations") if isinstance(workflow_run, dict) else None
    if not isinstance(operations, dict):
        raise TypeError("Scientific workflow trace lacks archived operation records.")
    return operations


def archive_scientific_trace(
    *,
    archive_root: Path,
    capture_path: Path,
    workflow_path: Path | None,
    judgment: SealedJudgment,
    requirement_ids: tuple[str, ...] | None = None,
    envelope_path: Path | None = None,
) -> ScientificTraceManifest:
    """Fingerprint exact archived runtime files in the custodian's development workspace."""
    root = archive_root.resolve()
    capture = _capture_artifact(root, capture_path)
    envelope = _capture_artifact(root, envelope_path) if envelope_path is not None else None
    package_digest, runtime_digest = _runtime_identity(
        _read_artifact(root, capture), _read_artifact(root, envelope) if envelope else None, judgment.task_id,
    )
    known_requirements = tuple(item.requirement_id for item in judgment.requirements)
    selected = known_requirements if requirement_ids is None else requirement_ids
    if set(selected) - set(known_requirements):
        raise ValueError("Trace requirement identifiers must be present in the sealed judgment.")
    references = [ScientificTraceReference(
        trace_id="runtime_status", kind="runtime_status", artifact=capture, requirement_ids=selected,
    )]
    if workflow_path is not None:
        workflow = _capture_artifact(root, workflow_path)
        operations = _workflow_operations(_read_artifact(root, workflow), judgment.task_id, runtime_digest)
        references.extend(
            ScientificTraceReference(
                trace_id=f"operation:{name}", kind="workflow_operation", artifact=workflow,
                pointer=("workflow", "operations", name), requirement_ids=selected,
            )
            for name in sorted(operations)
        )
    return ScientificTraceManifest(
        task_id=judgment.task_id, package_digest=package_digest, runtime_package_digest=runtime_digest,
        context_digest=judgment.context_digest, case_digest=judgment.case_digest,
        submission_digest=judgment.submission_digest, judgment_digest=judgment.digest, capture=capture,
        envelope=envelope, references=tuple(references),
    )


def _trace_fragment(
    root: Path,
    manifest: ScientificTraceManifest,
    reference: ScientificTraceReference,
    loaded: dict[ScientificTraceArtifact, dict[str, Any]],
) -> dict[str, Any]:
    artifact = reference.artifact
    if artifact not in loaded:
        loaded[artifact] = _read_artifact(root, artifact)
    document = loaded[artifact]
    if reference.kind == "runtime_status":
        if artifact != manifest.capture or reference.pointer or reference.trace_id != "runtime_status":
            raise ValueError("Runtime status must cite the bound capture.")
        return {"state": document["state"], "failures": document["failures"]}
    if reference.kind == "workflow_operation":
        operations = _workflow_operations(document, manifest.task_id, manifest.runtime_package_digest)
        name = reference.trace_id.removeprefix("operation:")
        if reference.trace_id != f"operation:{name}" or reference.pointer != ("workflow", "operations", name):
            raise ValueError("Workflow operation must cite its archived operation record.")
        fragment = operations[name]
        if not isinstance(fragment, dict) or fragment.get("operation_id") != name:
            raise ValueError("Workflow operation record does not match its identifier.")
        return fragment
    fragment: Any = document
    for part in reference.pointer:
        if (isinstance(part, str) and isinstance(fragment, dict)) or (
            isinstance(part, int) and isinstance(fragment, list)
        ):
            fragment = fragment[part]
        else:
            raise TypeError("Scientific trace pointer does not resolve in the archive.")
    if not isinstance(fragment, dict) or not fragment:
        raise ValueError("Scientific trace must resolve to a nonempty record.")
    return fragment


def _supports_component(component: MutationComponent, claim: ClaimJudgment) -> bool:
    if component == "add_extraction_guidance":
        return True
    if component in {"add_provisional_knowledge", "revise_provisional_knowledge"}:
        finding = claim.independent_reconstruction
        return finding is not None and finding.status in {"supported", "partial"}
    if component == "revise_provisional_task_argument":
        return claim.submitted_claim.derivation is not None
    return claim.evidence_support in {"unsupported", "unverifiable"}


def _supports_trace(
    component: MutationComponent, ref: ScientificTraceReference, fragment: dict[str, Any], requirement_id: str,
) -> bool:
    output = fragment.get("output")
    if ref.kind != "workflow_operation" or not isinstance(output, dict):
        return False
    operation = ref.trace_id.removeprefix("operation:")
    if operation == "deterministic-transformation" and component == "add_extraction_guidance":
        for section in ("rule_diagnostics", "rule_abstentions"):
            records = output.get(section)
            if not isinstance(records, list):
                continue
            for record in records:
                if not isinstance(record, dict) or record.get("attribute_id") != requirement_id:
                    continue
                requirements = record.get("requirements")
                if isinstance(requirements, list) and any(
                    isinstance(issue, dict)
                    and issue.get("state") == RequirementState.EXTRACTED_NOT_ASSEMBLED.value
                    and issue.get("observation_ids")
                    for issue in requirements
                ):
                    return True
        return False
    return component in _OPERATION_COMPONENTS.get(operation, ()) and any(
        output.get(signal) for signal in _OPERATION_SIGNALS[operation]
    )


def _confirmed_check(
    target: ScientificHypothesisTarget,
    fragment: dict[str, Any],
    expected_digests: frozenset[str],
    trace: ScientificTraceManifest,
    requirement_id: str,
) -> str | None:
    if not expected_digests:
        return None
    fingerprint = canonical_digest(fragment)
    if fingerprint not in expected_digests:
        return None
    check = ScientificConfigurationCheck.model_validate(fragment)
    if (
        (check.task_id, check.package_digest, check.requirement_id) == (
            trace.task_id, trace.package_digest, requirement_id,
        )
        and (check.component, check.target_id, check.expected_behavior) == (
            target.component, target.target_id, target.expected_behavior,
        )
    ):
        return fingerprint
    return None


def verify_scientific_hypotheses(
    *,
    judgment: SealedJudgment | Path,
    diagnosis: SealedDiagnosis | Path,
    trace: ScientificTraceManifest,
    archive_root: Path,
    expected_trace_digest: str,
    expected_context_digest: str,
    expected_package_digest: str,
    expected_task_id: str,
    targets: tuple[ScientificHypothesisTarget, ...],
    expected_confirmation_digests: tuple[str, ...] = (),
) -> ScientificHypothesisReceipt:
    """Classify each diagnosis using trusted scope pins and independently archived observations.

    Supply archive paths for legacy seals that precede optional schema defaults. Targets and
    independent confirmation pins come from the experiment custodian. The evaluator's
    confidence label never establishes a configuration deficiency.
    """
    judgment = SealedJudgment.model_validate_json(
        judgment.read_bytes() if isinstance(judgment, Path) else judgment.model_dump_json(),
    )
    diagnosis = SealedDiagnosis.model_validate_json(
        diagnosis.read_bytes() if isinstance(diagnosis, Path) else diagnosis.model_dump_json(),
    )
    trace = ScientificTraceManifest.model_validate_json(trace.model_dump_json())
    targets = tuple(ScientificHypothesisTarget.model_validate_json(target.model_dump_json()) for target in targets)
    bindings = {(target.feedback_id, target.component, target.target_id) for target in targets}
    if len(bindings) != len(targets):
        raise ValueError("Scientific hypothesis targets must have unique operation bindings per feedback item.")
    if (
        judgment.context_digest != expected_context_digest
        or judgment.task_id != expected_task_id
        or trace.package_digest != expected_package_digest
        or trace.digest != expected_trace_digest
        or (trace.task_id, trace.context_digest, trace.case_digest, trace.submission_digest, trace.judgment_digest)
        != (judgment.task_id, judgment.context_digest, judgment.case_digest, judgment.submission_digest, judgment.digest)
        or (diagnosis.context_digest, diagnosis.case_digest, diagnosis.submission_digest, diagnosis.judgment_digest)
        != (judgment.context_digest, judgment.case_digest, judgment.submission_digest, judgment.digest)
    ):
        raise ValueError("Scientific hypothesis evaluation does not match its pinned development artifacts.")
    root = archive_root.resolve()
    capture = _read_artifact(root, trace.capture)
    envelope = _read_artifact(root, trace.envelope) if trace.envelope else None
    if _runtime_identity(capture, envelope, judgment.task_id) != (trace.package_digest, trace.runtime_package_digest):
        raise ValueError("Scientific trace identities differ from its pinned capture.")
    if len({item.feedback_id for item in diagnosis.feedback}) != len(diagnosis.feedback):
        raise ValueError("Scientific diagnosis contains duplicate feedback identifiers.")
    refs = {reference.trace_id: reference for reference in trace.references}
    requirements = {item.requirement_id: item for item in judgment.requirements}
    if any(set(ref.requirement_ids) - requirements.keys() for ref in trace.references):
        raise ValueError("Scientific trace refers to a requirement outside the sealed judgment.")
    loaded = {trace.capture: capture}
    confirmations = frozenset(expected_confirmation_digests)
    decisions: list[EligibleScientificHypothesis | IneligibleScientificHypothesis] = []
    for item in diagnosis.feedback:
        metadata: _DecisionIdentity = {
            "feedback_id": "feedback-" + canonical_digest((judgment.task_id, item.feedback_id))[:24],
            "diagnosis_feedback_id": item.feedback_id,
            "task_id": judgment.task_id,
            "requirement_id": item.requirement_id,
            "judgment_digest": judgment.digest,
        }
        requirement = requirements.get(item.requirement_id)
        claims = tuple(claim for claim in judgment.claims if claim.requirement_id == item.requirement_id)
        abstentions = tuple(
            abstention for abstention in judgment.abstentions if abstention.requirement_id == item.requirement_id
        )
        deficient = tuple(
            claim for claim in claims if claim.record_disposition in _DEFICIENT_CLAIMS and not claim.adjudication_required
        )
        adverse = tuple(abstention for abstention in abstentions if abstention.disposition in _ADVERSE_ABSTENTIONS)
        reason = None
        if judgment.state != "completed" or diagnosis.state != "completed":
            reason = "incomplete_review"
        elif item.cause_class in _OUTSIDE_CONFIGURATION:
            reason = item.cause_class
        elif item.adjudication_required or (requirement and requirement.state == "unavailable"):
            reason = "scientific_adjudication_required"
        elif not requirement or (
            not deficient and not adverse and (
                requirement.state not in {"partial", "unattained"} or bool(abstentions)
                or any(claim.adjudication_required for claim in claims)
            )
        ):
            reason = "no_observed_deficiency"
        elif item.cause_class == "unresolved" and not (item.suspected_cause or "").strip():
            reason = "unresolved_cause"
        if reason:
            decisions.append(IneligibleScientificHypothesis(**metadata, reason=reason))
            continue

        known_evidence = {item.requirement_id}
        known_evidence.update(claim.claim_id for claim in claims)
        known_evidence.update(claim.finding_id for claim in claims if claim.finding_id)
        known_evidence.update(abstention.abstention_id for abstention in abstentions)
        if set(item.evidence_refs) - known_evidence:
            decisions.append(IneligibleScientificHypothesis(**metadata, reason="unrelated_evidence"))
            continue

        cited = set(item.evidence_refs)
        claim_support = tuple(claim for claim in deficient if claim.claim_id in cited or claim.finding_id in cited)
        adverse_support = any(abstention.abstention_id in cited for abstention in adverse)
        item_targets = tuple(target for target in targets if target.feedback_id == item.feedback_id)
        fragments = []
        try:
            for trace_id in dict.fromkeys(item.trace_refs):
                ref = refs[trace_id]
                if item.requirement_id not in ref.requirement_ids:
                    raise ValueError("Trace belongs to a different scientific requirement.")
                fragments.append((ref, _trace_fragment(root, trace, ref, loaded)))
        except (KeyError, IndexError, OSError, TypeError, ValueError):
            decisions.append(IneligibleScientificHypothesis(**metadata, reason="unverifiable_trace"))
            continue
        if not item_targets:
            decisions.append(IneligibleScientificHypothesis(**metadata, reason="no_authorized_target"))
            continue

        authorized = []
        verified = {}
        for target in item_targets:
            checks = tuple(sorted({
                fingerprint for ref, fragment in fragments
                if ref.kind == "configuration_check"
                if (fingerprint := _confirmed_check(target, fragment, confirmations, trace, item.requirement_id))
            }))
            has_record_support = any(_supports_component(target.component, claim) for claim in claim_support)
            has_abstention_support = adverse_support and target.component == "add_extraction_guidance"
            has_trace_support = any(
                _supports_trace(target.component, ref, fragment, item.requirement_id) for ref, fragment in fragments
            )
            if checks or (
                item.cause_class != "resource_exhaustion"
                and (has_trace_support or has_record_support or has_abstention_support)
            ):
                authorized.append(target)
                if checks:
                    verified[target] = checks
        if not authorized:
            decisions.append(IneligibleScientificHypothesis(**metadata, reason="no_relevant_support"))
            continue
        # A confirmed finding authorizes only the confirmed targets. Keep other suggested
        # interventions out of that established finding's authorization.
        decisions.append(EligibleScientificHypothesis(
            **metadata,
            status="established_configuration_deficiency" if verified else "plausible_configuration_hypothesis",
            reason="independently_confirmed_configuration_check" if verified else "bounded_scientific_hypothesis",
            authorized_targets=tuple(verified) if verified else tuple(authorized),
            confirmation_digests=tuple(sorted({fingerprint for checks in verified.values() for fingerprint in checks})),
            evidence_refs=tuple(dict.fromkeys(item.evidence_refs)),
            trace_refs=tuple(ref.trace_id for ref, _ in fragments),
        ))
    return ScientificHypothesisReceipt(
        task_id=judgment.task_id, package_digest=trace.package_digest, context_digest=judgment.context_digest,
        judgment_digest=judgment.digest, diagnosis_digest=diagnosis.digest, trace_digest=trace.digest,
        decisions=tuple(decisions),
    )

"""Independent source reconstruction, scientific comparison, and post-judgment diagnosis."""

from __future__ import annotations

import re
from functools import lru_cache
from math import isclose, isfinite
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict, TypeVar

from pint.errors import DimensionalityError, PintError
from pydantic import Field, ValidationError, model_validator

from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import (
    ExecutionBudget,
    ReasoningRequest,
    ReasoningStatus,
    ReasoningUsage,
)
from hikari.evaluation.study import (
    Digest,
    StudyModel,
    canonical_digest,
    write_study_artifact,
)
from hikari.evidence.models import Observation
from hikari.transformations.engine import ScientificRuleEngine
from hikari.transformations.formula_models import (
    FormulaBinding,
    ScientificFormula,
    validate_formula_bindings,
)
from hikari.transformations.formulas import execute_formula

Text = Annotated[str, Field(min_length=1)]
Value = float | int | bool | str
ReviewField = Literal["unit", "entity", "time", "geography", "scope", "qualifier"]
ReviewDisposition = Literal[
    "accepted", "accepted_with_qualification", "partial_scientifically_useful", "rejected", "unresolved_human_review",
]
AbstentionDisposition = Literal["appropriate", "unnecessary", "inadequate", "contradictory", "unresolved"]
Alignment = Literal["match", "mismatch", "unknown", "not_applicable"]
JudgmentProfile = Literal["legacy", "orthogonal"]
Completeness = Literal["complete", "incomplete", "indeterminate", "not_applicable"]
OperationalCompletion = Literal["completed", "partial", "failed", "deferred", "unknown"]
DiscoveryEffort = Literal["sufficient", "insufficient", "unassessed"]
AbstentionBasis = Literal[
    "insufficient_available_evidence", "supported_measurement_available", "conflicting_evidence",
    "missing_scientific_authority", "reviewer_uncertainty", "incorrect_rationale",
]
ReleaseReadiness = Literal["eligible_for_release_review", "blocked", "awaiting_independent_assessment"]
ScientificRelevance = Literal["relevant", "irrelevant", "indeterminate", "not_applicable"]
MethodApplicability = Literal["applicable", "inapplicable", "indeterminate", "not_applicable"]
CauseClass = Literal[
    "learned_configuration", "missing_scientific_knowledge", "incorrect_scientific_rule", "incorrect_task_binding",
    "software_defect", "evaluation_projection_error", "conflicting_scientific_requirements", "unavailable_evidence",
    "missing_scientific_authority", "resource_exhaustion", "unresolved",
]
_ACCEPTED = frozenset({"accepted", "accepted_with_qualification"})


def _unique(items: tuple[Any, ...], attribute: str) -> None:
    if len({getattr(item, attribute) for item in items}) != len(items):
        raise ValueError(f"Duplicate {attribute} in scientific review input.")


class ReviewAuthority(StudyModel):
    authority_id: Text
    content: Text
    provenance: Literal["approved", "reconstructed", "experiment_specific", "empirical", "proposed"]


class ScientificReviewContext(StudyModel):
    context_id: Text
    version: Text
    documents: tuple[ReviewAuthority, ...] = ()
    judgment_profile: JudgmentProfile = Field(default="legacy", exclude_if=lambda value: value == "legacy")

    @model_validator(mode="after")
    def validate_authorities(self) -> ScientificReviewContext:
        _unique(self.documents, "authority_id")
        return self

    @property
    def digest(self) -> str:
        return canonical_digest(self.model_dump(mode="json"))


class ReviewRequirement(StudyModel):
    requirement_id: Text
    definition: Text
    entity: str | None = None
    required_fields: tuple[ReviewField, ...] = ()
    minimum_observations: int = Field(default=1, ge=1)
    requires_derivation: bool = False
    absolute_tolerance: float = Field(default=0, ge=0)
    authority_conflict: str | None = None
    unit_equivalences: tuple[tuple[Text, Text], ...] = ()
    scientific_fields: tuple[ReviewField, ...] | None = Field(default=None, exclude_if=lambda value: value is None)
    applies: bool = Field(default=True, exclude_if=lambda value: value is True)
    allows_justified_withholding: bool = Field(default=False, exclude_if=lambda value: value is False)


class ReviewEvidence(StudyModel):
    evidence_id: Text
    source_url: Text
    locator: Text
    excerpt: Text
    original_sha256: Digest | None = None


class ReviewCitation(StudyModel):
    evidence_id: Text
    quote: Text


class ContextFact(StudyModel):
    key: Text
    value: Value


class ReviewFormula(StudyModel):
    formula: ScientificFormula
    binding: FormulaBinding
    parameters: tuple[ContextFact, ...] = ()


class ReviewCase(StudyModel):
    case_id: Text
    task_objective: Text
    requirements: tuple[ReviewRequirement, ...] = Field(min_length=1)
    evidence: tuple[ReviewEvidence, ...] = ()
    authority_documents: tuple[ReviewAuthority, ...] = ()
    formulas: tuple[ReviewFormula, ...] = ()
    evidence_boundary: Literal["fixed", "open_ended"] = Field(default="fixed", exclude_if=lambda value: value == "fixed")

    @model_validator(mode="after")
    def validate_case(self) -> ReviewCase:
        _unique(self.requirements, "requirement_id")
        _unique(self.evidence, "evidence_id")
        _unique(self.authority_documents, "authority_id")
        if self.formulas:
            requirements = {item.requirement_id: item for item in self.requirements}
            validate_formula_bindings(
                tuple(entry.formula for entry in self.formulas), tuple(entry.binding for entry in self.formulas),
                observation_attributes=set(requirements),
            )
            for entry in self.formulas:
                _unique(entry.parameters, "key")
                if not requirements[entry.formula.output.attribute_id].requires_derivation:
                    raise ValueError("A reviewed formula requires an explicit derivation requirement.")
        return self

    @property
    def digest(self) -> str:
        return canonical_digest(self.model_dump(mode="json"))


class ReviewMeasurement(StudyModel):
    value: Value | None = None
    unit: str | None = None
    entity: str | None = None
    time: str | None = None
    geography: str | None = None
    scope: str | None = None
    qualifier: str | None = None
    qualifier_role: Literal["consequential", "attribution", "unknown"] | None = None
    temporal_context: tuple[ContextFact, ...] = ()
    scientific_context: tuple[ContextFact, ...] = ()
    counted_unit: str | None = Field(default=None, exclude_if=lambda value: value is None)
    measurement_type: str | None = Field(default=None, exclude_if=lambda value: value is None)
    measured_population: str | None = Field(default=None, exclude_if=lambda value: value is None)
    evidence: tuple[ReviewCitation, ...] = ()


class ReviewArgument(StudyModel):
    argument_id: Text
    value: Value
    unit: Text
    source: Text


class ReviewDerivation(StudyModel):
    formula_id: Text
    formula_version: Text
    arguments: tuple[ReviewArgument, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_arguments(self) -> ReviewDerivation:
        _unique(self.arguments, "argument_id")
        return self


class ReviewClaim(ReviewMeasurement):
    # Submissions can preserve a raw bound. The frozen reconstruction contract still emits a scalar.
    value: Value | dict[str, Any] | None = None  # ty: ignore[incompatible-attribute-override]
    claim_id: Text
    requirement_id: Text
    derivation: ReviewDerivation | None = None


class ReviewAbstention(StudyModel):
    abstention_id: Text
    requirement_id: Text
    reason: Text
    missing_argument_ids: tuple[Text, ...] = ()


class ScientificSubmission(StudyModel):
    submission_id: Text
    claims: tuple[ReviewClaim, ...] = ()
    abstentions: tuple[ReviewAbstention, ...] = ()
    operational_completion: OperationalCompletion | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_submission(self) -> ScientificSubmission:
        _unique(self.claims, "claim_id")
        _unique(self.abstentions, "abstention_id")
        return self

    @property
    def digest(self) -> str:
        return canonical_digest(self.model_dump(mode="json"))


class ReconstructionFinding(ReviewMeasurement):
    finding_id: Text
    requirement_id: Text
    status: Literal["supported", "partial", "insufficient", "ambiguous", "unavailable"]
    rationale: Text
    authority_ids: tuple[str, ...] = ()


class _ReconstructionResponse(StudyModel):
    findings: tuple[ReconstructionFinding, ...]


class ScientificAlignments(StudyModel):
    evidence: Alignment = "unknown"
    entity: Alignment = "unknown"
    unit: Alignment = "unknown"
    time: Alignment = "unknown"
    geography: Alignment = "unknown"
    scope: Alignment = "unknown"
    qualifier: Alignment = "unknown"
    measurement_type: Alignment | None = Field(default=None, exclude_if=lambda value: value is None)
    measured_population: Alignment | None = Field(default=None, exclude_if=lambda value: value is None)


class _ClaimComparison(StudyModel):
    claim_id: Text
    finding_id: str | None = None
    record_disposition: ReviewDisposition
    alignments: ScientificAlignments = Field(default_factory=ScientificAlignments)
    rationale: Text
    authority_ids: tuple[str, ...] = ()


class ClaimJudgment(_ClaimComparison):
    requirement_id: Text
    submitted_claim: ReviewClaim
    independent_reconstruction: ReconstructionFinding | None = None
    scientific_correspondence: Literal["match", "qualified_match", "partial", "mismatch", "unknown"]
    measurement_correctness: Literal["correct", "incorrect", "unknown"]
    evidence_support: Literal["supported", "supports_partial", "unsupported", "unverifiable"]
    required_fields_satisfied: tuple[ReviewField, ...] = ()
    required_fields_missing: tuple[ReviewField, ...] = ()
    required_fields_unverified: tuple[ReviewField, ...] = ()
    derivation_validity: Literal["verified", "unverified", "incorrect", "not_applicable"] = "not_applicable"
    adjudication_required: bool = False
    scientific_relevance: ScientificRelevance | None = Field(
        default=None, exclude_if=lambda value: value is None,
    )
    entity_attribution: Alignment | None = Field(default=None, exclude_if=lambda value: value is None)
    method_applicability: MethodApplicability | None = Field(
        default=None, exclude_if=lambda value: value is None,
    )
    scientific_completeness: Completeness | None = Field(default=None, exclude_if=lambda value: value is None)
    product_completeness: Completeness | None = Field(default=None, exclude_if=lambda value: value is None)
    release_readiness: ReleaseReadiness | None = Field(default=None, exclude_if=lambda value: value is None)


class _ClaimAxes(TypedDict, total=False):
    scientific_relevance: ScientificRelevance
    entity_attribution: Alignment
    method_applicability: MethodApplicability
    scientific_completeness: Completeness
    product_completeness: Completeness
    release_readiness: ReleaseReadiness


class _AbstentionComparison(StudyModel):
    abstention_id: Text
    disposition: AbstentionDisposition
    rationale: Text
    basis: AbstentionBasis | None = Field(default=None, exclude_if=lambda value: value is None)


class AbstentionJudgment(_AbstentionComparison):
    requirement_id: Text
    product_completeness: Completeness | None = Field(default=None, exclude_if=lambda value: value is None)
    verified_missing_argument_ids: tuple[str, ...] | None = Field(default=None, exclude_if=lambda value: value is None)


class _JudgmentResponse(StudyModel):
    claims: tuple[_ClaimComparison, ...]
    abstentions: tuple[_AbstentionComparison, ...]


class RequirementJudgment(StudyModel):
    requirement_id: Text
    complete_observations: int = Field(ge=0)
    required_observations: int = Field(ge=1)
    state: Literal["attained", "partial", "unattained", "unavailable", "not_applicable"]
    useful_partial_observations: int | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    unsupported_observation_ids: tuple[str, ...] | None = Field(default=None, exclude_if=lambda value: value is None)
    unassessed_observation_ids: tuple[str, ...] | None = Field(default=None, exclude_if=lambda value: value is None)
    scientifically_justified_withholding: bool | None = Field(default=None, exclude_if=lambda value: value is None)


class ScientificFeedback(StudyModel):
    feedback_id: Text
    requirement_id: Text
    observed_failure: Text
    suspected_cause: str | None = None
    cause_class: CauseClass = "unresolved"
    cause_confidence: Literal["established", "suspected", "unknown"] = "unknown"
    evidence_refs: tuple[str, ...] = ()
    trace_refs: tuple[str, ...] = ()
    suggested_improvement: Text
    constraints_to_preserve: tuple[str, ...] = ()
    adjudication_required: bool = False


class _DiagnosisResponse(StudyModel):
    feedback: tuple[ScientificFeedback, ...]


class ReviewerCall(StudyModel):
    request_id: Text
    request_sha256: Digest
    backend: Text
    backend_version: str | None = None
    usage: ReasoningUsage | None = None
    status: ReasoningStatus


class _SealedReview(StudyModel):
    schema_version: Literal[1] = 1
    context_digest: Digest
    case_digest: Digest
    call: ReviewerCall | None = None
    state: Literal["completed", "failed", "blocked"] = "completed"
    errors: tuple[str, ...] = ()
    digest: Digest

    @model_validator(mode="before")
    @classmethod
    def check_seal(cls, value: Any) -> Any:
        # Verify original serialized fields before introducing newer optional defaults.
        if isinstance(value, dict):
            payload = {name: field for name, field in value.items() if name != "digest"}
            if value.get("digest") != canonical_digest(payload):
                raise ValueError("Scientific review seal digest mismatch.")
        return value


class ReviewDerivationResult(StudyModel):
    finding_id: Text
    derivation: ReviewDerivation


class ReviewFormulaState(StudyModel):
    requirement_id: Text
    entity: Text
    eligible_source_arguments: tuple[str, ...]
    missing_arguments: tuple[str, ...]


class SealedReconstruction(_SealedReview):
    case_id: Text
    findings: tuple[ReconstructionFinding, ...] = ()
    formula_results: tuple[ReviewDerivationResult, ...] = ()
    formula_states: tuple[ReviewFormulaState, ...] = ()


class SealedJudgment(_SealedReview):
    evaluation_id: Text
    task_id: Text
    submission_digest: Digest
    reconstruction_digest: Digest
    claims: tuple[ClaimJudgment, ...] = ()
    abstentions: tuple[AbstentionJudgment, ...] = ()
    requirements: tuple[RequirementJudgment, ...] = ()
    task_attainment: Literal["attained", "partial", "unattained", "unavailable", "not_applicable"] = "unavailable"
    operational_completion: OperationalCompletion | None = Field(default=None, exclude_if=lambda value: value is None)
    discovery_effort: DiscoveryEffort | None = Field(default=None, exclude_if=lambda value: value is None)
    release_readiness: ReleaseReadiness | None = Field(default=None, exclude_if=lambda value: value is None)


class SealedDiagnosis(_SealedReview):
    submission_digest: Digest
    judgment_digest: Digest
    feedback: tuple[ScientificFeedback, ...] = ()


_T = TypeVar("_T", bound=StudyModel)
_Seal = TypeVar("_Seal", bound=_SealedReview)


def _save_seal(model: type[_Seal], directory: Path, filename: str, **fields: Any) -> _Seal:
    # Normalize defaults into the digest so that serialized and in-memory proofs agree.
    unsigned = model.model_construct(digest="0" * 64, **fields)
    raw = unsigned.model_dump(mode="json", exclude={"digest"})
    sealed = model.model_validate({**raw, "digest": canonical_digest(raw)})
    write_study_artifact(directory / filename, sealed)
    return sealed


def _valid_citations(references: tuple[ReviewCitation, ...], evidence: dict[str, ReviewEvidence]) -> bool:
    return bool(references) and all(
        ref.quote.strip() and ref.evidence_id in evidence and ref.quote in evidence[ref.evidence_id].excerpt
        for ref in references
    )


@lru_cache(maxsize=1)
def _engine() -> ScientificRuleEngine:
    return ScientificRuleEngine()


def _value_agrees(claim: ReviewMeasurement | ReviewArgument, finding: ReviewMeasurement | ReviewArgument,
                  tolerance: float, equivalences: tuple[tuple[str, str], ...] = (), *,
                  scoped_count_units: bool = False) -> bool | None:
    left = _project_value(claim)[0] if isinstance(claim, ReviewMeasurement) else claim.value
    right = _project_value(finding)[0] if isinstance(finding, ReviewMeasurement) else finding.value
    if left is None or right is None:
        return None
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if not isinstance(left, (float, int)) or not isinstance(right, (float, int)):
        return left == right
    left_unit = claim.unit or (claim.counted_unit if isinstance(claim, ReviewMeasurement) else None)
    right_unit = finding.unit or (finding.counted_unit if isinstance(finding, ReviewMeasurement) else None)
    pair = {_normalized(left_unit), _normalized(right_unit)}
    if len(pair) > 1 and not scoped_count_units and not any(
        pair == {_normalized(a), _normalized(b)} for a, b in equivalences
    ):
        if not left_unit or not right_unit:
            return None
        try:
            left = float(_engine().units.Quantity(left, left_unit).to(right_unit).magnitude)
        except DimensionalityError:
            return False
        except PintError:
            return None
    return isclose(left, right, rel_tol=1e-12, abs_tol=tolerance)


def _verified_derivation(claim: ReviewDerivation | None, expected: ReviewDerivation | None) -> bool | None:
    if claim is None or expected is None:
        return None
    if (claim.formula_id, claim.formula_version) != (expected.formula_id, expected.formula_version):
        return False
    actual = {item.argument_id: item for item in claim.arguments}
    if actual.keys() != {item.argument_id for item in expected.arguments}:
        return None
    return all(item.source == actual[item.argument_id].source
               and _value_agrees(actual[item.argument_id], item, 0) is True for item in expected.arguments)


def _normalized(text: str | None) -> str:
    return " ".join((text or "").casefold().replace("_", " ").split())


_ATTRIBUTION = re.compile(r"(?:(?:operator|publisher|source|agency|author)[ -]reported|reported)", re.IGNORECASE)
_QUALIFIER_SUFFIX = re.compile(r"\s*[,(;]\s*(" + _ATTRIBUTION.pattern + r")\)?$", re.IGNORECASE)


def _qualifier(text: str | None, *, value: Value | None = None, unit: str | None = None) -> str:
    label = _normalized(text).rstrip(".")
    label = _QUALIFIER_SUFFIX.sub("", label)
    for prefix in ("at least", "more than", "greater than", "at most", "up to", "less than",
                   "approximately", "approximate", "about", "estimated"):
        remainder = label.removeprefix(prefix + " ")
        if remainder == label:
            continue
        match = re.fullmatch(r"(-?\d+(?:\.\d+)?)(?: (.+))?", remainder)
        if match and type(value) in (int, float):
            amount, printed_unit = match.groups()
            if float(amount) == value and (printed_unit is None or printed_unit == _normalized(unit)):
                label = prefix
                break
    if _ATTRIBUTION.fullmatch(label):
        return ""
    match label:
        case "approximate" | "approximately" | "about":
            return "approximate"
        case "at least" | "lower bound at least":
            return "lower bound inclusive"
        case "more than" | "greater than" | "strict lower bound":
            return "lower bound exclusive"
        case "up to" | "at most" | "no more than":
            return "upper bound inclusive"
        case "less than" | "strict upper bound":
            return "upper bound exclusive"
        case "estimate" | "estimated":
            return "estimated"
        case "hypothetical" | "conditional hypothetical":
            return "hypothetical"
        case "exact" | "unqualified":
            return ""
    return label


_BOUNDS = {
    "approximate", "lower bound inclusive", "lower bound exclusive", "lower bound",
    "upper bound inclusive", "upper bound exclusive", "upper bound",
}
_QUALIFICATION_STATES = _BOUNDS | {"estimated", "planned", "operating"}
_SCOPE_KEYS = frozenset({
    "scope", "measurement scope", "inventory scope", "population scope",
    "population or inventory scope", "population or inventory definition",
})


def _context_labels(measurement: ReviewMeasurement, keys: frozenset[str]) -> set[str]:
    return {
        _normalized(fact.value) for fact in measurement.scientific_context
        if isinstance(fact.value, str) and _normalized(fact.key) in keys and _normalized(fact.value)
    }


def _scope_values(measurement: ReviewMeasurement) -> set[str]:
    return _context_labels(measurement, _SCOPE_KEYS) | ({_normalized(measurement.scope)} - {""})


def _scope(measurement: ReviewMeasurement) -> str:
    values = _scope_values(measurement)
    return next(iter(values)) if len(values) == 1 else ""


def _semantic_label(measurement: ReviewMeasurement, field: str) -> str:
    values = _context_labels(measurement, frozenset({_normalized(field)}))
    values.add(_normalized(getattr(measurement, field)))
    values.discard("")
    return next(iter(values)) if len(values) == 1 else ""


def _same_counted_object(first: str, second: str) -> bool:
    singular, plural = sorted((_normalized(first), _normalized(second)), key=len)
    return singular == plural or (
        len(singular) > 2 and singular.isalpha() and not singular.endswith(("s", "x", "z", "ch", "sh"))
        and plural == singular + "s"
    )


def _scoped_count_units(claim: ReviewClaim, finding: ReconstructionFinding, alignments: ScientificAlignments) -> bool:
    """Reconcile a bare counted object with an explicitly corroborated scoped label."""
    if len(_scope_values(claim)) > 1 or len(_scope_values(finding)) > 1:
        return False
    if not claim.unit or not finding.unit:
        return False
    first = _normalized(claim.unit)
    second = _normalized(finding.unit)
    if not first or not second or first == second:
        return False
    # Keep registered units on the dimensional conversion path.
    try:
        _engine().units.parse_units(claim.unit)
        _engine().units.parse_units(finding.unit)
    except PintError:
        pass
    else:
        return False
    explicit_units = {_normalized(item.counted_unit) for item in (claim, finding)} - {""}
    if claim.counted_unit and finding.counted_unit and _same_counted_object(first, second):
        return all(_same_counted_object(first, unit) for unit in explicit_units)
    bare, scoped = sorted((first, second), key=len)
    modifier, separator, scoped_object = scoped.rpartition(" ")
    if not separator or not _same_counted_object(bare, scoped_object):
        return False
    for unit in explicit_units:
        role_modifier, _, role_object = unit.rpartition(" ")
        if role_modifier not in {"", modifier} or not _same_counted_object(bare, role_object):
            return False
    labels = [set(filter(None, (_scope(item), _semantic_label(item, "measurement_type"),
                                _semantic_label(item, "measured_population")))) for item in (claim, finding)]
    if (labels[0] & labels[1]) & {scoped, modifier}:
        return True
    bare_side = labels[0] if first == bare else labels[1]
    bare_measurement, scoped_measurement = (claim, finding) if first == bare else (finding, claim)
    roles_reversed = (
        _normalized(bare_measurement.counted_unit).rpartition(" ")[0] == modifier
        and _same_counted_object(bare, scoped_measurement.counted_unit or "")
        and all(getattr(alignments, field) == "match" for field in (
            "evidence", "entity", "measurement_type", "measured_population",
        ))
    )
    return bool(
        claim.counted_unit and finding.counted_unit and _scope(claim) and _scope(finding)
        and alignments.scope == "match" and (bare_side & {scoped, modifier} or roles_reversed)
    )


def _project_value(measurement: ReviewMeasurement) -> tuple[Value | None, str]:
    """Read exact scalar and bound shapes without rewriting the submitted representation."""
    value = measurement.value
    qualifier = _qualifier(measurement.qualifier, value=None if isinstance(value, dict) else value, unit=measurement.unit)
    if not isinstance(value, dict):
        return value, qualifier
    number = value.get("value")
    if type(number) not in (int, float) or (isinstance(number, float) and not isfinite(number)):
        return None, qualifier
    qualifier = _qualifier(measurement.qualifier, value=number, unit=measurement.unit)
    if value.keys() == {"value"}:
        return number, qualifier
    if value.keys() == {"value", "lower_bound"} and value["lower_bound"] is True:
        bound = "lower bound inclusive"
    elif value.keys() == {"value", "bound"} and isinstance(value["bound"], str):
        bound = _qualifier(value["bound"])
    else:
        return None, qualifier
    if bound not in _BOUNDS or (measurement.qualifier and qualifier != bound):
        return None, qualifier
    return number, bound


def _observation_key(item: ReconstructionFinding) -> tuple[str, ...]:
    if not item.entity:
        return ("unknown-entity",)
    return (*(_normalized(getattr(item, field)) for field in ("entity", "time", "geography")), _scope(item))


def _review_formulas(
    case: ReviewCase, findings: tuple[ReconstructionFinding, ...],
) -> tuple[tuple[ReconstructionFinding, ...], tuple[ReviewDerivationResult, ...], tuple[ReviewFormulaState, ...]]:
    if not case.formulas:
        return findings, (), ()
    formula_ids = {entry.formula.output.attribute_id for entry in case.formulas}
    ingredients = [item for item in findings if item.requirement_id not in formula_ids]
    existing = [item for item in findings if item.requirement_id in formula_ids]
    citations = {item.finding_id: item.evidence for item in findings}
    review = []
    states = []
    derivations = {}
    for formula, binding in validate_formula_bindings(
        tuple(item.formula for item in case.formulas), tuple(item.binding for item in case.formulas),
        observation_attributes={item.requirement_id for item in case.requirements},
    ):
        entry = next(item for item in case.formulas if item.binding == binding)
        requirement = next(item for item in case.requirements if item.requirement_id == formula.output.attribute_id)
        if requirement.authority_conflict is not None:
            ingredients.extend(
                item.model_copy(update={"status": "ambiguous", "value": None, "rationale": requirement.authority_conflict})
                for item in existing if item.requirement_id == requirement.requirement_id
            )
            continue
        observations = tuple(
            Observation(
                observation_id=item.finding_id, entity_id=item.entity, attribute_id=item.requirement_id,
                value=item.value, unit=item.unit, evidence_fragment_ids=tuple(ref.evidence_id for ref in item.evidence),
                temporal_context={fact.key: fact.value for fact in item.temporal_context},
                scientific_context={fact.key: fact.value for fact in item.scientific_context},
            )
            for item in ingredients if item.status == "supported" and item.value is not None and item.entity is not None
        )
        entities = tuple(dict.fromkeys(item.entity_id for item in observations))
        produced = []
        reasons: list[str] = []
        for entity in entities:
            finding_id = f"calculated-{canonical_digest([case.case_id, binding.rule_id, entity])[:20]}"
            result = execute_formula(
                formula, binding, observations, entity_id=entity, output_observation_id=finding_id,
                parameters={fact.key: fact.value for fact in entry.parameters}, derivations=derivations,
            )
            invalid = {issue.argument_id for issue in result.requirement_issues}
            if None not in invalid:
                states.append(ReviewFormulaState(
                    requirement_id=requirement.requirement_id, entity=entity,
                    eligible_source_arguments=tuple(
                        argument.argument_id for argument in binding.arguments
                        if argument.source.value in {"source_observation", "deterministic_derivation"}
                        and argument.argument_id not in invalid
                    ),
                    missing_arguments=result.missing_dependency_ids,
                ))
            if result.output_observation is None or result.derivation is None:
                reasons.extend(result.warnings)
                if result.missing_dependency_ids:
                    reasons.append("Unbound or unavailable arguments: " + ", ".join(result.missing_dependency_ids))
                continue
            observation = result.output_observation
            exact_sources = tuple(dict.fromkeys(
                (ref.evidence_id, ref.quote) for key in result.derivation.input_observation_ids
                for ref in citations.get(key, ())
            ))
            anchor = next(item for item in ingredients if item.finding_id == result.derivation.input_observation_ids[0])
            verified = ReconstructionFinding(
                finding_id=finding_id, requirement_id=requirement.requirement_id,
                status="partial" if observation.uncertainty else "supported", entity=entity,
                value=observation.value, unit=observation.unit, time=anchor.time, geography=anchor.geography,
                qualifier=anchor.qualifier if observation.uncertainty else
                "hypothetical" if formula.output.interpretation == "hypothetical" else None,
                scope=formula.output.interpretation,
                temporal_context=tuple(ContextFact(key=key, value=value) for key, value in observation.temporal_context.items()),
                scientific_context=tuple(ContextFact(key=key, value=value) for key, value in observation.scientific_context.items()),
                evidence=tuple(ReviewCitation(evidence_id=key, quote=quote) for key, quote in exact_sources),
                rationale="Reproduced independently from source reconstruction using the authorized typed formula and inputs.",
            )
            lineage = observation.extensions["formula"]["arguments"]
            review.append(ReviewDerivationResult(
                finding_id=finding_id,
                derivation=ReviewDerivation(
                    formula_id=formula.formula_id, formula_version=formula.version,
                    arguments=tuple(
                        ReviewArgument(argument_id=argument.argument_id, value=lineage[argument.argument_id]["normalized_value"],
                                       unit=argument.unit, source=lineage[argument.argument_id]["source"])
                        for argument in formula.arguments if argument.argument_id in lineage
                    ),
                ),
            ))
            derivations[finding_id] = result.derivation
            citations[finding_id] = verified.evidence
            produced.append(verified)
        if produced:
            ingredients.extend(produced)
        else:
            originals = [item for item in existing if item.requirement_id == requirement.requirement_id]
            reason = " ".join(dict.fromkeys(reasons)) or "No supported entity-scoped numeric arguments were available."
            ingredients.extend(item.model_copy(update={"status": "insufficient", "value": None, "rationale": reason})
                               for item in originals)
    return tuple(ingredients), tuple(review), tuple(states)


class IndependentScientificEvaluator:
    """The reviewer consumes a pinned case first, a submission second, and internal traces last."""

    def __init__(self, backend: ReasoningBackend, context: ScientificReviewContext, *,
                 expected_context_digest: str, timeout_seconds: float = 180) -> None:
        self.backend = backend
        self.context = context
        self.expected_context_digest = expected_context_digest
        self.budget = ExecutionBudget(max_reasoning_calls=1, max_tool_calls=0, max_retries=0, timeout_seconds=timeout_seconds)
        self._verify_context()

    def _verify_context(self) -> None:
        if self.context.digest != self.expected_context_digest:
            raise ValueError("Reviewer context does not match its frozen digest.")

    def _base(self, case: ReviewCase) -> dict[str, str]:
        self._verify_context()
        return {"context_digest": self.expected_context_digest, "case_digest": case.digest}

    def _ask(self, stage: str, response: type[_T], context: dict[str, Any], instructions: str) -> tuple[_T | None, ReviewerCall, tuple[str, ...]]:
        request = ReasoningRequest(
            request_id=f"{stage}-{canonical_digest([self.expected_context_digest, context])[:24]}",
            task_instructions=instructions,
            context=context,
            # Documents are reference materials and never create authority or expand access.
            project_knowledge={
                "reviewer_context": self.context.model_dump(mode="json"),
                "reviewer_context_digest": self.expected_context_digest,
            },
            output_schema=response.model_json_schema(),
            constraints=(
                "No tools are available. Use only supplied original evidence and case-specific authority.",
                "Advisory reviewer context cannot create scientific authority. Preserve uncertainty and authority conflicts.",
                "Explicitly separate supported facts, scientific judgments, and suspected internal causes.",
            ),
            budget=self.budget,
        )
        request_hash = canonical_digest(request.model_dump(mode="json"))
        try:
            raw = self.backend.reason(request)
        except (OSError, RuntimeError, ValueError) as exc:
            return None, ReviewerCall(request_id=request.request_id, request_sha256=request_hash,
                                      backend=type(self.backend).__name__, status=ReasoningStatus.FAILED), (str(exc),)
        call = ReviewerCall(request_id=request.request_id, request_sha256=request_hash, backend=raw.backend_name,
                            backend_version=raw.backend_version, usage=raw.usage, status=raw.status)
        if raw.status is not ReasoningStatus.SUCCEEDED or raw.structured_output is None:
            return None, call, raw.errors or (raw.status.value,)
        try:
            return response.model_validate(raw.structured_output), call, ()
        except ValidationError as exc:
            return None, call, (str(exc),)

    def reconstruct(self, case: ReviewCase, directory: Path) -> SealedReconstruction:
        base = self._base(case)
        directory.mkdir(parents=True, exist_ok=True)
        if (directory / "reconstruction.json").exists():
            raise FileExistsError("Scientific reconstruction already sealed.")
        # Do not pass a submission, candidate, review answer key, or an earlier backend state.
        context = {"review_case": case.model_dump(mode="json")}
        finding, call, errors = self._ask(
            "reconstruct", _ReconstructionResponse, context,
            "Reconstruct the measurements independently from original evidence for every named requirement. Use unique "
            "finding IDs and exact source quotes. Preserve units, entity, period, geography, scope and qualifiers. "
            "For counts, use counted_unit for the object counted and unit for the source's measurement label. "
            "Record source-supported measurement_type, measured_population and scope separately. "
            "A qualifier changes measurement meaning, for example a bound, approximation, or planned status. "
            "Publisher attribution is provenance; retain it in rationale rather than treating it as a required qualifier. "
            "Return distinct findings if several observations satisfy a requirement. Represent absent or conflicting "
            "findings explicitly. Use unavailable for a requested value absent from the supplied evidence, and "
            "ambiguous when the evidence is conflicting or its meaning is uncertain. Never infer global absence "
            "from the available evidence boundary. For typed formulas reconstruct source arguments first, including scientific context "
            "and reference-period keys specified by the binding. Deterministic validation will reproduce calculation.",
        )
        evidence = {item.evidence_id: item for item in case.evidence}
        findings = finding.findings if finding else ()
        results: tuple[ReviewDerivationResult, ...] = ()
        states: tuple[ReviewFormulaState, ...] = ()
        if finding is not None:
            try:
                _unique(findings, "finding_id")
                if {item.requirement_id for item in findings} != {item.requirement_id for item in case.requirements}:
                    raise ValueError("Reconstruction does not cover the exact frozen requirements.")
                for item in findings:
                    if item.evidence and not _valid_citations(item.evidence, evidence):
                        raise ValueError("A reconstructed citation does not match original evidence.")
                    if item.status == "supported" and (not item.evidence or item.value is None):
                        raise ValueError("A supported reconstruction requires a value and exact evidence.")
                findings, results, states = _review_formulas(case, findings)
            except ValueError as exc:
                errors = (str(exc),)
        return _save_seal(
            SealedReconstruction, directory, "reconstruction.json", **base, case_id=case.case_id, call=call,
            findings=findings if not errors else (), formula_results=results if not errors else (),
            formula_states=states if not errors else (),
            state="failed" if errors else "completed", errors=errors,
        )

    def judge(self, case: ReviewCase, submission: ScientificSubmission, directory: Path, *,
              discovery_effort: DiscoveryEffort | None = None) -> SealedJudgment:
        """Compare evidence independently of any separately assessed discovery effort."""
        base = self._base(case)
        orthogonal = self.context.judgment_profile == "orthogonal"
        reconstruction = SealedReconstruction.model_validate_json((directory / "reconstruction.json").read_bytes())
        if reconstruction.context_digest != base["context_digest"] or reconstruction.case_digest != base["case_digest"]:
            raise ValueError("Scientific reconstruction seal is bound to a different case or reviewer context.")
        if (directory / "judgment.json").exists():
            raise FileExistsError("Scientific judgment already sealed.")
        requirements = {item.requirement_id: item for item in case.requirements}
        if {item.requirement_id for item in (*submission.claims, *submission.abstentions)} - requirements.keys():
            raise ValueError("Submission refers to a scientific requirement outside the case.")
        binding = dict(base, evaluation_id=f"review-{submission.digest[:24]}", task_id=case.case_id,
                       submission_digest=submission.digest, reconstruction_digest=reconstruction.digest)
        if orthogonal:
            binding["operational_completion"] = submission.operational_completion or "unknown"
        if case.evidence_boundary == "open_ended" or discovery_effort is not None:
            binding["discovery_effort"] = discovery_effort or "unassessed"
        if reconstruction.state != "completed":
            return _save_seal(SealedJudgment, directory, "judgment.json", **binding, state="blocked",
                              release_readiness="awaiting_independent_assessment" if orthogonal else None,
                              errors=("Independent reconstruction did not complete.",))
        axis_instructions = (
            " Judge evidence support, value, entity and target scope independently from incomplete metadata or an "
            "unassembled product. Reserve mismatch for contradicted submitted fields. Distinguish an appropriate "
            "scientific withholding decision from its incomplete structured representation. Explain separately "
            "whether supplied evidence is insufficient, conflicting, or uncertain, and whether scientific authority "
            "is missing. An unavailable finding can justify withholding when the submitted reason is accurate."
        ) if orthogonal else ""
        result, call, errors = self._ask(
            "judge", _JudgmentResponse, {
                "review_case": case.model_dump(mode="json"),
                "independent_reconstruction": reconstruction.model_dump(mode="json"),
                "submitted_science": submission.model_dump(mode="json"),
            },
            "Compare each submitted claim and abstention against the sealed reconstruction and original evidence. "
            "Return each submitted ID once. Use one most directly corresponding finding ID per submitted claim "
            "or no ID when no finding corresponds. Check that submitted citations support the claimed scientific "
            "meaning, not merely that the quote exists. Preserve bounds and distinguish components from derived results. "
            "If the correct bound or approximate threshold is reported as exact, preserve the supported threshold as "
            "partial. Reporter attribution already in the evidence chain does not require a qualifier field. "
            "Compare the counted object separately from measurement type, measured population and scope. "
            "Use explicit case-scoped unit equivalences only when the scientific meaning matches. "
            "An explicitly stated context fact can supply scope; never infer unstated scope. "
            "An unresolved authority or incompatible scope is not scientific acceptance. Do not diagnose runtime causes."
            + axis_instructions,
        )
        if result is not None:
            try:
                claims, abstentions = self._judge_records(case, submission, result, reconstruction, orthogonal=orthogonal)
            except ValueError as exc:
                errors = (str(exc),)
        if errors:
            return _save_seal(
                SealedJudgment, directory, "judgment.json", **binding, state="failed", errors=errors, call=call,
                release_readiness="awaiting_independent_assessment" if orthogonal else None,
            )
        requirement_rows = self._requirements(case, claims, abstentions, reconstruction, orthogonal=orthogonal)
        applicable = tuple(item for item in requirement_rows if item.state != "not_applicable")
        if not applicable:
            attainment = "not_applicable"
        elif all(item.state == "attained" for item in applicable):
            attainment = "attained"
        elif any(item.state in {"attained", "partial"} for item in applicable):
            attainment = "partial"
        elif all(item.state == "unavailable" for item in applicable):
            attainment = "unavailable"
        else:
            attainment = "unattained"
        readiness = None
        if orthogonal:
            if any(item.release_readiness == "awaiting_independent_assessment" for item in claims) or any(
                item.state == "unavailable" for item in applicable
            ) or any(item.disposition == "unresolved" for item in abstentions):
                readiness = "awaiting_independent_assessment"
            elif (attainment == "attained" and submission.operational_completion == "completed"
                  and all(item.release_readiness == "eligible_for_release_review" for item in claims)
                  and all(item.disposition == "appropriate" and item.product_completeness == "complete" for item in abstentions)):
                readiness = "eligible_for_release_review"
            else:
                readiness = "blocked"
        return _save_seal(
            SealedJudgment, directory, "judgment.json", **binding, call=call, claims=claims, abstentions=abstentions,
            requirements=requirement_rows, task_attainment=attainment, release_readiness=readiness,
        )

    @staticmethod
    def _judge_records(case: ReviewCase, submission: ScientificSubmission, result: _JudgmentResponse,
                       reconstruction: SealedReconstruction, *,
                       orthogonal: bool = False) -> tuple[tuple[ClaimJudgment, ...], tuple[AbstentionJudgment, ...]]:
        _unique(result.claims, "claim_id")
        _unique(result.abstentions, "abstention_id")
        submitted = {item.claim_id: item for item in submission.claims}
        abstained = {item.abstention_id: item for item in submission.abstentions}
        if {item.claim_id for item in result.claims} != submitted.keys() or {item.abstention_id for item in result.abstentions} != abstained.keys():
            raise ValueError("Scientific judgment does not cover the exact submitted claim and abstention IDs.")
        evidence = {item.evidence_id: item for item in case.evidence}
        independent = {item.finding_id: item for item in reconstruction.findings}
        formulas = {item.finding_id: item.derivation for item in reconstruction.formula_results}
        requirements = {item.requirement_id: item for item in case.requirements}
        judgments = []
        for item in result.claims:
            claim = submitted[item.claim_id]
            requirement = requirements[claim.requirement_id]
            finding = independent.get(item.finding_id or "")
            if item.finding_id and (finding is None or finding.requirement_id != claim.requirement_id):
                raise ValueError("Scientific judgment refers to an unknown or inapplicable reconstruction.")
            judgments.append(_checked_claim(
                item, claim, requirement, finding, evidence, formulas.get(item.finding_id or ""), orthogonal=orthogonal,
            ))
        abstentions = []
        for item in result.abstentions:
            requirement_id = abstained[item.abstention_id].requirement_id
            matching = tuple(item for item in reconstruction.findings if item.requirement_id == requirement_id)
            requirement = requirements[requirement_id]
            enough = len({_observation_key(item) for item in matching if item.status == "supported"}) >= requirement.minimum_observations
            missing = set(abstained[item.abstention_id].missing_argument_ids)
            formula_states = tuple(
                row for row in reconstruction.formula_states if row.requirement_id == requirement_id
                and (requirement.entity is None or _normalized(requirement.entity) == _normalized(row.entity))
            )
            eligible = {key for row in formula_states for key in row.eligible_source_arguments}
            contradicted = missing & eligible
            disposition, rationale, basis = item.disposition, item.rationale, item.basis
            verified_missing = set()
            if orthogonal and formula_states and all(row.missing_arguments for row in formula_states):
                verified_missing = {key for row in formula_states for key in row.missing_arguments}
            if requirement.authority_conflict is not None:
                disposition, rationale = "unresolved", requirement.authority_conflict
                basis = "missing_scientific_authority"
            elif enough:
                disposition, rationale = "unnecessary", "The sealed reconstruction supports the required measurements."
                basis = "supported_measurement_available"
            elif verified_missing:
                disposition = "appropriate"
                basis = "insufficient_available_evidence"
                rationale = "The independent reconstruction lacks required formula arguments. " + rationale
            elif contradicted:
                disposition = "inadequate"
                basis = "incorrect_rationale"
                rationale = "Independently reconstructed observations exist for allegedly missing arguments: " + ", ".join(sorted(contradicted))
            elif matching and any(row.status == "ambiguous" for row in matching) and disposition == "appropriate":
                if basis != "conflicting_evidence" or not any(row.status == "ambiguous" and row.evidence for row in matching):
                    disposition, basis = "unresolved", "reviewer_uncertainty"
                    rationale = "The independent reconstruction is ambiguous and the stated withholding reason is unverified. " + rationale
            elif matching and all(row.status in {"unavailable", "insufficient"} for row in matching) and disposition == "appropriate":
                if basis not in {"missing_scientific_authority", "conflicting_evidence"}:
                    basis = "insufficient_available_evidence"
                    rationale = "The supplied evidence does not support the requested measurement. " + rationale
                else:
                    disposition, basis = "unresolved", "reviewer_uncertainty"
            product = None
            if orthogonal:
                if not requirement.applies:
                    product = "not_applicable"
                elif disposition == "unresolved":
                    product = "indeterminate"
                elif disposition in {"inadequate", "contradictory"} or (verified_missing and missing != verified_missing):
                    product = "incomplete"
                else:
                    product = "complete"
            abstentions.append(AbstentionJudgment(
                abstention_id=item.abstention_id, requirement_id=requirement_id, disposition=disposition,
                rationale=rationale, product_completeness=product,
                basis=basis if orthogonal else None,
                verified_missing_argument_ids=tuple(sorted(verified_missing)) if orthogonal else None,
            ))
        return tuple(judgments), tuple(abstentions)

    @staticmethod
    def _requirements(
        case: ReviewCase, claims: tuple[ClaimJudgment, ...], abstentions: tuple[AbstentionJudgment, ...],
        reconstruction: SealedReconstruction, *, orthogonal: bool = False,
    ) -> tuple[RequirementJudgment, ...]:
        requirements = []
        for requirement in case.requirements:
            key = requirement.requirement_id
            scoped = tuple(item for item in claims if item.requirement_id == key)
            unique = {
                _observation_key(item.independent_reconstruction) for item in scoped
                if item.record_disposition in _ACCEPTED and item.independent_reconstruction is not None
            }
            independent = tuple(item for item in reconstruction.findings if item.requirement_id == key)
            withheld = any(item.requirement_id == key and item.disposition == "appropriate" for item in abstentions)
            partial = {
                _observation_key(item.independent_reconstruction) for item in scoped
                if item.independent_reconstruction is not None and item.record_disposition == "partial_scientifically_useful"
                and item.scientific_relevance == "relevant" and item.measurement_correctness == "correct"
                and item.evidence_support in {"supported", "supports_partial"}
            } - unique
            if orthogonal and not requirement.applies:
                state = "not_applicable"
            elif requirement.authority_conflict is not None:
                state = "unavailable"
            elif len(unique) >= requirement.minimum_observations or (
                (not orthogonal or requirement.allows_justified_withholding) and not unique
                and not any(item.status == "supported" for item in independent)
                and withheld
                and not any(item.record_disposition == "rejected" for item in scoped)
            ):
                state = "attained"
            elif unique or partial or (
                not orthogonal and any(item.record_disposition == "partial_scientifically_useful" for item in scoped)
            ):
                state = "partial"
            elif independent and all(item.status in {"ambiguous", "unavailable"} for item in independent):
                state = "unavailable"
            else:
                state = "unattained"
            requirements.append(RequirementJudgment(
                requirement_id=key, complete_observations=len(unique),
                required_observations=requirement.minimum_observations, state=state,
                useful_partial_observations=min(len(partial), max(0, requirement.minimum_observations - len(unique)))
                if orthogonal else None,
                unsupported_observation_ids=tuple(item.claim_id for item in scoped if item.evidence_support == "unsupported")
                if orthogonal else None,
                unassessed_observation_ids=tuple(
                    item.claim_id for item in scoped if item.release_readiness == "awaiting_independent_assessment"
                ) if orthogonal else None,
                scientifically_justified_withholding=withheld if orthogonal else None,
            ))
        return tuple(requirements)

    def diagnose(self, case: ReviewCase, submission: ScientificSubmission, directory: Path, *,
                 configuration: dict[str, Any], execution_trace: dict[str, Any]) -> SealedDiagnosis:
        base = self._base(case)
        judgment = SealedJudgment.model_validate_json((directory / "judgment.json").read_bytes())
        if (judgment.context_digest != base["context_digest"] or judgment.case_digest != base["case_digest"]
                or judgment.submission_digest != submission.digest or judgment.state != "completed"):
            raise ValueError("Diagnosis requires the completed scientific judgment seal for this submission.")
        if (directory / "diagnosis.json").exists():
            raise FileExistsError("Scientific diagnosis already sealed.")
        result, call, errors = self._ask(
            "diagnose", _DiagnosisResponse, {
                "scientific_judgment": judgment.model_dump(mode="json"),
                "configuration": configuration,
                "execution_trace": execution_trace,
            },
            "Diagnose from the sealed scientific judgments. Explain observed deficiencies and affected scientific "
            "requirements. Trace IDs are keys of the supplied execution trace. Evidence references are known requirement, "
            "claim, abstention, or reconstruction IDs. An established internal cause requires explicit trace support. "
            "Distinguish suspected causes, preserve scientific constraints, and flag authority conflicts for adjudication.",
        )
        feedback = result.feedback if result else ()
        if result is not None:
            try:
                _unique(feedback, "feedback_id")
                known_requirements = {item.requirement_id for item in case.requirements}
                known = known_requirements | {item.claim_id for item in judgment.claims} | {
                    item.abstention_id for item in judgment.abstentions
                } | {item.finding_id for item in judgment.claims if item.finding_id}
                if any(item.requirement_id not in known_requirements or not set(item.evidence_refs) <= known
                       or not set(item.trace_refs) <= execution_trace.keys() for item in feedback):
                    raise ValueError("Diagnosis cites an unknown scientific requirement, observation, or trace.")
                feedback = tuple(
                    item.model_copy(update={"cause_confidence": "suspected"})
                    if item.cause_confidence == "established" and (not item.trace_refs or not item.evidence_refs)
                    else item for item in feedback
                )
            except ValueError as exc:
                errors = (str(exc),)
        return _save_seal(
            SealedDiagnosis, directory, "diagnosis.json", **base, call=call, state="failed" if errors else "completed",
            errors=errors, submission_digest=submission.digest, judgment_digest=judgment.digest,
            feedback=feedback if not errors else (),
        )


def _field_agrees(field: ReviewField, claim: ReviewClaim, finding: ReconstructionFinding | None,
                  alignments: ScientificAlignments, agreement: bool | None) -> bool:
    if finding is None:
        return False
    if field == "scope" and (not _scope(claim) or not _scope(finding)):
        return False
    alignment = getattr(alignments, field)
    if alignment in {"match", "mismatch"}:
        return alignment == "match"
    if field == "unit":
        return agreement is True
    if field == "qualifier":
        return _project_value(claim)[1] == _project_value(finding)[1]
    if field == "scope":
        return _scope(claim) == _scope(finding)
    source = getattr(finding, field)
    return source is not None and _normalized(getattr(claim, field)) == _normalized(source)


def _checked_alignments(
    alignments: ScientificAlignments, claim: ReviewClaim, finding: ReconstructionFinding | None,
    requirement: ReviewRequirement, scoped_count: bool, *, orthogonal: bool,
) -> ScientificAlignments:
    changes: dict[str, Alignment] = {}
    counted_unit = claim.unit or claim.counted_unit
    if orthogonal:
        present = {"entity": claim.entity, "unit": counted_unit, "time": claim.time,
                   "geography": claim.geography, "scope": _scope(claim)}
        changes.update({
            field: "unknown" for field, value in present.items()
            if not value and getattr(alignments, field) in {"match", "mismatch"}
        })
        actual = _normalized(claim.entity)
        expected = _normalized(finding.entity if finding else None) or _normalized(requirement.entity)
        if actual and expected and alignments.entity == "unknown":
            changes["entity"] = "match" if actual == expected else "mismatch"
    if finding is None:
        return alignments.model_copy(update=changes)
    if _scope(claim) and _scope(claim) == _scope(finding):
        changes["scope"] = "match"
    if scoped_count:
        changes["unit"] = "match"
    elif claim.counted_unit and finding.counted_unit and not _same_counted_object(claim.counted_unit, finding.counted_unit):
        pairs = ({_normalized(left), _normalized(right)} for left, right in requirement.unit_equivalences)
        if {_normalized(claim.counted_unit), _normalized(finding.counted_unit)} not in pairs:
            changes["unit"] = "mismatch"
    claim_qualifier, source_qualifier = _project_value(claim)[1], _project_value(finding)[1]
    if source_qualifier and claim_qualifier == source_qualifier:
        changes["qualifier"] = "match"
    for field in ("measurement_type", "measured_population"):
        actual, expected = _semantic_label(claim, field), _semantic_label(finding, field)
        if actual and expected:
            if actual == expected:
                changes[field] = "match"
            elif getattr(alignments, field) != "match":
                changes[field] = "mismatch"
    return alignments.model_copy(update=changes)


def _checked_claim(
    comparison: _ClaimComparison, claim: ReviewClaim, requirement: ReviewRequirement,
    finding: ReconstructionFinding | None, evidence: dict[str, ReviewEvidence],
    formula: ReviewDerivation | None, *, orthogonal: bool = False,
) -> ClaimJudgment:
    scientific_fields = requirement.scientific_fields if requirement.scientific_fields is not None else requirement.required_fields
    fields = tuple(dict.fromkeys((*requirement.required_fields, *scientific_fields))) if orthogonal else requirement.required_fields
    scalar, claim_qualifier = _project_value(claim)
    source_qualifier = _project_value(finding)[1] if finding else ""
    field_values = {"scope": _scope(claim), "unit": claim.unit or claim.counted_unit,
                    "qualifier": claim.qualifier or claim_qualifier}
    missing = tuple(field for field in fields if not field_values.get(field, getattr(claim, field)))
    exact = _valid_citations(claim.evidence, evidence)
    scoped_count = finding is not None and _scoped_count_units(claim, finding, comparison.alignments)
    alignments = _checked_alignments(comparison.alignments, claim, finding, requirement, scoped_count, orthogonal=orthogonal)
    agreement = (
        _value_agrees(claim, finding, requirement.absolute_tolerance, requirement.unit_equivalences,
                      scoped_count_units=scoped_count)
        if finding is not None and finding.status in {"supported", "partial"} else None
    )
    present = tuple(
        field for field in fields
        if field not in missing and _field_agrees(field, claim, finding, alignments, agreement)
    )
    unverified = tuple(field for field in fields if field not in missing and field not in present)
    shared_lineage = bool(finding and any(
        citation.evidence_id == anchor.evidence_id
        and (citation.quote in anchor.quote or anchor.quote in citation.quote)
        for citation in claim.evidence for anchor in finding.evidence
    ))
    citation_support = exact and comparison.alignments.evidence != "mismatch" and (
        shared_lineage or comparison.alignments.evidence == "match"
    )
    qualified = source_qualifier != claim_qualifier
    incompatible_qualification = (
        qualified and source_qualifier in _QUALIFICATION_STATES and claim_qualifier in _QUALIFICATION_STATES
    )
    derived = _verified_derivation(claim.derivation, formula) if requirement.requires_derivation else None
    disposition = comparison.record_disposition
    rationale = comparison.rationale
    product_only = set(requirement.required_fields) - set(scientific_fields) if orthogonal else set()
    product_only.intersection_update({"time", "geography"})
    if requirement.requires_derivation:
        product_only.discard("time")
    context_mismatch = any(
        getattr(alignments, field) == "mismatch"
        for field in ("entity", "unit", "time", "geography", "scope", "measurement_type", "measured_population")
        if field not in product_only
    )
    reconstructed = bool(citation_support and agreement is not None and finding and finding.status in {"supported", "partial"})
    unauthorized_derivation = orthogonal and claim.derivation is not None and not requirement.requires_derivation
    incomplete = bool(missing or unverified or qualified or (finding and finding.status == "partial")
                      or (requirement.requires_derivation and derived is not True))
    bound_only = (not claim_qualifier and source_qualifier in _BOUNDS and exact and shared_lineage
                  and agreement is True and not requirement.requires_derivation and not context_mismatch)
    if orthogonal and not requirement.applies:
        disposition, rationale = "rejected", "The scientific requirement does not apply to this task."
    elif requirement.authority_conflict is not None:
        disposition, rationale = "unresolved_human_review", requirement.authority_conflict
    elif isinstance(claim.value, dict) and scalar is None:
        disposition, rationale = "unresolved_human_review", "The submitted scalar or bound representation is unverified. " + rationale
    elif bound_only:
        disposition = "partial_scientifically_useful"
        rationale = "The exact-value interpretation failed; the independently supported bound or threshold remains useful. " + rationale
    elif (not exact and bool(claim.evidence)) or agreement is False or derived is False or context_mismatch or unauthorized_derivation or incompatible_qualification or (
        comparison.alignments.evidence == "mismatch"
    ):
        disposition, rationale = "rejected", "Scientific correspondence, arithmetic, or exact source linkage failed. " + rationale
    elif orthogonal and reconstructed and incomplete:
        disposition = "partial_scientifically_useful"
        rationale = "The independently supported measurement is retained with explicit incompleteness. " + rationale
    elif orthogonal and not reconstructed:
        disposition, rationale = "unresolved_human_review", "The independent source correspondence is unverified. " + rationale
    elif disposition in _ACCEPTED:
        if not citation_support or agreement is None or finding is None or finding.status not in {"supported", "partial"}:
            disposition, rationale = "unresolved_human_review", "The independent source correspondence is unverified. " + rationale
        elif (missing or unverified or qualified or finding.status == "partial" or
              (requirement.requires_derivation and derived is not True)):
            disposition, rationale = "partial_scientifically_useful", "At least one required context, qualifier, or derivation is incomplete. " + rationale
        elif source_qualifier:
            disposition = "accepted_with_qualification"
    support = (
        "supports_partial" if bound_only and requirement.authority_conflict is None
        else "unsupported" if orthogonal and (agreement is False or context_mismatch or incompatible_qualification)
        else "supported" if citation_support and finding and finding.status in {"supported", "partial"}
        else "unsupported" if (claim.evidence and not exact) or comparison.alignments.evidence == "mismatch" else "unverifiable"
    )
    axes: _ClaimAxes = {}
    if orthogonal:
        unresolved = disposition == "unresolved_human_review"
        scientific_gaps = set(scientific_fields) & {*missing, *unverified}
        product_gaps = set(requirement.required_fields) & {*missing, *unverified}
        method_incomplete = requirement.requires_derivation and derived is not True
        axes = {
            "scientific_relevance": "not_applicable" if not requirement.applies
            else "irrelevant" if context_mismatch else "relevant" if finding else "indeterminate",
            "entity_attribution": alignments.entity,
            "method_applicability": "inapplicable" if unauthorized_derivation or not requirement.applies
            else "not_applicable" if not requirement.requires_derivation
            else "applicable" if formula and requirement.authority_conflict is None else "indeterminate",
            "scientific_completeness": "not_applicable" if not requirement.applies
            else "indeterminate" if unresolved
            else "incomplete" if (scientific_gaps or method_incomplete or qualified or bound_only or
                                  context_mismatch or (finding and finding.status == "partial")) else "complete",
            "product_completeness": "not_applicable" if not requirement.applies
            else "incomplete" if product_gaps or method_incomplete or qualified or bound_only
            else "complete",
            "release_readiness": "awaiting_independent_assessment" if unresolved
            else "eligible_for_release_review" if disposition in _ACCEPTED else "blocked",
        }
    correspondence = {
        "accepted": "match", "accepted_with_qualification": "qualified_match", "partial_scientifically_useful": "partial",
        "rejected": "mismatch", "unresolved_human_review": "unknown",
    }[disposition]
    return ClaimJudgment(
        claim_id=claim.claim_id, requirement_id=claim.requirement_id, finding_id=comparison.finding_id,
        submitted_claim=claim, independent_reconstruction=finding,
        alignments=alignments, rationale=rationale, authority_ids=comparison.authority_ids,
        scientific_correspondence=correspondence,
        measurement_correctness="correct" if agreement is True else "incorrect" if agreement is False else "unknown",
        record_disposition=disposition,
        evidence_support=support,
        required_fields_satisfied=present, required_fields_missing=missing,
        required_fields_unverified=unverified,
        derivation_validity="not_applicable" if not requirement.requires_derivation
        else "verified" if derived is True else "incorrect" if derived is False else "unverified",
        adjudication_required=disposition == "unresolved_human_review",
        **axes,
    )

"""Human-readable, machine-validated project package contract."""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from hikari.core.contracts import AgentDefinition, IDENTIFIER_PATTERN
from hikari.core.capabilities import KNOWN_CAPABILITIES
from hikari.coverage.models import CoverageObjective
from hikari.demonstrations.coverage import SCOPE_KEY, DemonstrationScope
from hikari.discovery.regional import RegionalDiscoveryPolicy
from hikari.discovery.service import SearchProbePolicy
from hikari.geocoding.assessment import LocationScope
from hikari.projects.output_design import OUTPUT_DESIGN_KEY
from hikari.resolution.models import EntityCandidate, Polygon
from hikari.transformations.formula_models import FormulaBinding, ScientificFormula, validate_formula_bindings
from hikari.transformations.models import DeclarativeRule
from hikari.validation.models import ScientificValidationPolicy
from hikari.multilingual.models import LanguageTag

INDUCTION_REVIEW_KEY = "induction_design_review"
COVERAGE_MINIMUM_FROM_FIELDS = "coverage_minimum_from_fields"


class ProjectModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class KnowledgeStatus(str, Enum):
    EXPLICITLY_PROVIDED = "explicitly_provided"
    HUMAN_CONFIRMED = "human_confirmed"
    SUPPORTED_BY_DEMONSTRATIONS = "supported_by_demonstrations"
    TENTATIVELY_INFERRED = "tentatively_inferred"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    EXPERIMENTALLY_SUPPORTED = "experimentally_supported"
    CONTRADICTED = "contradicted"
    UNRESOLVED = "unresolved"


class InducedScientificRule(ProjectModel):
    rule_id: str = Field(pattern=IDENTIFIER_PATTERN)
    assertion_id: str = Field(pattern=IDENTIFIER_PATTERN)
    consumer: Literal["declarative_rule", "validation_constraint", "scientific_formula"]
    description: str = Field(min_length=1)
    origin: str = Field(min_length=1)
    supporting_demonstration_ids: tuple[str, ...] = ()
    alternative_interpretations: tuple[str, ...] = ()
    confirmed_by: str | None = None
    confirmation_rationale: str | None = None

    @model_validator(mode="after")
    def validate_confirmation(self) -> InducedScientificRule:
        if (self.confirmed_by is None) != (self.confirmation_rationale is None):
            raise ValueError("scientific confirmation requires both actor and rationale")
        if self.confirmed_by is not None and (
            not self.confirmed_by.strip() or not (self.confirmation_rationale or "").strip()
        ):
            raise ValueError("scientific confirmation requires a nonempty actor and rationale")
        return self


class TranslationScope(str, Enum):
    ALL_TEXT_FRAGMENTS = "all_text_fragments"
    RELEVANT_FRAGMENTS = "relevant_fragments"
    MANUAL = "manual"


class UnsupportedLanguageAction(str, Enum):
    ABSTAIN = "abstain"
    REQUIRE_REVIEW = "require_review"


class LanguagePolicy(ProjectModel):
    working_language: LanguageTag
    output_language: LanguageTag | None = None
    expected_source_languages: tuple[LanguageTag, ...] = ()
    auto_detect: bool = True
    preferred_detector: str | None = None
    preferred_translation_provider: str | None = None
    allowed_routes: tuple[tuple[LanguageTag, ...], ...] = ()
    translation_scope: TranslationScope = TranslationScope.ALL_TEXT_FRAGMENTS
    max_fragments: int = Field(default=100, gt=0)
    max_characters: int = Field(default=1_000_000, gt=0)
    glossary: dict[str, str] = Field(default_factory=dict)
    protected_terms: tuple[str, ...] = ()
    preserve_original_names: bool = True
    review_on_ambiguity: bool = True
    unsupported_language_action: UnsupportedLanguageAction = (
        UnsupportedLanguageAction.REQUIRE_REVIEW
    )
    knowledge_status: KnowledgeStatus = KnowledgeStatus.EXPLICITLY_PROVIDED

    @model_validator(mode="after")
    def validate_routes(self) -> LanguagePolicy:
        output = self.output_language or self.working_language
        object.__setattr__(self, "output_language", output)
        for route in self.allowed_routes:
            if len(route) != 2:
                raise ValueError("the current translation engine supports direct routes only")
            if route[-1] != self.working_language:
                raise ValueError("translation routes must end in the working language")
        if len(set(self.expected_source_languages)) != len(
            self.expected_source_languages
        ):
            raise ValueError("expected source languages must be unique")
        if not self.auto_detect:
            raise ValueError("auto_detect=false is not yet supported by supervised execution")
        if self.translation_scope is not TranslationScope.ALL_TEXT_FRAGMENTS:
            raise ValueError(
                "the current execution engine supports all_text_fragments scope only"
            )
        if not self.preserve_original_names:
            raise ValueError("preserve_original_names=false is not yet supported")
        return self


class KnowledgeRule(ProjectModel):
    rule_id: str = Field(pattern=IDENTIFIER_PATTERN)
    category: str = Field(pattern=IDENTIFIER_PATTERN)
    statement: str = Field(min_length=1)
    status: KnowledgeStatus
    supporting_demonstration_ids: tuple[str, ...] = ()
    supersedes_rule_id: str | None = None
    notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def inferred_rules_retain_support(self) -> KnowledgeRule:
        statuses_requiring_support = {
            KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
            KnowledgeStatus.TENTATIVELY_INFERRED,
            KnowledgeStatus.CONFLICTING_EVIDENCE,
        }
        if (
            self.status in statuses_requiring_support
            and not self.supporting_demonstration_ids
        ):
            raise ValueError(f"{self.status.value} rules require demonstration support")
        return self


class UnresolvedKnowledge(ProjectModel):
    issue_id: str = Field(pattern=IDENTIFIER_PATTERN)
    question: str = Field(min_length=1)
    competing_hypotheses: tuple[str, ...] = Field(min_length=1)
    requested_evidence: str | None = None


class TaskVariable(ProjectModel):
    variable_id: str = Field(pattern=IDENTIFIER_PATTERN)
    input_path: str = Field(min_length=1)
    description: str = Field(min_length=1)
    data_type: str = Field(min_length=1)
    observed_values: tuple[Any, ...] = ()
    required: bool = True


class ConditionalRequirement(ProjectModel):
    requirement_id: str = Field(pattern=IDENTIFIER_PATTERN)
    condition: dict[str, Any]
    requirement: str = Field(min_length=1)
    status: KnowledgeStatus
    supporting_demonstration_ids: tuple[str, ...] = ()
    executable_rule_id: str | None = None

    @model_validator(mode="after")
    def induced_condition_has_support(self) -> ConditionalRequirement:
        if self.status in {
            KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
            KnowledgeStatus.TENTATIVELY_INFERRED,
        } and not self.supporting_demonstration_ids:
            raise ValueError("induced conditional requirement needs demonstration support")
        return self


class CapabilityGap(ProjectModel):
    capability_id: str = Field(pattern=IDENTIFIER_PATTERN)
    requirement: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    known_capability: bool


class LocationResolutionPolicy(ProjectModel):
    query_attribute: str = Field(min_length=1)
    scope: LocationScope
    max_lookups: int = Field(default=1, ge=1, le=10)


class TaskCompletionRule(ProjectModel):
    """Evidence fields that complete one entity for a demonstrated task binding."""

    case_values: tuple[str, ...] = Field(default=(), max_length=2)
    required_fields: tuple[str, ...] = Field(default=(), max_length=24)
    any_of: tuple[tuple[str, ...], ...] = Field(default=(), max_length=12)

    @model_validator(mode="after")
    def validate_fields(self) -> TaskCompletionRule:
        if not (self.required_fields or self.any_of) or any(
            not group or len(group) > 24 or len(set(group)) != len(group) or any(not name.strip() for name in group)
            for group in (self.any_of + ((self.required_fields,) if self.required_fields else ()))
        ):
            raise ValueError("Completion rules need nonempty sets of distinct scientific fields.")
        if len({frozenset(group) for group in self.any_of}) != len(self.any_of):
            raise ValueError("Alternative evidence sets must be distinct.")
        return self

    def apply(self, objective: CoverageObjective, *, derive_minimum: bool = False) -> CoverageObjective:
        minimum = objective.minimum_supported_observations
        if derive_minimum and minimum:
            minimum = min(len(set(self.required_fields).union(group)) for group in self.any_of or ((),))
        return objective.model_copy(update={
            "required_attributes": self.required_fields, "entity_evidence_alternatives": self.any_of,
            "minimum_supported_observations": minimum,
        })


class CompleteRowCollectionPolicy(ProjectModel):
    """Reviewed discovery limits for runs that fill required fields per entity."""

    max_rounds: int = Field(ge=2, le=4, strict=True)
    max_requests: int = Field(ge=4, le=10, strict=True)
    completion_rules: tuple[TaskCompletionRule, ...] = Field(default=(), max_length=24)

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler):
        payload = handler(self)
        if not self.completion_rules:
            payload.pop("completion_rules", None)
        return payload


class ProjectPackage(ProjectModel):
    """Externalized scientific knowledge consumed by the generalized runtime."""

    contract_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    package_version: str = Field(pattern=r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
    project_id: str = Field(pattern=IDENTIFIER_PATTERN)
    name: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    required_capabilities: tuple[str, ...] = Field(min_length=1)
    ontology: dict[str, Any]
    output_schema: dict[str, Any]
    knowledge_rules: tuple[KnowledgeRule, ...] = ()
    agents: tuple[AgentDefinition, ...] = Field(min_length=1)
    workflow: dict[str, Any] = Field(default_factory=dict)
    unresolved: tuple[UnresolvedKnowledge, ...] = ()
    demonstration_ids: tuple[str, ...] = ()
    project_invariants: tuple[str, ...] = ()
    task_variables: tuple[TaskVariable, ...] = ()
    conditional_requirements: tuple[ConditionalRequirement, ...] = ()
    knowledge_ledger_refs: tuple[str, ...] = ()
    capability_gaps: tuple[CapabilityGap, ...] = ()
    declarative_rules: tuple[DeclarativeRule, ...] = ()
    scientific_formulas: tuple[ScientificFormula, ...] = ()
    formula_bindings: tuple[FormulaBinding, ...] = ()
    induced_scientific_rules: tuple[InducedScientificRule, ...] = ()
    validation_policy: ScientificValidationPolicy | None = None
    coverage_objective: CoverageObjective | None = None
    entity_resolution_candidates: tuple[EntityCandidate, ...] = ()
    spatial_regions: tuple[Polygon, ...] = ()
    language_policy: LanguagePolicy | None = None
    location_resolution_policy: LocationResolutionPolicy | None = None
    search_probe_policy: SearchProbePolicy | None = None
    regional_discovery_policy: RegionalDiscoveryPolicy | None = None
    collection_policy: CompleteRowCollectionPolicy | None = None
    extensions: dict[str, Any] = Field(default_factory=dict)

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler):
        payload = handler(self)
        for field in ("scientific_formulas", "formula_bindings"):
            if not payload.get(field):
                payload.pop(field, None)
        return payload

    @property
    def has_provisional_induced_rules(self) -> bool:
        confirmed = {item.rule_id for item in self.induced_scientific_rules
                     if item.consumer == "scientific_formula" and item.confirmed_by is not None}
        return any(item.confirmed_by is None for item in self.induced_scientific_rules) or any(
            item.rule_id not in confirmed for item in self.formula_bindings
        )

    def ordered_formula_bindings(self) -> tuple[tuple[ScientificFormula, FormulaBinding], ...]:
        return validate_formula_bindings(
            self.scientific_formulas, self.formula_bindings,
            observation_attributes=set(self.output_schema.get("properties", {})),
        )

    def applicable_scientific_formulas(self, parameters: dict[str, Any]) -> tuple[ScientificFormula, ...]:
        properties = self.output_schema.get("properties", {})
        return tuple(formula for formula in self.scientific_formulas
                     if formula.output.attribute_id in properties and formula.applies(parameters))

    def coverage_for_task(self, parameters: dict[str, Any]) -> CoverageObjective | None:
        objective = self.coverage_objective
        if objective is None:
            return None
        rules = self.collection_policy.completion_rules if self.collection_policy else ()
        if rules:
            derive_minimum = self.extensions.get("initialization", {}).get(COVERAGE_MINIMUM_FROM_FIELDS) is True
            if not rules[0].case_values:
                rule = rules[0]
            else:
                scope = DemonstrationScope.model_validate(self.extensions[SCOPE_KEY])
                values = tuple(parameters.get(field) for field in scope.fields)
                rule = next((item for item in rules if item.case_values == values), None)
                if rule is None:
                    raise ValueError("Select a demonstrated task case with a reviewed completion rule.")
            objective = rule.apply(objective, derive_minimum=derive_minimum)
        required_outputs = tuple(formula.output.attribute_id for formula in self.applicable_scientific_formulas(parameters))
        if required_outputs:
            return objective.model_copy(update={
                "required_attributes": tuple(dict.fromkeys((*objective.required_attributes, *required_outputs))),
            })
        return objective

    @model_validator(mode="after")
    def validate_contract(self) -> ProjectPackage:
        invalid_capabilities = [
            capability
            for capability in self.required_capabilities
            if re.fullmatch(IDENTIFIER_PATTERN, capability) is None
        ]
        if invalid_capabilities:
            raise ValueError(f"invalid capabilities: {invalid_capabilities}")
        unknown_vocabulary = set(self.required_capabilities) - KNOWN_CAPABILITIES
        if unknown_vocabulary:
            raise ValueError(
                f"unknown capability vocabulary: {sorted(unknown_vocabulary)}"
            )
        if self.language_policy is not None:
            language_capabilities = {"language_identification", "evidence_translation"}
            missing_language_capabilities = language_capabilities - set(
                self.required_capabilities
            )
            if missing_language_capabilities:
                raise ValueError(
                    "language policy requires capabilities: "
                    + ", ".join(sorted(missing_language_capabilities))
                )
        declared = set(self.required_capabilities)
        if self.collection_policy is not None and (
            not {"information_discovery", "information_acquisition", "coverage_assessment"} <= declared
            or self.coverage_objective is None
            or not (self.coverage_objective.required_attributes or self.coverage_objective.entity_evidence_alternatives
                    or self.collection_policy.completion_rules)
        ):
            raise ValueError("Complete-row collection requires discovery, acquisition and required coverage fields.")
        if self.collection_policy is not None and self.collection_policy.completion_rules:
            rules = self.collection_policy.completion_rules
            values = {rule.case_values for rule in rules}
            if values != {()} or len(rules) != 1:
                scope_data = self.extensions.get(SCOPE_KEY)
                if not scope_data:
                    raise ValueError("Case completion rules require a demonstrated task scope.")
                scope = DemonstrationScope.model_validate(scope_data)
                if values != {case.values for case in scope.cases} or len(values) != len(rules):
                    raise ValueError("Supply exactly one completion rule for each demonstrated task case.")
            fields = set(self.output_schema.get("properties", {}))
            confirmed = self.extensions.get(OUTPUT_DESIGN_KEY, {}).get("fields", [])
            mandatory = {field["name"] for field in confirmed if field.get("required") is True}
            optional = {field["name"] for field in confirmed if field.get("required") is False}
            for rule in rules:
                used = set(rule.required_fields).union(*rule.any_of)
                if used - fields or used & optional or not mandatory <= set(rule.required_fields):
                    raise ValueError("Completion rules must use declared fields and preserve confirmed required and optional fields.")
        if self.location_resolution_policy is not None and not {
            "geocoding", "evidence_extraction", "scientific_validation"
        } <= declared:
            raise ValueError(
                "location resolution policy requires geocoding, evidence extraction, "
                "and scientific validation"
            )
        if self.search_probe_policy is not None and not {
            "information_discovery", "information_acquisition"
        } <= declared:
            raise ValueError("search probe policy requires discovery and acquisition")
        if self.regional_discovery_policy is not None:
            if not {"information_discovery", "information_acquisition"} <= declared:
                raise ValueError("Regional discovery research requires discovery and acquisition.")
            binding = self.regional_discovery_policy.task_parameter
            if binding and not any(item.input_path == binding and item.required
                                   and item.data_type.casefold() in {"str", "string"} for item in self.task_variables):
                raise ValueError(f"Regional discovery requires {binding} as a required string task parameter.")
            if self.coverage_objective and self.coverage_objective.required_geographic_units:
                allowed_places = {item.casefold() for item in self.coverage_objective.required_geographic_units}
                if any(item.place.casefold() not in allowed_places for item in self.regional_discovery_policy.profiles):
                    raise ValueError("A regional search profile falls outside the approved scientific coverage scope.")
        if (
            self.validation_policy is not None
            and self.validation_policy.quote_requirements
            and "scientific_validation" not in declared
        ):
            raise ValueError("quote requirements require scientific validation")
        for agent in self.agents:
            unknown = set(agent.capabilities) - declared
            if unknown:
                raise ValueError(
                    f"agent {agent.agent_id} uses undeclared capabilities: {sorted(unknown)}"
                )
        try:
            Draft202012Validator.check_schema(self.output_schema)
        except SchemaError as exc:
            raise ValueError(f"invalid output schema: {exc.message}") from exc
        rule_ids = [rule.rule_id for rule in self.knowledge_rules]
        if len(rule_ids) != len(set(rule_ids)):
            raise ValueError("knowledge rule identifiers must be unique")
        executable_rule_ids = [rule.rule_id for rule in self.declarative_rules]
        if len(executable_rule_ids) != len(set(executable_rule_ids)):
            raise ValueError("declarative rule identifiers must be unique")
        self.ordered_formula_bindings()
        formula_rule_ids = {item.rule_id for item in self.formula_bindings}
        if formula_rule_ids and not {"evidence_synthesis", "deterministic_transformation"} & declared:
            raise ValueError("scientific formula bindings require scheduled deterministic calculation")
        if formula_rule_ids.intersection(executable_rule_ids):
            raise ValueError("scientific formula bindings and declarative rules cannot share identifiers")
        constraints = {
            item.constraint_id: item for item in self.validation_policy.constraints
        } if self.validation_policy else {}
        bindings = [(item.consumer, item.rule_id) for item in self.induced_scientific_rules]
        if len(set(bindings)) != len(bindings):
            raise ValueError("induced scientific rule bindings must be unique")
        for record in self.induced_scientific_rules:
            if record.assertion_id not in rule_ids or record.assertion_id not in self.knowledge_ledger_refs:
                raise ValueError(f"induced scientific rule {record.rule_id} requires its ledger reference")
            if record.consumer == "validation_constraint":
                constraint = constraints.get(record.rule_id)
                if constraint is None or "scientific_validation" not in declared:
                    raise ValueError(f"induced constraint {record.rule_id} has no validation consumer")
                if (constraint.status.value == "authoritative") != (record.confirmed_by is not None):
                    raise ValueError(f"induced constraint {record.rule_id} has inconsistent authority")
            elif record.consumer == "scientific_formula":
                if record.rule_id not in formula_rule_ids:
                    raise ValueError(f"induced scientific formula {record.rule_id} has no binding")
            elif record.rule_id not in executable_rule_ids or not {
                "evidence_synthesis", "deterministic_transformation"
            } & declared:
                raise ValueError(f"induced rule {record.rule_id} has no declarative consumer")
        if (
            self.coverage_objective is not None
            and self.coverage_objective.spatial_policy is None
            and "coverage_assessment" not in self.required_capabilities
        ):
            raise ValueError(
                "a coverage objective requires the coverage_assessment capability"
            )
        if (
            self.coverage_objective is not None
            and self.coverage_objective.spatial_policy is not None
        ):
            required_spatial_capabilities = {
                "coverage_assessment",
                "spatial_coverage_planning",
            }
            missing = required_spatial_capabilities - declared
            if missing:
                raise ValueError(
                    "a spatial policy requires capabilities: "
                    + ", ".join(sorted(missing))
                )
        if self.entity_resolution_candidates and "entity_resolution" not in declared:
            raise ValueError(
                "entity resolution candidates require the entity_resolution capability"
            )
        candidate_ids = [
            item.entity.entity_id for item in self.entity_resolution_candidates
        ]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("candidate entity identifiers must be unique")
        if self.spatial_regions and "spatial_resolution" not in declared:
            raise ValueError("spatial regions require the spatial_resolution capability")
        return self

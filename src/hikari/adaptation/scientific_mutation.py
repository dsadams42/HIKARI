"""Apply a bounded, provisional scientific change to an exact project package."""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Annotated, Literal, TypedDict, assert_never

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

from hikari.adaptation.ledger import (
    KnowledgeAssertion,
    KnowledgeLedger,
    KnowledgeOrigin,
    KnowledgeRevision,
)
from hikari.adaptation.scientific_refinement import preserve_scientific_safeguards
from hikari.compiler.conditions import task_type_name
from hikari.core.contracts import IDENTIFIER_PATTERN, AgentDefinition
from hikari.projects.loader import (
    package_content_digest,
    package_digest,
    package_document,
)
from hikari.projects.models import (
    INDUCTION_REVIEW_KEY,
    KnowledgeRule,
    KnowledgeStatus,
    ProjectPackage,
)
from hikari.transformations.formula_models import TASK_SOURCES, ArgumentId, TaskPath
from hikari.validation.models import QuoteRequirement, ScientificValidationPolicy

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Identifier = Annotated[str, Field(pattern=IDENTIFIER_PATTERN, max_length=128)]
Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
Reference = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]

_PROVISIONAL = frozenset(
    {KnowledgeStatus.TENTATIVELY_INFERRED, KnowledgeStatus.UNRESOLVED}
)
_METADATA = frozenset(
    {
        "contract_version",
        "name",
        "package_version",
        "knowledge_ledger_refs",
        "project_id",
    }
)


class _MutationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AddExtractionGuidance(_MutationModel):
    kind: Literal["add_extraction_guidance"]
    agent_id: Identifier
    guidance: Text


class AddProvisionalKnowledge(_MutationModel):
    kind: Literal["add_provisional_knowledge"]
    category: Identifier
    statement: Text


class ReviseProvisionalKnowledge(_MutationModel):
    kind: Literal["revise_provisional_knowledge"]
    rule_id: Identifier
    statement: Text


class ReviseProvisionalTaskArgument(_MutationModel):
    kind: Literal["revise_provisional_task_argument"]
    formula_rule_id: Identifier
    argument_id: ArgumentId
    selector: TaskPath


class RequireLiteralSourceQuote(_MutationModel):
    kind: Literal["require_literal_source_quote"]
    attribute_id: Reference


MutationOperation = (
    AddExtractionGuidance
    | AddProvisionalKnowledge
    | ReviseProvisionalKnowledge
    | ReviseProvisionalTaskArgument
    | RequireLiteralSourceQuote
)


class _MutationContent(_MutationModel):
    scientific_hypothesis: Text
    operation: MutationOperation
    expected_scientific_behavior: Text
    constraints_to_preserve: tuple[Text, ...] = Field(max_length=12)
    limitations: tuple[Text, ...] = Field(max_length=12)


class ScientificMutationDraft(_MutationContent):
    """Model-authored scientific content, before binding runtime-owned metadata."""

    feedback_choice: Reference | None = None


class ScientificMutationProposal(_MutationContent):
    """Reproducible, fully bound mutation accepted by the deterministic applier."""

    parent_digest: Digest
    addressed_feedback_ids: tuple[Reference, ...] = Field(max_length=20)

    @model_validator(mode="after")
    def unique_feedback_references(self) -> ScientificMutationProposal:
        if len(set(self.addressed_feedback_ids)) != len(self.addressed_feedback_ids):
            raise ValueError("addressed feedback IDs must be distinct")
        return self


class PackageSectionChange(_MutationModel):
    field: str
    before: JsonValue
    after: JsonValue


class ScientificMutationReceipt(_MutationModel):
    mutation_id: Identifier
    parent_digest: Digest
    candidate_digest: Digest
    scientific_configuration_digest: Digest
    knowledge_ledger: KnowledgeLedger
    diff: tuple[PackageSectionChange, ...]


class ScientificMutationApplication(_MutationModel):
    package: ProjectPackage
    receipt: ScientificMutationReceipt


class _TaskArgumentAlternative(TypedDict):
    formula_rule_id: str
    argument_id: str
    source: str
    current_selector: str | None
    allowed_selectors: list[str]


class MutationContext(TypedDict):
    parent_digest: str
    registry: dict[str, dict[str, str]]
    extraction_agents: list[dict[str, str]]
    provisional_knowledge: list[dict[str, str]]
    provisional_task_arguments: list[_TaskArgumentAlternative]
    literal_quote_attributes: list[str]


_MUTATION_REGISTRY: dict[str, dict[str, str]] = {
    "add_extraction_guidance": {
        "component": "P",
        "target": "extraction agent by agent_id",
        "conditions": "Append distinct evidence-extraction guidance. Preserve all existing instructions and permissions.",
    },
    "add_provisional_knowledge": {
        "component": "K",
        "target": "new knowledge rule in a category",
        "conditions": "Add unresolved, non-authoritative knowledge with no claimed demonstration support.",
    },
    "revise_provisional_knowledge": {
        "component": "K",
        "target": "provisional knowledge rule by rule_id",
        "conditions": "Revise an unresolved or tentative rule. The new statement starts with unresolved support.",
    },
    "revise_provisional_task_argument": {
        "component": "R",
        "target": "provisional formula by formula_rule_id and argument_id",
        "conditions": "Switch to an already declared numeric task path authorized by the same formula argument and source.",
    },
    "require_literal_source_quote": {
        "component": "V",
        "target": "non-computed scientific output by attribute_id",
        "conditions": "Require a literal supporting quote. Preserve all existing constraints.",
    },
}


def scientific_configuration_digest(package: ProjectPackage) -> str:
    """Hash scientific configuration separately from package version and provenance."""
    content = package_document(package)
    for field in _METADATA:
        content.pop(field, None)
    content["extensions"].pop(INDUCTION_REVIEW_KEY, None)
    for rule in content["knowledge_rules"]:
        rule.pop("notes", None)
        rule.pop("supersedes_rule_id", None)
    for origin in content.get("induced_scientific_rules", ()):
        for field in (
            "assertion_id",
            "description",
            "origin",
            "alternative_interpretations",
            "confirmation_rationale",
        ):
            origin.pop(field, None)
    if content["validation_policy"]:
        content["validation_policy"].pop("version", None)
    return package_content_digest(content)


def _extraction_agents(
    package: ProjectPackage, available: Collection[str]
) -> tuple[AgentDefinition, ...]:
    capability = "evidence_extraction"
    if capability not in available or capability not in package.required_capabilities:
        return ()
    return tuple(agent for agent in package.agents if capability in agent.capabilities)


def _provisional_rules(package: ProjectPackage) -> tuple[KnowledgeRule, ...]:
    protected = {
        rule.assertion_id
        for rule in package.induced_scientific_rules
        if rule.confirmed_by is not None
    }
    return tuple(
        rule
        for rule in package.knowledge_rules
        if rule.status in _PROVISIONAL and rule.rule_id not in protected
    )


def _task_argument_alternatives(
    package: ProjectPackage,
) -> list[_TaskArgumentAlternative]:
    by_id = {
        rule.rule_id: rule
        for rule in package.induced_scientific_rules
        if rule.consumer == "scientific_formula"
    }
    numeric = {
        variable.input_path
        for variable in package.task_variables
        if task_type_name(variable.data_type) in {"integer", "number"}
    }
    result: list[_TaskArgumentAlternative] = []
    for formula, binding in package.ordered_formula_bindings():
        origin = by_id.get(binding.rule_id)
        if origin is None or origin.confirmed_by is not None:
            continue
        arguments = {argument.argument_id: argument for argument in formula.arguments}
        for choice in binding.arguments:
            if choice.source not in TASK_SOURCES:
                continue
            argument = arguments[choice.argument_id]
            options = sorted(
                numeric.intersection(argument.allowed_task_paths) - {choice.selector}
            )
            if options:
                result.append(
                    {
                        "formula_rule_id": binding.rule_id,
                        "argument_id": choice.argument_id,
                        "source": choice.source.value,
                        "current_selector": choice.selector,
                        "allowed_selectors": options,
                    }
                )
    return result


def _literal_quote_attributes(
    package: ProjectPackage, available: Collection[str]
) -> tuple[str, ...]:
    prerequisites = {"scientific_validation", "evidence_extraction"}
    if not prerequisites <= set(available) or not prerequisites <= set(
        package.required_capabilities
    ):
        return ()
    computed = {formula.output.attribute_id for formula in package.scientific_formulas}
    computed.update(rule.output_attribute_id for rule in package.declarative_rules)
    if package.validation_policy is not None:
        computed.update(
            item.attribute_id
            for item in package.validation_policy.quote_requirements
            if item.require_literal_value
        )
    return tuple(sorted(set(package.output_schema.get("properties", {})) - computed))


def mutation_context(
    package: ProjectPackage, *, available_capabilities: Collection[str]
) -> MutationContext:
    """Describe current permitted targets without sending the entire package."""
    return {
        "parent_digest": package_digest(package),
        "registry": {key: dict(value) for key, value in _MUTATION_REGISTRY.items()},
        "extraction_agents": [
            {"agent_id": agent.agent_id, "instructions": agent.instructions}
            for agent in _extraction_agents(package, available_capabilities)
        ],
        "provisional_knowledge": [
            {
                "rule_id": rule.rule_id,
                "category": rule.category,
                "statement": rule.statement,
                "status": rule.status.value,
            }
            for rule in _provisional_rules(package)
        ],
        "provisional_task_arguments": _task_argument_alternatives(package),
        "literal_quote_attributes": list(
            _literal_quote_attributes(package, available_capabilities)
        ),
    }


def _next_version(version: str, mutation_id: str) -> str:
    major, minor, patch = (
        int(part) for part in re.split(r"[+-]", version, maxsplit=1)[0].split(".")
    )
    return f"{major}.{minor}.{patch + 1}-{mutation_id}"


def _normalized(text: str) -> str:
    return " ".join(text.split()).casefold()


def _append_guidance(
    parent: ProjectPackage, operation: AddExtractionGuidance, available: Collection[str]
) -> dict[str, object]:
    agents = {agent.agent_id: agent for agent in _extraction_agents(parent, available)}
    agent = agents.get(operation.agent_id)
    if agent is None:
        raise ValueError("target must be an available extraction agent")
    if _normalized(operation.guidance) in _normalized(agent.instructions):
        raise ValueError("this guidance is already present")
    revised = agent.model_copy(
        update={
            "instructions": (
                f"{agent.instructions}\n\nProvisional scientific extraction guidance "
                f"within existing project requirements: {operation.guidance}"
            ),
        }
    )
    return {
        "agents": tuple(revised if item is agent else item for item in parent.agents)
    }


def _add_knowledge(
    parent: ProjectPackage, operation: AddProvisionalKnowledge
) -> dict[str, object]:
    if any(
        _normalized(rule.statement) == _normalized(operation.statement)
        for rule in parent.knowledge_rules
    ):
        raise ValueError("this knowledge statement is already present")
    identity = package_content_digest(
        {"category": operation.category, "statement": _normalized(operation.statement)}
    )
    rule = KnowledgeRule(
        rule_id=f"provisional-{identity[:24]}",
        category=operation.category,
        statement=operation.statement,
        status=KnowledgeStatus.UNRESOLVED,
    )
    return {"knowledge_rules": (*parent.knowledge_rules, rule)}


def _revise_knowledge(
    parent: ProjectPackage, operation: ReviseProvisionalKnowledge
) -> dict[str, object]:
    rule = next(
        (
            rule
            for rule in _provisional_rules(parent)
            if rule.rule_id == operation.rule_id
        ),
        None,
    )
    if rule is None:
        raise ValueError("target knowledge rule must be provisional")
    if any(
        _normalized(item.statement) == _normalized(operation.statement)
        for item in parent.knowledge_rules
    ):
        raise ValueError("this knowledge statement is already present")
    revised = rule.model_copy(
        update={
            "statement": operation.statement,
            "status": KnowledgeStatus.UNRESOLVED,
            "supporting_demonstration_ids": (),
        }
    )
    return {
        "knowledge_rules": tuple(
            revised if item is rule else item for item in parent.knowledge_rules
        )
    }


def _revise_task_argument(
    parent: ProjectPackage, operation: ReviseProvisionalTaskArgument
) -> dict[str, object]:
    target = next(
        (
            item
            for item in _task_argument_alternatives(parent)
            if item["formula_rule_id"] == operation.formula_rule_id
            and item["argument_id"] == operation.argument_id
        ),
        None,
    )
    if target is None:
        raise ValueError(
            "target must be a provisional formula argument with an authorized task path alternative"
        )
    selectors = target["allowed_selectors"]
    if operation.selector not in selectors:
        raise ValueError(
            "the selector must be a distinct authorized task path for the same argument and source"
        )
    binding = next(
        item
        for item in parent.formula_bindings
        if item.rule_id == operation.formula_rule_id
    )
    revised = binding.model_copy(
        update={
            "arguments": tuple(
                argument.model_copy(update={"selector": operation.selector})
                if argument.argument_id == operation.argument_id
                else argument
                for argument in binding.arguments
            )
        }
    )
    return {
        "formula_bindings": tuple(
            revised if item is binding else item for item in parent.formula_bindings
        )
    }


def _require_literal_quote(
    parent: ProjectPackage,
    operation: RequireLiteralSourceQuote,
    available: Collection[str],
) -> dict[str, object]:
    if operation.attribute_id not in _literal_quote_attributes(parent, available):
        raise ValueError(
            "a literal quote can be required only for an eligible source-backed measurement"
        )
    policy = parent.validation_policy or ScientificValidationPolicy(
        policy_id="default-validation", version="1.0.0"
    )
    quote = QuoteRequirement(
        attribute_id=operation.attribute_id, require_literal_value=True
    )
    requirements = tuple(
        item
        for item in policy.quote_requirements
        if item.attribute_id != quote.attribute_id
    )
    return {
        "validation_policy": policy.model_copy(
            update={"quote_requirements": (*requirements, quote)}
        )
    }


def apply_scientific_mutation_with_receipt(
    parent: ProjectPackage,
    proposal: ScientificMutationProposal,
    *,
    available_capabilities: Collection[str],
    parent_ledger: KnowledgeLedger | None = None,
) -> ScientificMutationApplication:
    """Apply one typed mutation without modifying the parent, with a ledger and section-level diff."""
    parent_digest = package_digest(parent)
    if parent_digest != proposal.parent_digest:
        raise ValueError(
            "scientific mutation parent digest does not match the selected package"
        )
    if parent_ledger is not None and parent_ledger.project_id != parent.project_id:
        raise ValueError(
            "scientific mutation ledger does not belong to the parent project"
        )

    operation = proposal.operation
    match operation:
        case AddExtractionGuidance():
            update = _append_guidance(parent, operation, available_capabilities)
        case AddProvisionalKnowledge():
            update = _add_knowledge(parent, operation)
        case ReviseProvisionalKnowledge():
            update = _revise_knowledge(parent, operation)
        case ReviseProvisionalTaskArgument():
            update = _revise_task_argument(parent, operation)
        case RequireLiteralSourceQuote():
            update = _require_literal_quote(parent, operation, available_capabilities)
        case _:
            assert_never(operation)

    payload = proposal.model_dump(mode="json")
    mutation_id = f"mutation-{package_content_digest(payload)[:24]}"
    version = _next_version(parent.package_version, mutation_id)
    candidate = ProjectPackage.model_validate(
        {
            **parent.model_dump(mode="python"),
            **update,
            "package_version": version,
            "knowledge_ledger_refs": (*parent.knowledge_ledger_refs, mutation_id),
        }
    )
    after_science = scientific_configuration_digest(candidate)
    if after_science == scientific_configuration_digest(parent):
        raise ValueError("no persistent scientific configuration component changed")
    preserve_scientific_safeguards(parent, candidate)

    assertion = KnowledgeAssertion(
        assertion_id=mutation_id,
        description=proposal.scientific_hypothesis,
        category="scientific-mutation",
        scope={
            "parent_digest": parent_digest,
            "candidate_digest": package_digest(candidate),
            "scientific_configuration_digest": after_science,
            "addressed_feedback_ids": list(proposal.addressed_feedback_ids),
            "operation": payload["operation"],
            "expected_scientific_behavior": proposal.expected_scientific_behavior,
            "constraints_to_preserve": list(proposal.constraints_to_preserve),
            "limitations": list(proposal.limitations),
        },
        origin=KnowledgeOrigin.EXPERIMENTAL_REFINEMENT,
        status=KnowledgeStatus.UNRESOLVED,
        revision_history=(
            KnowledgeRevision(
                revision=1,
                description=proposal.expected_scientific_behavior,
                status=KnowledgeStatus.UNRESOLVED,
                project_package_version=version,
            ),
        ),
        project_package_versions=(version,),
    )
    before, after = package_document(parent), package_document(candidate)
    ledger = parent_ledger or KnowledgeLedger(
        project_id=parent.project_id, assertions=()
    )
    receipt = ScientificMutationReceipt(
        mutation_id=mutation_id,
        parent_digest=parent_digest,
        candidate_digest=package_digest(candidate),
        scientific_configuration_digest=after_science,
        knowledge_ledger=KnowledgeLedger(
            ledger_version=ledger.ledger_version,
            project_id=ledger.project_id,
            assertions=(*ledger.assertions, assertion),
        ),
        diff=tuple(
            PackageSectionChange(
                field=field, before=before.get(field), after=after.get(field)
            )
            for field in sorted(before.keys() | after.keys())
            if before.get(field) != after.get(field)
        ),
    )
    return ScientificMutationApplication(package=candidate, receipt=receipt)


def apply_scientific_mutation(
    parent: ProjectPackage,
    proposal: ScientificMutationProposal,
    *,
    available_capabilities: Collection[str],
) -> ProjectPackage:
    """Produce a validated candidate eligible for subsequent compilation and development evaluation."""
    return apply_scientific_mutation_with_receipt(
        parent,
        proposal,
        available_capabilities=available_capabilities,
    ).package

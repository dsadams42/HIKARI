from __future__ import annotations

import pytest

from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.conditions import ConditionEvaluationError, evaluate_condition
from hikari.compiler.models import (
    ExecutionApproval,
    ScientificTask,
)
from hikari.coverage.models import (
    CoverageObjective,
    SpatialCoveragePolicy,
    SpatialPolicyStatus,
)
from hikari.core.capability_registry import (
    CapabilityDefinition,
    CapabilityRegistry,
    CapabilityStatus,
)
from hikari.core.contracts import AgentDefinition, ExecutionBudget
from hikari.projects.models import (
    CapabilityGap,
    ConditionalRequirement,
    KnowledgeStatus,
    ProjectPackage,
    TaskVariable,
    UnresolvedKnowledge,
    LanguagePolicy,
)
from hikari.resolution.models import Coordinate, Polygon


def test_compiler_orders_multilingual_processing_before_extraction() -> None:
    registry = _registry()
    definitions = list(registry.definitions()) + [
        CapabilityDefinition(
            capability_id="language_identification",
            purpose="Identify languages.",
            supported_operations=("identify",),
            status=CapabilityStatus.IMPLEMENTED,
        ),
        CapabilityDefinition(
            capability_id="evidence_translation",
            purpose="Translate evidence.",
            supported_operations=("translate",),
            status=CapabilityStatus.IMPLEMENTED,
        ),
    ]
    package = _package().model_copy(
        update={
            "required_capabilities": (
                "language_identification",
                "evidence_translation",
                "evidence_extraction",
                "scientific_validation",
            ),
            "language_policy": LanguagePolicy(
                working_language="en",
                expected_source_languages=("es", "ru"),
                allowed_routes=(("es", "en"), ("ru", "en")),
            ),
            "agents": (
                _package().agents[0].model_copy(
                    update={
                        "capabilities": (
                            "language_identification",
                            "evidence_translation",
                            "evidence_extraction",
                        )
                    }
                ),
            ),
            "workflow": {
                "steps": [
                    "language_identification",
                    "evidence_translation",
                    "evidence_extraction",
                    "scientific_validation",
                    "human_review",
                ]
            },
        }
    )
    result = ProjectExecutionCompiler(CapabilityRegistry(definitions)).compile(
        package,
        _task(),
        approval=ExecutionApproval.EXPERIMENTAL,
    )
    assert result.workflow is not None
    capabilities = [item.capability_id for item in result.workflow.operations]
    assert capabilities.index("language_identification") < capabilities.index(
        "evidence_translation"
    ) < capabilities.index("evidence_extraction")
    translation = next(
        item for item in result.workflow.operations if item.capability_id == "evidence_translation"
    )
    assert translation.configuration["language_policy"]["working_language"] == "en"


def _registry(*, validation_status: CapabilityStatus = CapabilityStatus.IMPLEMENTED) -> CapabilityRegistry:
    return CapabilityRegistry(
        [
            CapabilityDefinition(
                capability_id="evidence_extraction",
                purpose="Extract supported values.",
                supported_operations=("extract",),
                status=CapabilityStatus.IMPLEMENTED,
            ),
            CapabilityDefinition(
                capability_id="scientific_validation",
                purpose="Validate evidence support.",
                supported_operations=("validate",) if validation_status is CapabilityStatus.IMPLEMENTED else (),
                status=validation_status,
            ),
            CapabilityDefinition(
                capability_id="coverage_assessment",
                purpose="Assess collection coverage and identify gaps.",
                supported_operations=("assess",),
                status=CapabilityStatus.IMPLEMENTED,
            ),
            CapabilityDefinition(
                capability_id="information_discovery",
                purpose="Discover relevant evidence.",
                supported_operations=("search",),
                status=CapabilityStatus.IMPLEMENTED,
            ),
        ]
    )


def test_compile_blocks_required_operation_recorded_only_as_a_gap():
    package = _package().model_copy(update={"capability_gaps": (CapabilityGap(
        capability_id="required-unavailable",
        requirement="A required conversion cannot be expressed.",
        reason="The runtime has no safe operation for it.",
        known_capability=False,
    ),)})
    result = ProjectExecutionCompiler(_registry()).compile(
        package, _task(), approval=ExecutionApproval.EXPERIMENTAL
    )
    assert not result.report.executable
    assert result.workflow is None
    assert [gap.capability_id for gap in result.report.capability_gaps] == ["required-unavailable"]


def test_experimental_review_cannot_be_disabled_by_package_configuration():
    package = _package(extensions={"scientific_outputs_require_human_approval": False}).model_copy(
        update={"workflow": {"steps": ["evidence_extraction", "scientific_validation"]}}
    )
    workflow = ProjectExecutionCompiler(_registry()).compile(
        package, _task(), approval=ExecutionApproval.EXPERIMENTAL
    ).workflow
    assert workflow is not None and workflow.requires_human_review
    assert workflow.operations[-1].capability_id == "human_review"


def _package(
    *,
    conditional_status: KnowledgeStatus = KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
    unresolved: tuple[UnresolvedKnowledge, ...] = (),
    extensions: dict[str, object] | None = None,
) -> ProjectPackage:
    return ProjectPackage(
        package_version="0.2.0",
        project_id="synthetic-monitoring",
        name="Synthetic Monitoring",
        objective="Collect evidence-backed synthetic measurements.",
        required_capabilities=("evidence_extraction", "scientific_validation"),
        ontology={"entity_types": ["station"], "attributes": ["temperature"]},
        output_schema={
            "type": "object",
            "properties": {"temperature": {"type": "number"}},
            "required": ["temperature"],
            "additionalProperties": False,
        },
        agents=(
            AgentDefinition(
                agent_id="extractor",
                purpose="Extract measurements.",
                instructions="Use supplied evidence only.",
                capabilities=("evidence_extraction",),
                completion_criteria=("Return a draft observation.",),
            ),
        ),
        workflow={"steps": ["evidence_extraction", "scientific_validation", "human_review"]},
        project_invariants=("measurements-require-evidence",),
        task_variables=(
            TaskVariable(
                variable_id="region",
                input_path="region",
                description="Target region.",
                data_type="string",
            ),
            TaskVariable(
                variable_id="indicator",
                input_path="request.indicator",
                description="Requested indicator.",
                data_type="string",
            ),
            TaskVariable(
                variable_id="threshold",
                input_path="request.threshold",
                description="Optional threshold.",
                data_type="number",
                required=False,
            ),
        ),
        conditional_requirements=(
            ConditionalRequirement(
                requirement_id="temperature-review",
                condition={
                    "all": [
                        {
                            "input_path": "request.indicator",
                            "operator": "equals",
                            "value": "temperature",
                        }
                    ]
                },
                requirement="Temperature observations require scientific review.",
                status=conditional_status,
                supporting_demonstration_ids=("demo-001",),
            ),
        ),
        unresolved=unresolved,
        demonstration_ids=("demo-001",),
        extensions={
            "scientific_outputs_require_human_approval": True,
            **(extensions or {}),
        },
    )


def _task(**parameters: object) -> ScientificTask:
    return ScientificTask(
        task_id="unseen-task-001",
        objective="Collect temperature measurements in the target region.",
        parameters=parameters
        or {"region": "north", "request": {"indicator": "temperature"}},
    )


def test_compiler_binds_nested_required_and_optional_task_variables() -> None:
    result = ProjectExecutionCompiler(_registry()).compile(
        _package(),
        _task(
            region="north",
            request={"indicator": "temperature", "threshold": 12.5},
        ),
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=ExecutionBudget(max_reasoning_calls=3, max_tool_calls=4),
    )

    assert result.report.executable is True
    assert result.bound_variables == {
        "region": "north",
        "request.indicator": "temperature",
        "request.threshold": 12.5,
    }
    assert result.workflow is not None
    assert result.workflow.package_version == "0.2.0"
    assert len(result.workflow.package_digest) == 64
    assert [operation.capability_id for operation in result.workflow.operations] == [
        "task_binding",
        "evidence_extraction",
        "scientific_validation",
        "human_review",
    ]
    assert result.workflow.operations[-1].dependencies == ("scientific-validation",)
    assert result.active_requirement_ids == ("temperature-review",)
    assert result.workflow.enforced_requirement_ids == ()
    assert result.workflow.requires_human_review is True
    assert result.workflow.budget.max_reasoning_calls == 3


def test_compiler_accepts_declared_object_parameters_and_rejects_undeclared_siblings() -> None:
    package = _package()
    package = package.model_copy(update={"task_variables": (*package.task_variables, TaskVariable(
        variable_id="extent", input_path="request.extent", description="Documented spatial extent.", data_type="object",
    ))})
    extent = {"boundary": {"label": "North", "metadata": {"year": 2020}}}
    compiler = ProjectExecutionCompiler(_registry())
    known = compiler.compile(package, _task(
        region="north", request={"indicator": "temperature", "extent": extent},
    ), approval=ExecutionApproval.EXPERIMENTAL)
    assert known.report.executable
    assert known.bound_variables["request.extent"] == extent
    with_extra = compiler.compile(package, _task(
        region="north", request={"indicator": "temperature", "extent": extent, "unapproved": True},
    ), approval=ExecutionApproval.EXPERIMENTAL)
    assert with_extra.report.unknown_parameter_paths == ("request.unapproved",)


@pytest.mark.parametrize(
    ("parameters", "expected_error"),
    [
        ({"request": {"indicator": "temperature"}}, "Missing required task variable: region"),
        (
            {"region": "north", "request": {"indicator": 4}},
            "Task variable request.indicator must be string",
        ),
        (
            {"region": "north", "request": {"indicator": "temperature"}, "rogue": True},
            "Unknown task parameter: rogue",
        ),
    ],
)
def test_compiler_rejects_missing_mistyped_and_unknown_task_parameters(
    parameters: dict[str, object], expected_error: str
) -> None:
    result = ProjectExecutionCompiler(_registry()).compile(
        _package(),
        _task(**parameters),
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    assert result.workflow is None
    assert expected_error in result.report.errors
    assert result.report.executable is False


def test_compiler_reports_unavailable_capabilities_instead_of_dropping_them() -> None:
    result = ProjectExecutionCompiler(
        _registry(validation_status=CapabilityStatus.PROPOSED)
    ).compile(
        _package(),
        _task(),
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    assert result.workflow is None
    assert result.report.capabilities_available is False
    assert [gap.capability_id for gap in result.report.capability_gaps] == [
        "scientific_validation"
    ]


def test_compiler_requires_explicit_supervised_execution_approval() -> None:
    result = ProjectExecutionCompiler(_registry()).compile(
        _package(),
        _task(),
        approval=ExecutionApproval.UNAPPROVED,
    )

    assert result.workflow is None
    assert result.report.approved_for_supervised_execution is False
    assert "Project package is not approved for supervised execution." in result.report.errors


def test_compiler_inserts_required_validation_when_package_workflow_omits_it() -> None:
    package = _package().model_copy(
        update={"workflow": {"steps": ["evidence_extraction", "human_review"]}}
    )

    result = ProjectExecutionCompiler(_registry()).compile(
        package,
        _task(),
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    assert result.workflow is not None
    capabilities = [item.capability_id for item in result.workflow.operations]
    assert capabilities == [
        "task_binding",
        "evidence_extraction",
        "scientific_validation",
        "human_review",
    ]


def test_compiler_canonicalizes_reversed_extraction_and_validation_order() -> None:
    package = _package().model_copy(
        update={
            "workflow": {
                "steps": [
                    "scientific_validation",
                    "evidence_extraction",
                    "human_review",
                ]
            }
        }
    )

    result = ProjectExecutionCompiler(_registry()).compile(
        package,
        _task(),
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    assert result.workflow is not None
    assert [item.capability_id for item in result.workflow.operations] == [
        "task_binding",
        "evidence_extraction",
        "scientific_validation",
        "human_review",
    ]
    assert result.workflow.operations[2].dependencies == ("evidence-extraction",)


def test_compiler_requires_external_discovery_precondition() -> None:
    package = _package().model_copy(
        update={
            "required_capabilities": (
                *_package().required_capabilities,
                "information_discovery",
            )
        }
    )

    blocked = ProjectExecutionCompiler(_registry()).compile(
        package,
        _task(),
        approval=ExecutionApproval.EXPERIMENTAL,
    )
    permitted = ProjectExecutionCompiler(_registry()).compile(
        package,
        _task(),
        approval=ExecutionApproval.EXPERIMENTAL,
        externally_satisfied_capabilities=("information_discovery",),
    )

    assert blocked.workflow is None
    assert "Required pre-workflow capabilities" in "; ".join(blocked.report.errors)
    assert permitted.workflow is not None


def test_blocking_unresolved_requirement_prevents_compilation() -> None:
    issue = UnresolvedKnowledge(
        issue_id="source-priority",
        question="Which source controls when values conflict?",
        competing_hypotheses=("newest source", "human review"),
    )
    package = _package(
        unresolved=(issue,),
        extensions={"blocking_unresolved_issue_ids": ["source-priority"]},
    )

    result = ProjectExecutionCompiler(_registry()).compile(
        package,
        _task(),
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    assert result.workflow is None
    assert result.report.semantically_interpretable is False
    assert result.report.blocking_unresolved_issue_ids == ("source-priority",)


def test_tentative_conditional_policy_is_visible_but_not_enforced() -> None:
    result = ProjectExecutionCompiler(_registry()).compile(
        _package(conditional_status=KnowledgeStatus.TENTATIVELY_INFERRED),
        _task(),
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    assert result.workflow is not None
    assert result.workflow.enforced_requirement_ids == ()
    assert result.workflow.tentative_requirement_ids == ("temperature-review",)
    assert result.workflow.requires_human_review is True


def test_compiler_carries_package_coverage_objective_into_workflow() -> None:
    base = _package()
    objective = CoverageObjective(
        required_entities=("station-1",),
        required_attributes=("temperature",),
        minimum_evidence_fragments=2,
    )
    package = base.model_copy(
        update={
            "required_capabilities": (
                *base.required_capabilities,
                "coverage_assessment",
            ),
            "workflow": {
                "steps": [
                    "evidence_extraction",
                    "scientific_validation",
                    "coverage_assessment",
                    "human_review",
                ]
            },
            "coverage_objective": objective,
        }
    )

    result = ProjectExecutionCompiler(_registry()).compile(
        package,
        _task(),
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    assert result.workflow is not None
    operation = next(
        item
        for item in result.workflow.operations
        if item.capability_id == "coverage_assessment"
    )
    assert operation.configuration["coverage_objective"] == objective.model_dump(
        mode="json"
    )


def test_compiler_places_deterministic_spatial_planning_before_coverage() -> None:
    registry = CapabilityRegistry(
        [
            *list(_registry().definitions()),
            CapabilityDefinition(
                capability_id="spatial_coverage_planning",
                purpose="Plan deterministic spatial coverage.",
                supported_operations=("measure_coverage",),
                status=CapabilityStatus.IMPLEMENTED,
            ),
        ]
    )
    base = _package()
    spatial_policy = SpatialCoveragePolicy(
        policy_id="regional-grid",
        version="1.0.0",
        study_area=Polygon(
            polygon_id="study-area",
            vertices=(
                Coordinate(latitude=0, longitude=0),
                Coordinate(latitude=0, longitude=2),
                Coordinate(latitude=2, longitude=2),
                Coordinate(latitude=2, longitude=0),
            ),
        ),
        analysis_crs="EPSG:3857",
        cell_size_m=100_000,
    )
    package = base.model_copy(
        update={
            "required_capabilities": (
                *base.required_capabilities,
                "spatial_coverage_planning",
                "coverage_assessment",
            ),
            "coverage_objective": CoverageObjective(spatial_policy=spatial_policy),
        }
    )

    result = ProjectExecutionCompiler(registry).compile(
        package,
        _task(),
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    assert result.workflow is not None
    capabilities = [item.capability_id for item in result.workflow.operations]
    assert capabilities.index("scientific_validation") < capabilities.index(
        "spatial_coverage_planning"
    ) < capabilities.index("coverage_assessment")
    operation = next(
        item
        for item in result.workflow.operations
        if item.capability_id == "spatial_coverage_planning"
    )
    assert operation.expected_reasoning_calls == 0
    assert operation.expected_tool_calls == 0
    assert operation.configuration["spatial_policy"] == spatial_policy.model_dump(
        mode="json"
    )


def test_tentative_spatial_policy_can_only_execute_experimentally() -> None:
    registry = CapabilityRegistry(
        [
            *list(_registry().definitions()),
            CapabilityDefinition(
                capability_id="spatial_coverage_planning",
                purpose="Plan deterministic spatial coverage.",
                status=CapabilityStatus.IMPLEMENTED,
            ),
        ]
    )
    base = _package()
    policy = SpatialCoveragePolicy(
        policy_id="tentative-grid",
        version="0.1.0",
        study_area=Polygon(
            polygon_id="study-area",
            vertices=(
                Coordinate(latitude=0, longitude=0),
                Coordinate(latitude=0, longitude=1),
                Coordinate(latitude=1, longitude=1),
                Coordinate(latitude=1, longitude=0),
            ),
        ),
        cell_size_m=50_000,
        knowledge_status=SpatialPolicyStatus.TENTATIVELY_INFERRED,
    )
    package = base.model_copy(
        update={
            "required_capabilities": (
                *base.required_capabilities,
                "spatial_coverage_planning",
                "coverage_assessment",
            ),
            "coverage_objective": CoverageObjective(spatial_policy=policy),
        }
    )

    authoritative = ProjectExecutionCompiler(registry).compile(
        package,
        _task(),
        approval=ExecutionApproval.APPROVED,
    )
    experimental = ProjectExecutionCompiler(registry).compile(
        package,
        _task(),
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    assert authoritative.workflow is None
    assert any("Tentative spatial coverage policy" in item for item in authoritative.report.errors)
    assert experimental.workflow is not None
    assert any("tentative" in item.lower() for item in experimental.report.warnings)


@pytest.mark.parametrize(
    ("condition", "parameters", "expected"),
    [
        ({"input_path": "count", "operator": "greater_than", "value": 2}, {"count": 3}, True),
        ({"input_path": "name", "operator": "in", "value": ["a", "b"]}, {"name": "b"}, True),
        ({"input_path": "missing", "operator": "exists", "value": False}, {}, True),
        (
            {
                "any": [
                    {"input_path": "kind", "operator": "equals", "value": "air"},
                    {"input_path": "kind", "operator": "equals", "value": "water"},
                ]
            },
            {"kind": "water"},
            True,
        ),
    ],
)
def test_condition_evaluator_uses_closed_supported_operators(
    condition: dict[str, object], parameters: dict[str, object], expected: bool
) -> None:
    assert evaluate_condition(condition, parameters) is expected


def test_condition_evaluator_rejects_unknown_operator() -> None:
    with pytest.raises(ConditionEvaluationError, match="Unsupported condition operator"):
        evaluate_condition(
            {"input_path": "region", "operator": "run_python", "value": "north"},
            {"region": "north"},
        )


@pytest.mark.parametrize(("group", "method", "expected_error"), [
    ("alpha", "direct", None),
    ("alpha", None, "Missing required task variable: sampling_method"),
    ("alpha", "derived", "outside the demonstrated scope"),
])
def test_compiler_checks_observed_combinations_for_scoped_packages(group, method, expected_error):
    base = _package()
    package = base.model_copy(update={
        "task_variables": (*base.task_variables,
                           TaskVariable(variable_id="site-category", input_path="site_category", description="Category", data_type="string"),
                           TaskVariable(variable_id="sampling-method", input_path="sampling_method", description="Method", data_type="string")),
        "extensions": {"demonstration_scope": {
            "fields": ["site_category", "sampling_method"],
            "cases": [{"values": ["alpha", "direct"], "demonstration_ids": ["demo-a"]},
                      {"values": ["beta", "derived"], "demonstration_ids": ["demo-b"]}],
        }},
    })
    parameters = {"region": "north", "request": {"indicator": "temperature"}, "site_category": group}
    if method is not None:
        parameters["sampling_method"] = method
    result = ProjectExecutionCompiler(_registry()).compile(package, _task(**parameters), approval=ExecutionApproval.APPROVED)
    if expected_error is None:
        assert result.workflow is not None, result.report
    else:
        assert result.workflow is None
        assert any(expected_error in message for message in result.report.errors)

import pytest

from hikari.compiler.artifact_composition import ArtifactWorkflow, compile_artifact_graph
from hikari.core.capability_registry import CapabilityDefinition, CapabilityRegistry, CapabilityStatus
from hikari.core.contracts import ExecutionBudget


def definition(name, inputs, outputs):
    return CapabilityDefinition(capability_id=name, purpose=name, status=CapabilityStatus.IMPLEMENTED,
                                artifact_inputs=inputs, artifact_outputs=outputs)


def graph(steps):
    return ArtifactWorkflow(version="1.0", inputs={"summary": "coverage_summary"}, steps=steps,
                            deliverables={"brief": {"source": "find", "port": "result"}})


def test_compiles_artifact_bindings_in_dependency_order():
    registry = CapabilityRegistry([
        definition("plan", {"summary": ("coverage_summary",)}, {"plan": "coverage_plan"}),
        definition("find", {"plan": ("coverage_plan",)}, {"result": "acquisition_brief"}),
    ])
    analyze = {"operation_id": "plan", "capability_id": "plan", "bindings": {
        "summary": {"source": "input", "port": "summary"}}}
    discover = {"operation_id": "find", "capability_id": "find", "bindings": {
        "plan": {"source": "plan", "port": "plan"}}}
    kwargs = {"registry": registry, "project_capabilities": ("plan", "find"), "task_parameters": {},
              "variable_types": {}, "budget": ExecutionBudget()}
    operations = compile_artifact_graph(graph((discover, analyze)), **kwargs)
    assert [item.operation_id for item in operations] == ["artifact-inputs", "plan", "find", "artifact-review"]
    assert operations[2].dependencies == ("plan",)
    assert operations[-1].dependencies == ("plan", "find")
    with pytest.raises(ValueError, match="incompatible"):
        compile_artifact_graph(graph((discover | {"bindings": {"plan": {"source": "input", "port": "summary"}}}, analyze)), **kwargs)
    with pytest.raises(ValueError, match="cycle"):
        compile_artifact_graph(graph((discover, analyze | {"depends_on": ["find"]})), **kwargs)

"""Run typed artifact graphs with the existing scientific workflow runtime."""

from __future__ import annotations

import json
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field, StringConstraints

from hikari.acquisition.base import AcquisitionBudgetExceeded, AcquisitionProvider
from hikari.collection.models import FINALIZABLE_COLLECTION_STATES
from hikari.collection.store import CollectionStore
from hikari.compiler.artifact_composition import (
    ARTIFACT_EXTENSION,
    INPUT_OPERATION,
    MATERIALIZATION_CAPABILITY,
    OBSERVATION_HANDOFF,
    REVIEW_OPERATION,
    ArtifactWorkflow,
    ObservationHandoff,
)
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import CompilerModel, ExecutionApproval, ScientificTask
from hikari.core.contracts import IDENTIFIER_PATTERN, ExecutionBudget
from hikari.datasets.access import DATASET_MEDIA_SUFFIX
from hikari.datasets.raster import RASTER_MEDIA_SUFFIX
from hikari.evidence.workflow_adapters import DOCUMENT_MEDIA_SUFFIX
from hikari.inventory.workflow_adapters import (
    ArtifactPayload,
    OperatorDefinition,
    load_reviewed_run_reference,
)
from hikari.projects.models import ProjectPackage
from hikari.review.models import ReviewStatus
from hikari.validation.models import ValidationDisposition
from hikari.workflow.artifact_catalog import ARTIFACT_OPERATORS
from hikari.workflow.models import (
    OperationContext,
    OperationResult,
    WorkflowRun,
    WorkflowState,
)
from hikari.workflow.scientific_artifacts import (
    MAX_SCIENTIFIC_ARTIFACT_BYTES,
    ArtifactAccess,
    ArtifactRef,
    ArtifactScope,
    ScientificArtifactStore,
)

if TYPE_CHECKING:
    from hikari.application.services import ResearchApplication


ARTIFACT_MEDIA_SUFFIX = {**DOCUMENT_MEDIA_SUFFIX, **DATASET_MEDIA_SUFFIX, **RASTER_MEDIA_SUFFIX}
ReviewText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class ArtifactResource(CompilerModel):
    content: bytes = Field(min_length=1, max_length=MAX_SCIENTIFIC_ARTIFACT_BYTES)
    media_type: str
    access: ArtifactAccess = ArtifactAccess.RUNTIME
    source_uri: str | None = Field(default=None, min_length=1, max_length=2048)
    source_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class ArtifactReview(CompilerModel):
    accepted: bool = Field(strict=True)
    actor: ReviewText
    rationale: ReviewText


def _scope(run_id: str, workflow) -> ArtifactScope:
    return ArtifactScope(project_id=workflow.project_id, package_digest=workflow.package_digest,
                         task_id=workflow.task.task_id, run_id=run_id)


class ArtifactWorkflowService:
    def __init__(self, app: ResearchApplication) -> None:
        self.app = app
        self.store = ScientificArtifactStore(app.database, app.artifacts)
        self._provider: ContextVar[AcquisitionProvider | None] = ContextVar("artifact_acquisition_provider", default=None)
        self._reasoning_allowed: ContextVar[bool] = ContextVar("artifact_reasoning_authorized", default=False)
        app.operation_registry.register(INPUT_OPERATION, self._prepare_inputs)
        app.operation_registry.register(MATERIALIZATION_CAPABILITY, self._materialize)
        for capability in ARTIFACT_OPERATORS:
            app.operation_registry.register(capability, self._execute)

    @contextmanager
    def _supply_services(self, provider: AcquisitionProvider | None, reasoning_authorized: bool):
        token = self._provider.set(provider)
        reasoning_token = self._reasoning_allowed.set(reasoning_authorized)
        try:
            yield
        finally:
            self._provider.reset(token)
            self._reasoning_allowed.reset(reasoning_token)

    def start(
        self, package: ProjectPackage, task: ScientificTask, resources: dict[str, ArtifactResource], *,
        run_id: str, approval: ExecutionApproval, budget: ExecutionBudget | None = None,
        provider: AcquisitionProvider | None = None, max_operations: int | None = None,
        reasoning_authorized: bool = False,
    ) -> WorkflowRun:
        from re import fullmatch

        if not fullmatch(IDENTIFIER_PATTERN, run_id):
            raise ValueError("The artifact run ID must be a portable identifier.")
        if max_operations is not None and max_operations < 0:
            raise ValueError("The operation limit must be nonnegative.")
        approval, digest = self.app._authorize_package(package, approval)
        if ARTIFACT_EXTENSION not in package.extensions:
            raise ValueError("The package has no artifact workflow.")
        if OBSERVATION_HANDOFF in package.extensions:
            raise ValueError("Start this composition through the scientific evidence workflow.")
        graph = ArtifactWorkflow.model_validate(package.extensions[ARTIFACT_EXTENSION])
        if resources.keys() != graph.inputs.keys():
            raise ValueError("Supply a resource for each declared workflow input.")
        if any(source.access is not ArtifactAccess.RUNTIME or source.media_type not in ARTIFACT_MEDIA_SUFFIX
               for source in resources.values()):
            raise ValueError("Only authorized runtime resources in supported formats may be supplied.")
        compiler = ProjectExecutionCompiler(self.app._capability_registry(package))

        def compile_with(artifact_ids: dict[str, str] | None):
            result = compiler.compile(package, task, approval=approval, budget=budget,
                                      package_digest_override=digest, artifact_inputs=artifact_ids)
            if result.workflow is None:
                details = (*result.report.errors, *(gap.reason for gap in result.report.capability_gaps))
                raise ValueError("Artifact workflow is not executable. " + " ".join(details))
            return result.workflow

        preview = compile_with(None)
        self._require_services(preview.operations, provider, reasoning_authorized)
        if sum(operation.expected_tool_calls for operation in preview.operations) > preview.budget.max_tool_calls:
            raise ValueError("Set a workflow tool-call budget for the declared acquisition operations.")
        if sum(operation.expected_reasoning_calls for operation in preview.operations) > preview.budget.max_reasoning_calls:
            raise ValueError("Set a workflow reasoning-call budget for the declared reasoning operations.")
        try:
            self.app.workflow_store.get_run(run_id)
        except KeyError:
            pass
        else:
            raise ValueError("Run ID already exists. Resume the saved run.")

        scope = _scope(run_id, preview)
        identifiers = {port: self.store.put(source.content, artifact_type=graph.inputs[port],
                       media_type=source.media_type, **scope.model_dump()).artifact_id
                       for port, source in resources.items()}
        with self._supply_services(provider, reasoning_authorized):
            return self.app.runtime.start(compile_with(identifiers), run_id=run_id, max_operations=max_operations)

    @staticmethod
    def require_reference_resources(
        package: ProjectPackage, resources: dict[str, ArtifactResource], *, collection_round: bool = False,
    ) -> dict[str, str]:
        raw_handoff = package.extensions.get(OBSERVATION_HANDOFF)
        inputs = ObservationHandoff.model_validate(raw_handoff).reference_inputs if raw_handoff is not None else {}
        if resources.keys() != ({} if collection_round else inputs).keys():
            raise ValueError("Supply exactly the declared reference resources for this workflow.")
        if any(source.access is not ArtifactAccess.RUNTIME or source.media_type not in ARTIFACT_MEDIA_SUFFIX
               for source in resources.values()):
            raise ValueError("Only authorized runtime resources in supported formats may be supplied.")
        return inputs

    def stage_reference_resources(
        self, scope: ArtifactScope, types: dict[str, str], resources: dict[str, ArtifactResource],
    ) -> dict[str, str]:
        return {
            port: self.store.put(
                resource.content, artifact_type=types[port], media_type=resource.media_type,
                configuration={
                    "reference_port": port,
                    **resource.model_dump(include={"source_uri", "source_sha256"}, exclude_none=True),
                },
                **scope.model_dump(),
            ).artifact_id
            for port, resource in resources.items()
        }

    @staticmethod
    def _require_services(operations, provider: AcquisitionProvider | None, reasoning_authorized: bool) -> None:
        operations = tuple(operations)
        if provider is None and any(item.expected_tool_calls for item in operations):
            raise ValueError("Supply an explicitly authorized acquisition provider for this workflow.")
        if not reasoning_authorized and any(item.expected_reasoning_calls for item in operations):
            raise ValueError("Authorize sending the bounded scientific context to the configured reasoning backend.")

    def _run(self, run_id: str) -> WorkflowRun:
        run = self.app.workflow_store.get_run(run_id)
        if REVIEW_OPERATION not in run.operations:
            raise ValueError("This run does not have an artifact workflow.")
        return run

    def _finalize_collection(self, collection_id: str, *, max_operations: int | None = None) -> WorkflowRun:
        """Compile or resume the deterministic tail while the caller holds the collection lock."""
        collection = CollectionStore(self.app.database).get(collection_id)
        if collection.state not in FINALIZABLE_COLLECTION_STATES:
            raise ValueError("Collection artifacts require a stopped observation collection.")
        package = ProjectPackage.model_validate(collection.package_content)
        self.app.authorize_saved_collection(package, collection)
        compilation = ProjectExecutionCompiler(self.app._capability_registry(package)).compile(
            package, collection.task, approval=collection.approval, budget=ExecutionBudget(),
            externally_satisfied_capabilities=("information_discovery", "information_acquisition", "document_parsing"),
            package_digest_override=collection.package_digest, finalize_collection_id=collection_id,
            artifact_inputs=collection.reference_artifact_ids or None,
        )
        if compilation.workflow is None:
            details = (*compilation.report.errors, *(gap.reason for gap in compilation.report.capability_gaps))
            raise ValueError("Collection artifact workflow is not executable. " + " ".join(details))
        run_id = f"{collection_id}-artifacts"
        try:
            run = self.app.workflow_store.get_run(run_id)
        except KeyError:
            return self.app.runtime.start(compilation.workflow, run_id=run_id, max_operations=max_operations)
        if run.workflow != compilation.workflow:
            raise ValueError("The finalization run ID is already bound to a different workflow.")
        if run.operations[REVIEW_OPERATION].state is WorkflowState.REQUIRES_HUMAN_INPUT:
            return run
        return self.app.runtime.resume(run_id, max_operations=max_operations)

    def resume(self, run_id: str, *, provider: AcquisitionProvider | None = None,
               max_operations: int | None = None, reasoning_authorized: bool = False) -> WorkflowRun:
        run = self._run(run_id)
        transfer = next((operation for operation in run.workflow.operations
                         if operation.capability_id == MATERIALIZATION_CAPABILITY), None)
        collection_id = transfer.configuration.get("collection_id") if transfer is not None else None
        if collection_id is not None:
            if run_id != f"{collection_id}-artifacts":
                raise ValueError("The artifact workflow is outside the collection scope.")
            with CollectionStore(self.app.database).exclusive(collection_id):
                return self._finalize_collection(collection_id, max_operations=max_operations)
        if run.operations[REVIEW_OPERATION].state is WorkflowState.REQUIRES_HUMAN_INPUT:
            return run
        if registry := self.app.lifecycle_registry:
            active = registry.active(run.workflow.project_id)
            if active.package_digest != run.workflow.package_digest:
                raise ValueError("The run's approved package version must be selected before resuming.")
        pending = (operation for operation in run.workflow.operations if run.operations[operation.operation_id].state
                   in {WorkflowState.PENDING, WorkflowState.RUNNING, WorkflowState.RETRYABLE_FAILURE})
        self._require_services(pending, provider, reasoning_authorized)
        with self._supply_services(provider, reasoning_authorized):
            return self.app.runtime.resume(run_id, max_operations=max_operations)

    def _materialize(self, context: OperationContext, inputs: dict[str, object]) -> OperationResult:
        from hikari.application.observation_artifacts import materialize

        scope = _scope(context.run_id, context.workflow)
        config = context.operation.configuration
        handoff = ObservationHandoff.model_validate(config.get("handoff", config))
        references = config.get("reference_artifact_ids", {})
        if references.keys() != handoff.reference_inputs.keys():
            raise ValueError("Declared reference resources must be bound before materialization.")
        for port, identifier in references.items():
            try:
                ref = self.store.resolve(identifier, scope=scope)
            except KeyError as exc:
                raise ValueError(f"The reference resource for {port} is outside the current scope.") from exc
            if (ref.artifact_type != handoff.reference_inputs[port] or ref.producing_operation is not None
                    or ref.configuration.get("reference_port") != port):
                raise ValueError(f"The reference resource for {port} does not match its declaration.")
        result = materialize(self.app, self.store, scope, context, inputs)
        if not references:
            return result
        output = result.output or {}
        return OperationResult.completed({**output, "artifacts": {**output["artifacts"], **references},
                                          "reference_artifact_ids": references})

    def _prepare_inputs(self, context: OperationContext, inputs: dict[str, object]) -> OperationResult:
        config = context.operation.configuration
        identifiers = config["artifact_ids"]
        if identifiers.keys() != config["input_types"].keys():
            raise ValueError("Artifact resources must be bound before execution.")
        for port, artifact_id in identifiers.items():
            reference = self.store.resolve(artifact_id, scope=_scope(context.run_id, context.workflow))
            if reference.artifact_type != config["input_types"][port] or reference.producing_operation is not None:
                raise ValueError("Artifact input does not match its compiled declaration.")
        return OperationResult.completed({"artifacts": identifiers})

    def _execute(self, context: OperationContext, inputs: dict[str, object]) -> OperationResult:
        operator: OperatorDefinition[Any] = ARTIFACT_OPERATORS[context.operation.capability_id]
        config = context.operation.configuration
        if config["version"] != operator.version:
            raise ValueError("The installed capability version differs from the compiled version.")
        policy = operator.config_model.model_validate(config["policy"])
        scope = _scope(context.run_id, context.workflow)
        references = {}
        for port, binding in config["bindings"].items():
            upstream = INPUT_OPERATION if binding["source"] == "input" else binding["source"]
            output = inputs[upstream]
            if not isinstance(output, dict):
                raise ValueError("The upstream operation did not return artifact outputs.")
            identifier = output["artifacts"][binding["port"]]
            ref = self.store.resolve(identifier, scope=scope)
            if ref.artifact_type not in operator.inputs[port]:
                raise ValueError("Stored artifact type does not match the compiled port.")
            references[port] = ref

        provider = self._provider.get() if operator.requires_provider else None
        request_number = 0

        def debit(metric: str, count: int) -> None:
            nonlocal request_number
            if metric in {"bytes", "results"}:
                return
            for _ in range(count):
                request_number += 1
                if self.app.workflow_store.reserve_dispatch(context, kind="tool", request_id=f"{metric}-{request_number}") is None:
                    raise AcquisitionBudgetExceeded("Artifact workflow acquisition budget exhausted.")

        limit = provider.budget.limit(requests=context.remaining_tool_calls, on_usage=debit) if provider else nullcontext()
        with TemporaryDirectory(prefix="hikari-artifacts-") as directory, limit:
            paths = {}
            for port, ref in references.items():
                path = Path(directory) / (port + ARTIFACT_MEDIA_SUFFIX[ref.media_type])
                path.write_bytes(self.store.read(ref.artifact_id, scope=scope))
                paths[port] = path
            if "reviewed_run" in paths:
                reviewed = self.app.workflow_store.get_run(load_reviewed_run_reference(paths["reviewed_run"]).run_id)
                if reviewed.workflow.project_id != scope.project_id or reviewed.state is not WorkflowState.COMPLETED:
                    raise ValueError("Inventory audit needs a completed reviewed reference run in this project.")
            reasoner = None
            if operator.reasoning_handler is not None and self._reasoning_allowed.get():
                from hikari.application.services import _WorkflowReasoner

                reasoner = _WorkflowReasoner(self.app.extraction_backend, self.app.workflow_store, context)
            results = operator.execute(policy, paths, workspace=self.app.workspace, provider=provider, reasoner=reasoner)
        if results.keys() != operator.outputs.keys():
            raise ValueError("Adapter outputs do not match the registered ports.")
        outputs = {}
        lineage = tuple(dict.fromkeys(ref.artifact_id for ref in references.values()))
        for port, result in results.items():
            artifact_type = operator.outputs[port]
            payload = result if isinstance(result, ArtifactPayload) else ArtifactPayload(
                result, "application/geo+json" if artifact_type == "geographic_dataset" else "application/json",
            )
            if payload.media_type not in ARTIFACT_MEDIA_SUFFIX:
                raise ValueError("The adapter returned an unsupported artifact format.")
            outputs[port] = self.store.put(
                payload.content, artifact_type=artifact_type, media_type=payload.media_type,
                producing_operation=context.operation.operation_id, capability_id=operator.capability_id,
                capability_version=operator.version, configuration=policy.model_dump(mode="json"),
                input_ids=lineage, **scope.model_dump(),
            ).artifact_id
        return OperationResult.completed({"artifacts": outputs})

    def _deliverables(self, run: WorkflowRun) -> dict[str, ArtifactRef]:
        scope = _scope(run.run_id, run.workflow)
        review = next(item for item in run.workflow.operations if item.operation_id == REVIEW_OPERATION)
        result = {}
        for name, binding in review.configuration["deliverables"].items():
            operation = run.operations[binding["source"]]
            if operation.state is WorkflowState.COMPLETED:
                if operation.output is None:
                    raise ValueError("A completed artifact operation has no stored outputs.")
                result[name] = self.store.resolve(operation.output["artifacts"][binding["port"]], scope=scope)
        return result

    def inspect(self, run_id: str) -> dict:
        run = self._run(run_id)
        collection = (run.operations[INPUT_OPERATION].output or {}).get("collection")
        if collection is not None and collection["complete"]:
            from hikari.application.observation_artifacts import current_collection_coverage

            collection = {**collection, **current_collection_coverage(
                self.app, _scope(run_id, run.workflow), run.workflow, collection["collection_id"],
            )}
        return {"run": run.model_dump(mode="json"),
                "artifacts": [ref.model_dump(mode="json") for ref in self.store.list_run(_scope(run_id, run.workflow))],
                "deliverables": {name: ref.model_dump(mode="json") for name, ref in self._deliverables(run).items()},
                "review": run.operations[REVIEW_OPERATION].output,
                **({"collection": collection} if collection is not None else {})}

    def _require_accepted_sources(self, run: WorkflowRun) -> None:
        transfer = next((item for item in run.workflow.operations if item.capability_id == MATERIALIZATION_CAPABILITY), None)
        if transfer is None:
            return
        output = run.operations[transfer.operation_id].output or {}
        if collection_id := transfer.configuration.get("collection_id"):
            from hikari.application.observation_artifacts import current_collection_coverage

            if output.get("collection", {}).get("complete") is not True:
                raise ValueError("An incomplete collection is available for draft review only.")
            current = current_collection_coverage(
                self.app, _scope(run.run_id, run.workflow), run.workflow, collection_id, authorize=True,
            )
            if not current["complete"]:
                raise ValueError("Current collection coverage is incomplete. The artifact is available for draft review only.")
        blocking_dispositions = {
            ValidationDisposition.REQUIRES_HUMAN_REVIEW.value,
            ValidationDisposition.UNRESOLVED_INTERPRETATION.value,
            "unsupported_derivation_input",
        }
        if any(
            item["disposition"] in blocking_dispositions
            and self.app.review.status(item["observation_id"]) is not ReviewStatus.REJECTED
            for item in output.get("excluded_observations", ())
        ):
            raise ValueError("Resolve the unresolved source observations before accepting or exporting these artifacts.")
        review_ids = output.get("required_review_observation_ids")
        if review_ids is None or any(self.app.review.status(identifier) is not ReviewStatus.ACCEPTED for identifier in review_ids):
            raise ValueError("Accept the source observations individually before accepting or exporting these artifacts.")
        if any(self.app.review.status(identifier) in {ReviewStatus.REJECTED, ReviewStatus.CORRECTED}
               for identifier in output["superseded_lineage_observation_ids"]):
            raise ValueError("A precursor of a normalized source observation was rejected or corrected.")

    def _require_passed_readback(self, run: WorkflowRun) -> None:
        scope = _scope(run.run_id, run.workflow)
        for operation in run.workflow.operations:
            if operation.capability_id != "artifact_readback":
                continue
            result = run.operations[operation.operation_id]
            if result.state is WorkflowState.SKIPPED:
                continue
            output = result.output or {}
            identifier = output.get("artifacts", {}).get("report")
            if (result.state is not WorkflowState.COMPLETED or identifier is None
                    or json.loads(self.store.read(identifier, scope=scope)).get("valid") is not True):
                raise ValueError(f"Review the failed structural readback for {operation.operation_id} before release.")

    def review(self, run_id: str, *, decision: ArtifactReview) -> WorkflowRun:
        run = self._run(run_id)
        if run.operations[REVIEW_OPERATION].state is not WorkflowState.REQUIRES_HUMAN_INPUT:
            raise ValueError("This artifact workflow is not awaiting review.")
        reviewed = {name: ref.artifact_id for name, ref in self._deliverables(run).items()}
        if decision.accepted:
            self._require_accepted_sources(run)
            self._require_passed_readback(run)
        recorded = self.app.workflow_store.record_waiting_review(
            run_id, REVIEW_OPERATION, {**decision.model_dump(mode="json"), "deliverables": reviewed},
        )
        if not recorded:
            raise ValueError("This artifact review already has a recorded decision.")
        return self.app.runtime.resume(run_id)

    def export_ref(self, run_id: str, deliverable: str) -> tuple[bytes, ArtifactRef]:
        run = self._run(run_id)
        decision = run.operations[REVIEW_OPERATION].output or {}
        ref = self._deliverables(run).get(deliverable)
        if (run.state is not WorkflowState.COMPLETED or decision.get("accepted") is not True or ref is None
                or decision.get("deliverables", {}).get(deliverable) != ref.artifact_id):
            raise ValueError("Export requires an accepted, declared deliverable.")
        self._require_accepted_sources(run)
        self._require_passed_readback(run)
        return self.store.read(ref.artifact_id, scope=_scope(run_id, run.workflow)), ref

    def export(self, run_id: str, deliverable: str) -> bytes:
        return self.export_ref(run_id, deliverable)[0]

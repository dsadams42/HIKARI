"""Canonical review receipt for a composed scientific collection."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from hikari.compiler.artifact_composition import OBSERVATION_HANDOFF
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage


def collection_graph_review(
    package: ProjectPackage, task: ScientificTask, approval: ExecutionApproval, *, evidence_route: str,
) -> dict[str, Any]:
    if OBSERVATION_HANDOFF not in package.extensions or package.coverage_for_task(task.parameters) is None:
        raise ValueError("Collection review requires a composed observation workflow with a coverage objective.")
    # The receipt reviews the declared graph. Execution checks provider authorization separately.
    compiler = ProjectExecutionCompiler(default_capability_registry(
        with_geocoding=package.location_resolution_policy is not None,
    ))

    def operations(*, collection_round: bool) -> list[dict]:
        result = compiler.compile(
            package, task, approval=approval,
            externally_satisfied_capabilities=("information_discovery", "information_acquisition", "document_parsing"),
            collection_round=collection_round,
            finalize_collection_id=None if collection_round else "collection-preview",
        )
        if result.workflow is None:
            details = (*result.report.errors, *(gap.reason for gap in result.report.capability_gaps))
            raise ValueError("Collection workflow cannot be reviewed. " + " ".join(details))
        return [item.model_dump(mode="json", exclude={"budget"}) for item in result.workflow.operations]

    receipt = {"package_digest": package_digest(package), "task": task.model_dump(mode="json"),
               "approval": approval.value, "evidence_route": "collection", "acquisition_route": evidence_route,
               "round_operations": operations(collection_round=True), "operations": operations(collection_round=False)}
    return {**receipt, "graph_digest": hashlib.sha256(json.dumps(receipt, sort_keys=True).encode()).hexdigest()}

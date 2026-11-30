from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from hikari.persistence.database import Database
from hikari.projects.lifecycle import (
    InvalidPackageTransition,
    PackageLifecycleRegistry,
    PackageState,
    SelectionAction,
)
from hikari.projects.loader import package_digest
from hikari.projects.models import CapabilityGap, KnowledgeRule, KnowledgeStatus, ProjectPackage


def minimal_package() -> ProjectPackage:
    return ProjectPackage(
        package_version="0.1.0",
        project_id="synthetic-project",
        name="Synthetic Project",
        objective="Extract one synthetic measurement.",
        required_capabilities=("evidence_extraction",),
        ontology={"entity_types": ["station"], "attributes": ["temperature"]},
        output_schema={
            "type": "object",
            "properties": {"temperature": {"type": "number"}},
            "required": ["temperature"],
        },
        knowledge_rules=(
            KnowledgeRule(
                rule_id="temperature-is-celsius",
                category="semantics",
                statement="Temperature values use degrees Celsius.",
                status=KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
                supporting_demonstration_ids=("demo-001",),
            ),
        ),
        agents=(
            {
                "agent_id": "extractor",
                "purpose": "Extract measurements",
                "instructions": "Use supplied evidence only.",
                "capabilities": ["evidence_extraction"],
                "completion_criteria": ["Return schema-valid output."],
            },
        ),
    )


def _registry(tmp_path: Path) -> PackageLifecycleRegistry:
    return PackageLifecycleRegistry(Database(tmp_path / "packages.sqlite3"))


def _revision(parent: ProjectPackage, version: str = "0.2.0") -> ProjectPackage:
    return parent.model_copy(
        update={
            "package_version": version,
            "knowledge_rules": parent.knowledge_rules
            + (
                KnowledgeRule(
                    rule_id="tentative-range",
                    category="validation",
                    statement="Values may usually be between zero and one hundred.",
                    status=KnowledgeStatus.TENTATIVELY_INFERRED,
                    supporting_demonstration_ids=("demo-001",),
                ),
            ),
        }
    )


def _approve(
    registry: PackageLifecycleRegistry, package: ProjectPackage, *, parent_digest: str | None = None
) -> str:
    digest = registry.register(package, parent_digest=parent_digest).package_digest
    registry.validate(digest, actor="test-suite", rationale="Contract is valid.")
    registry.mark_executable(
        digest,
        available_capabilities=set(package.required_capabilities),
        actor="test-suite",
        rationale="All required capabilities are available.",
    )
    registry.approve(
        digest,
        actor="scientist-01",
        rationale="Approved for supervised synthetic experimentation.",
    )
    return digest


def test_lifecycle_enforces_allowed_transitions_and_retains_assertion_status(
    tmp_path: Path,
) -> None:
    registry = _registry(tmp_path)
    package = _revision(minimal_package())
    registered = registry.register(package)

    assert registered.state is PackageState.CANDIDATE
    assert registered.contract_version == "1.0.0"
    with pytest.raises(InvalidPackageTransition, match="candidate"):
        registry.approve(
            registered.package_digest,
            actor="scientist-01",
            rationale="Cannot skip validation.",
        )

    registry.validate(
        registered.package_digest,
        actor="test-suite",
        rationale="Package contract is valid.",
    )
    with pytest.raises(ValueError, match="missing capabilities"):
        registry.mark_executable(
            registered.package_digest,
            available_capabilities=set(),
            actor="test-suite",
            rationale="This must fail.",
        )
    registry.mark_executable(
        registered.package_digest,
        available_capabilities={"evidence_extraction"},
        actor="test-suite",
        rationale="Required capability is available.",
    )
    approved = registry.approve(
        registered.package_digest,
        actor="scientist-01",
        rationale="Approved with tentative rule still visible.",
    )

    assert approved.state is PackageState.APPROVED_SUPERVISED
    assert approved.tentative_assertion_ids == ("tentative-range",)
    assert registry.load(registered.package_digest).knowledge_rules[-1].status is KnowledgeStatus.TENTATIVELY_INFERRED
    assert [event.to_state for event in registry.history(registered.package_digest)] == [
        PackageState.CANDIDATE,
        PackageState.VALIDATED,
        PackageState.EXECUTABLE,
        PackageState.APPROVED_SUPERVISED,
    ]


def test_lifecycle_blocks_required_capability_recorded_only_as_a_gap(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    package = minimal_package().model_copy(update={"capability_gaps": (CapabilityGap(
        capability_id="required-unavailable",
        requirement="Required deterministic operation.",
        reason="Operation is unavailable.",
        known_capability=False,
    ),)})
    digest = registry.register(package).package_digest
    registry.validate(digest, actor="scientist", rationale="Inspectable candidate.")
    with pytest.raises(ValueError, match="required-unavailable"):
        registry.mark_executable(
            digest, available_capabilities={"evidence_extraction"},
            actor="scientist", rationale="Needs all required capabilities.",
        )


def test_versions_are_immutable_and_parent_versions_must_be_compatible(
    tmp_path: Path,
) -> None:
    registry = _registry(tmp_path)
    initial = minimal_package()
    initial_digest = _approve(registry, initial)
    revised = _revision(initial)
    revised_digest = registry.register(
        revised, parent_digest=initial_digest
    ).package_digest

    comparison = registry.compare(initial_digest, revised_digest)
    assert comparison.same_project is True
    assert comparison.changed_sections == ("knowledge_rules", "package_version")
    assert registry.describe(revised_digest).parent_digest == initial_digest

    altered_same_version = initial.model_copy(update={"objective": "Changed in place."})
    with pytest.raises(ValueError, match="immutable"):
        registry.register(altered_same_version)

    other_project = initial.model_copy(
        update={
            "project_id": "other-project",
            "name": "Other Project",
            "package_version": "0.2.0",
        }
    )
    with pytest.raises(ValueError, match="same project"):
        registry.register(other_project, parent_digest=initial_digest)

    older = _revision(initial, version="0.0.9")
    with pytest.raises(ValueError, match="greater than parent"):
        registry.register(older, parent_digest=initial_digest)


def test_selection_freeze_rollback_and_run_association_reproduce_exact_version(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "packages.sqlite3"
    registry = PackageLifecycleRegistry(Database(database_path))
    initial = minimal_package()
    initial_digest = _approve(registry, initial)
    registry.select_for_execution(initial_digest, actor="scientist-01")
    registry.associate_run(
        run_id="run-initial", run_kind="execution", package_digest=initial_digest
    )

    revised = _revision(initial)
    revised_digest = _approve(registry, revised, parent_digest=initial_digest)
    registry.select_for_execution(revised_digest, actor="scientist-01")
    registry.freeze_for_evaluation(
        revised_digest,
        actor="scientist-01",
        rationale="Frozen before independent evaluation.",
    )
    registry.associate_run(
        run_id="evaluation-001", run_kind="evaluation", package_digest=revised_digest
    )

    rolled_back = registry.rollback(
        project_id=initial.project_id,
        target_digest=initial_digest,
        actor="scientist-01",
        rationale="Restore the prior defensible package.",
    )
    restarted = PackageLifecycleRegistry(Database(database_path))

    assert rolled_back.package_digest == initial_digest
    assert restarted.active(initial.project_id).package_digest == initial_digest
    assert restarted.package_for_run("run-initial", "execution").package_version == "0.1.0"
    assert restarted.package_for_run("evaluation-001", "evaluation").package_version == "0.2.0"
    assert restarted.describe(revised_digest).state is PackageState.FROZEN_EVALUATION
    assert package_digest(restarted.package_for_run("run-initial", "execution")) == initial_digest
    selection_events = restarted.selection_history(initial.project_id)
    assert selection_events[-1].action is SelectionAction.ROLLBACK
    assert selection_events[-1].rationale == "Restore the prior defensible package."


def test_rejected_revision_cannot_be_selected(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    package = minimal_package()
    digest = registry.register(package).package_digest
    registry.reject(
        digest,
        actor="scientist-01",
        rationale="Scientific objective is incorrectly represented.",
    )

    assert registry.describe(digest).state is PackageState.REJECTED
    with pytest.raises(InvalidPackageTransition, match="rejected"):
        registry.select_for_execution(digest, actor="scientist-01")


def test_lifecycle_loads_legacy_package_without_rehashing_new_default_fields(
    tmp_path: Path,
) -> None:
    registry = _registry(tmp_path)
    content = minimal_package().model_dump(mode="json")
    content.pop("entity_resolution_candidates")
    content.pop("spatial_regions")
    serialized = json.dumps(
        content, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc).isoformat()
    with registry.database.transaction() as connection:
        connection.execute(
            """INSERT INTO package_lifecycle_versions VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                digest,
                content["project_id"],
                content["package_version"],
                content["contract_version"],
                None,
                PackageState.CANDIDATE.value,
                serialized,
                now,
            ),
        )

    loaded = registry.load(digest)

    assert loaded.entity_resolution_candidates == ()
    assert loaded.spatial_regions == ()

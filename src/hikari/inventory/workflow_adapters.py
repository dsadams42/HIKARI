"""Typed workflow bindings for the bounded inventory services."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from typing import Any, Callable, Generic, Protocol, TypeVar
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from hikari.acquisition.base import AcquisitionProvider
from hikari.acquisition.codex_web import CodexWebSearchProvider
from hikari.acquisition.firecrawl import FirecrawlProvider
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.inventory.audit import AuditPolicy, audit_inventory
from hikari.inventory.boundaries import BoundaryPolicy, compare_boundary_releases
from hikari.inventory.brief import build_acquisition_brief
from hikari.inventory.catalog import load_catalog
from hikari.inventory.coverage import CoveragePlan, plan_coverage
from hikari.inventory.feasibility import FeasibilityPolicy, assess_feasibility
from hikari.inventory.tables import read_json


class OperatorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class ReviewedRunReference(OperatorConfig):
    """A symbolic run identifier resolved inside the authorized workspace."""

    run_id: str = Field(max_length=160, pattern=IDENTIFIER_PATTERN)


class CoveragePlanningConfig(OperatorConfig):
    limit: int = Field(default=5, strict=True, ge=1, le=20)


class AcquisitionBriefConfig(OperatorConfig):
    gap_id: str | None = Field(default=None, pattern=r"^gap-[a-f0-9]{20}$")
    source_limit: int = Field(default=3, strict=True, ge=1, le=3)


_Config = TypeVar("_Config", bound=BaseModel)
_InputConfig = TypeVar("_InputConfig", bound=BaseModel, contravariant=True)


@dataclass(frozen=True)
class ArtifactPayload:
    content: bytes
    media_type: str


class _Handler(Protocol[_InputConfig]):
    def __call__(
        self, config: _InputConfig, inputs: Mapping[str, Path], *, workspace: Path,
        provider: AcquisitionProvider | None,
    ) -> dict[str, bytes | ArtifactPayload]: ...


@dataclass(frozen=True)
class OperatorDefinition(Generic[_Config]):
    capability_id: str
    version: str
    config_model: type[_Config]
    inputs: Mapping[str, tuple[str, ...]]
    outputs: Mapping[str, str]
    _handler: _Handler[_Config] | None = field(repr=False)
    optional_inputs: frozenset[str] = frozenset()
    requires_provider: bool = False
    reasoning_handler: Callable[[_Config, Mapping[str, Path], ReasoningBackend], dict[str, bytes]] | None = field(
        default=None, repr=False,
    )

    def __post_init__(self) -> None:
        if (self._handler is None) == (self.reasoning_handler is None):
            raise ValueError("An operator needs exactly one execution handler.")
        object.__setattr__(self, "inputs", MappingProxyType(dict(self.inputs)))
        object.__setattr__(self, "outputs", MappingProxyType(dict(self.outputs)))

    def execute(
        self, config: _Config, inputs: Mapping[str, Path], *, workspace: Path,
        provider: AcquisitionProvider | None, reasoner: ReasoningBackend | None = None,
    ) -> dict[str, bytes | ArtifactPayload]:
        if not isinstance(config, self.config_model):
            raise TypeError(f"{self.capability_id} requires a validated {self.config_model.__name__} configuration.")
        missing = self.inputs.keys() - self.optional_inputs - inputs.keys()
        unexpected = inputs.keys() - self.inputs.keys()
        if missing or unexpected:
            raise ValueError(f"Invalid ports for {self.capability_id}. Missing {sorted(missing)}. Unexpected {sorted(unexpected)}.")
        if self.requires_provider and provider is None:
            raise ValueError(f"{self.capability_id} requires an explicitly authorized acquisition provider.")
        if self.reasoning_handler is not None:
            if reasoner is None:
                raise ValueError(f"{self.capability_id} requires an explicitly authorized reasoning backend.")
            artifacts = self.reasoning_handler(config, inputs, reasoner)
        else:
            assert self._handler is not None
            artifacts = self._handler(config, inputs, workspace=workspace, provider=provider)
        if artifacts.keys() != self.outputs.keys():
            raise RuntimeError(f"{self.capability_id} returned artifacts outside its output contract.")
        return artifacts


def load_reviewed_run_reference(path: Path) -> ReviewedRunReference:
    payload, _ = read_json(path)
    return ReviewedRunReference.model_validate(payload)


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _policy_digest(policy: BaseModel) -> str:
    return hashlib.sha256(_json_bytes(policy.model_dump(mode="json"))).hexdigest()


def _audit(
    config: AuditPolicy, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    reference = load_reviewed_run_reference(inputs["reviewed_run"])
    report = audit_inventory(
        inputs["inventory"], config, workspace=workspace, run_id=reference.run_id,
    ).model_dump(mode="json")
    return {"report": _json_bytes({**report, "policy_sha256": _policy_digest(config)})}


def _coverage(
    config: CoveragePlanningConfig, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    plan = plan_coverage(inputs["coverage_summary"], limit=config.limit)
    return {"plan": _json_bytes(plan.model_dump(mode="json"))}


def _acquisition_mode(provider: AcquisitionProvider | None) -> str:
    if isinstance(provider, ReplayAcquisitionProvider):
        return "replay"
    if isinstance(provider, CodexWebSearchProvider):
        if provider.config.external_transfer_authorized and provider.config.allowed_domains:
            return "codex_web"
        raise ValueError("Codex web mode requires explicit external transfer approval and an allowed domain.")
    if isinstance(provider, FirecrawlProvider) and provider.config.external_transfer_authorized:
        return "firecrawl"
    raise ValueError("Supply an authorized acquisition provider with search and retrieval.")


def _brief(
    config: AcquisitionBriefConfig, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    mode = _acquisition_mode(provider)
    assert provider is not None
    plan, plan_digest = read_json(inputs["plan"])
    target = CoveragePlan.model_validate(plan).select(config.gap_id)
    catalog = load_catalog(
        [inputs["source_export"]] if "source_export" in inputs else [],
        inputs.get("holdings"),
        [inputs["probe_output"]] if "probe_output" in inputs else [],
    )
    relative_archive = Path("inventory-research") / f"workflow-{uuid4().hex}"
    root = workspace.resolve()
    archive = (root / relative_archive).resolve()
    if not archive.is_relative_to(root):
        raise ValueError("The acquisition archive resolves outside the workflow workspace.")
    budget = provider.budget
    requests_before = budget.requests
    results_before = budget.results
    with budget.limit(requests=3 + config.source_limit, results=27, bytes_=2 * 1024 * 1024):
        report = build_acquisition_brief(
            target, provider=provider, catalog=catalog, archive=archive, mode=mode, source_limit=config.source_limit,
        )
    return {"brief": _json_bytes({
        **report,
        "archive": relative_archive.as_posix(),
        "plan_sha256": plan_digest,
        "requests": budget.requests - requests_before,
        "results_seen": budget.results - results_before,
    })}


def _boundaries(
    config: BoundaryPolicy, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    report = compare_boundary_releases(inputs["baseline"], inputs["candidate"], config).model_dump(mode="json")
    return {
        "report": _json_bytes({**report, "policy_sha256": _policy_digest(config)}),
        "staged_layer": _json_bytes(report["staged_layer"]),
        "crosswalk": _json_bytes(report["crosswalk"]),
    }


def _feasibility(
    config: FeasibilityPolicy, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    # Repository citation checks need an explicitly authorized reference scope.
    with TemporaryDirectory(prefix="hikari-feasibility-policy-") as temporary:
        policy = Path(temporary) / "policy.json"
        policy.write_bytes(_json_bytes(config.model_dump(mode="json")))
        report = assess_feasibility(policy, inputs["evidence"])
    return {"report": _json_bytes(report.model_dump(mode="json"))}


INVENTORY_OPERATORS: Mapping[str, OperatorDefinition[Any]] = MappingProxyType({
    "inventory_audit": OperatorDefinition(
        "inventory_audit", "1.0.0", AuditPolicy,
        {"inventory": ("scientific_dataset",), "reviewed_run": ("reviewed_observations",)},
        {"report": "scientific_audit"}, _audit,
    ),
    "inventory_coverage_planning": OperatorDefinition(
        "inventory_coverage_planning", "1.0.0", CoveragePlanningConfig,
        {"coverage_summary": ("coverage_summary",)}, {"plan": "coverage_plan"}, _coverage,
    ),
    "inventory_acquisition_brief": OperatorDefinition(
        "inventory_acquisition_brief", "1.0.0", AcquisitionBriefConfig,
        {
            "plan": ("coverage_plan",), "source_export": ("source_catalog",),
            "holdings": ("holdings_catalog",), "probe_output": ("resource_probe",),
        },
        {"brief": "acquisition_brief"}, _brief,
        optional_inputs=frozenset({"source_export", "holdings", "probe_output"}), requires_provider=True,
    ),
    "boundary_release_comparison": OperatorDefinition(
        "boundary_release_comparison", "1.0.0", BoundaryPolicy,
        {"baseline": ("geographic_dataset",), "candidate": ("geographic_dataset",)},
        {"report": "dataset_comparison_report", "staged_layer": "geographic_dataset", "crosswalk": "geographic_crosswalk"},
        _boundaries,
    ),
    "evidence_feasibility_assessment": OperatorDefinition(
        "evidence_feasibility_assessment", "1.0.0", FeasibilityPolicy,
        {"evidence": ("feasibility_evidence",)}, {"report": "feasibility_report"}, _feasibility,
    ),
})

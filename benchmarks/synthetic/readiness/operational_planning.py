"""Compare collection strategies on fictional evidence with actual bounded Codex planning."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from hikari.acquisition.models import AcquisitionBudget, SearchRequest, SearchResponse
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import ResearchApplication
from hikari.backends.base import ReasoningBackend
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.backends.mock import MockReasoningBackend
from hikari.collection.models import CollectionBudget, CollectionStrategy
from hikari.collection.service import CollectionCoordinator
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import AgentDefinition, ReasoningRequest
from hikari.coverage.models import CoverageObjective
from hikari.discovery.service import DiscoveryObjective
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.models import ProjectPackage
from hikari.transformations.models import DeclarativeRule, RuleApplicability, RuleOperator
from hikari.validation.models import ScientificValidationPolicy


NUMERATOR_URI = "https://official.example/numerator"
DENOMINATOR_URI = "https://official.example/denominator"
NUMERATOR_TEXT = "Fictional District Quill, 2025 eligible-resident population: 12 enrolled."
DENOMINATOR_TEXT = "Fictional District Quill, 2025 eligible-resident population: 30 eligible."
TASK = ScientificTask(
    task_id="quill-enrollment-2025",
    objective=(
        "Calculate the 2025 enrollment fraction for the eligible-resident population of fictional District Quill. "
        "An intake bulletin lists enrollments. A municipal eligibility register or resident roll may list the denominator."
    ),
    parameters={},
)


class _ControlledCorpus(ReplayAcquisitionProvider):
    """Use preregistered lexical routes to a pair of immutable synthetic snapshots."""

    def search(self, request: SearchRequest) -> SearchResponse:
        query = request.query.casefold().replace("_", "-")
        if "eligible" in query:
            terms = ("register", "roll", "roster", "census", "yearbook", "demographic")
            uri = DENOMINATOR_URI if any(re.search(rf"\b{term}\b", query) for term in terms) else None
        else:
            uri = NUMERATOR_URI
        rows = [{"uri": uri, "title": request.query, "snippet": self.fixture["documents"][uri]["content"]}] if uri else []
        self.fixture["searches"][request.query] = rows
        return super().search(request)


def _package() -> ProjectPackage:
    return ProjectPackage(
        package_version="1.0.0", project_id="quill-enrollment", name="Synthetic enrollment",
        objective=TASK.objective,
        required_capabilities=("evidence_extraction", "evidence_synthesis", "scientific_validation", "coverage_assessment"),
        ontology={"entity_types": ["district"], "attributes": ["enrolled", "eligible", "enrollment_fraction"]},
        output_schema={"type": "object", "properties": {
            key: {"type": "number"} for key in ("enrolled", "eligible", "enrollment_fraction")
        }},
        agents=(AgentDefinition(
            agent_id="extractor", purpose="Read explicit fictional counts.", instructions="Preserve cited counts.",
            capabilities=("evidence_extraction",), completion_criteria=("Expose all reported counts.",),
        ),),
        declarative_rules=(DeclarativeRule(
            rule_id="enrollment-fraction", version="1.0.0", operator=RuleOperator.RATIO,
            input_attribute_ids=("enrolled", "eligible"), output_attribute_id="enrollment_fraction",
            applicability=RuleApplicability(matching_fields=("temporal_context.period", "scientific_context.population")),
        ),),
        validation_policy=ScientificValidationPolicy(
            policy_id="evidence-support", version="1.0.0", semantic_validation_required=False,
        ),
        coverage_objective=CoverageObjective(
            required_entities=("district-quill",), required_attributes=("enrollment_fraction",),
            derivation_components={"enrollment_fraction": ("enrolled", "eligible")},
        ),
    )


def _extract(request: ReasoningRequest) -> dict[str, object]:
    observations = []
    for fragment in request.context["evidence_fragments"]:
        for marker, attribute, value in (("12 enrolled", "enrolled", "12"), ("30 eligible", "eligible", "30")):
            if marker not in fragment["content"]:
                continue
            observations.append({
                "observation_id": attribute, "entity_id": "district-quill", "entity_type": "district",
                "entity_label": "District Quill", "attribute_id": attribute, "value_json": value,
                "unit": "", "evidence_fragment_ids": [fragment["fragment_id"]], "missing_reason": "", "conflict_group": "",
                "geographic_context_json": json.dumps({"region": "District Quill"}),
                "temporal_context_json": json.dumps({"period": "2025"}),
                "scientific_context_json": json.dumps({"population": "eligible residents"}),
            })
    return {"observations": observations}


def run_comparison(workspace: Path, backend: ReasoningBackend) -> dict[str, object]:
    workspace.mkdir(parents=True, exist_ok=False)
    corpus = workspace / "replay-corpus.json"
    corpus.write_text(json.dumps({"searches": {}, "documents": {
        NUMERATOR_URI: {"media_type": "text/plain", "content": NUMERATOR_TEXT},
        DENOMINATOR_URI: {"media_type": "text/plain", "content": DENOMINATOR_TEXT},
    }}, indent=2), encoding="utf-8")
    package = _package()
    results = {}
    for strategy in CollectionStrategy:
        root = workspace / strategy.value
        provider = _ControlledCorpus(corpus, cache_root=root / "acquisition", budget=AcquisitionBudget(
            max_requests=10, max_results=8, max_bytes=100_000,
        ))
        registry = PackageLifecycleRegistry(Database(root / "lifecycle.sqlite3"))
        digest = registry.register(package).package_digest
        decision = {"actor": "synthetic-benchmark", "rationale": "Confirmed the fictional evidence scope and ratio for this comparison."}
        registry.validate(digest, **decision)
        registry.mark_executable(digest, available_capabilities=set(package.required_capabilities), **decision)
        registry.approve(digest, **decision)
        registry.select_for_execution(digest, **decision)
        application = ResearchApplication(root, extraction_backend=MockReasoningBackend(_extract), lifecycle_registry=registry)
        run = CollectionCoordinator(application, planning_backend=backend).start(
            package, TASK, provider=provider,
            objective=DiscoveryObjective(scientific_need=TASK.objective, terminology=("district-quill enrollment",), max_selected_sources=1),
            collection_id="synthetic-operational-comparison", approval=ExecutionApproval.APPROVED,
            budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=5, max_reasoning_calls=5, max_tool_calls=0),
            strategy=strategy,
        )
        observations = application.observations()
        (root / "collection.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
        validations = [records[-1] for item in observations
                       if (records := application.repository.validations_for(item.observation_id))]
        rule_abstentions = []
        for round_record in run.rounds:
            if round_record.workflow_run_id is None:
                continue
            workflow = application.workflow_store.get_run(round_record.workflow_run_id)
            synthesis = workflow.operations.get("evidence-synthesis")
            if synthesis is not None and synthesis.output is not None:
                rule_abstentions.extend(synthesis.output.get("rule_abstentions", []))
        results[strategy.value] = {
            "package_digest": run.package_digest,
            "stop_reason": run.stop_reason, "reasoning_calls": run.reasoning_calls,
            "acquisition_requests": run.acquisition_requests, "acquisition_bytes": run.acquisition_bytes,
            "planning_decisions": [item.model_dump(mode="json") for item in run.planning_decisions],
            "rounds": [{"queries": item.queries, "sources": item.acquired_source_uris, "gaps": [
                gap.model_dump(mode="json") for gap in item.coverage_report.gaps
            ]} for item in run.rounds],
            "observations": [{"attribute": item.attribute_id, "value": item.value,
                              "evidence_fragments": item.evidence_fragment_ids} for item in observations],
            "validated_drafts": sum(item.scientific_outcome == "supported_draft" for item in validations),
            "unsupported_outputs": sum(item.scientific_outcome != "supported_draft" for item in validations),
            "rule_abstentions": rule_abstentions,
            "derived_enrollment_fraction": [item.value for item in observations if item.attribute_id == "enrollment_fraction"],
        }
    report = {"synthetic": True, "mock_extraction_in_both_arms": True, "results": results}
    (workspace / "comparison.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--authorize-synthetic-codex", action="store_true", required=True)
    parser.add_argument("--model")
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    backend = CodexCliBackend(CodexCliConfig(
        scratch_root=workspace.parent / f"{workspace.name}-scratch",
        external_transfer_authorized=args.authorize_synthetic_codex,
        timeout_seconds=100, model=args.model,
    ))
    print(json.dumps(run_comparison(workspace, backend), indent=2))


if __name__ == "__main__":
    main()

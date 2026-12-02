import json

import pytest

from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.collection.models import CollectionBudget, CollectionRunState, CollectionStrategy
from hikari.collection.service import CollectionCoordinator
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.discovery.service import DiscoveryObjective
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage


def _package(*, evolving=False):
    return ProjectPackage.model_validate({
        "project_id": "survey", "package_version": "0.1.0", "name": "Fictional survey",
        "objective": "Calculate the rate for one defined survey population.",
        "ontology": {}, "required_capabilities": [
            "evidence_extraction", "evidence_synthesis", "scientific_validation", "coverage_assessment",
        ],
        "output_schema": {"type": "object", "properties": {
            name: {"type": "number"} for name in ("cases", "eligible", "rate", "index", "days")
        }},
        "agents": [{
            "agent_id": "extractor", "purpose": "Extract reported survey inputs", "instructions": "Cite the report",
            "capabilities": ["evidence_extraction"], "completion_criteria": ["Review all results"],
        }],
        "declarative_rules": [
            {"rule_id": "compute-index", "version": "1.0.0", "operator": "multiply",
             "input_attribute_ids": ["rate", "days"], "output_attribute_id": "index"},
            {
                "rule_id": "compute-rate", "version": "1.0.0", "operator": "ratio",
                "input_attribute_ids": ["cases", "eligible"], "output_attribute_id": "rate",
                "applicability": {"matching_fields": ["scientific_context.population", "temporal_context.period"]},
            },
        ],
        "coverage_objective": {
            "required_entities": ["site"], "required_attributes": ["rate", "days"] if evolving else ["rate"],
            "derivation_components": {"rate": ["cases", "eligible"]},
        },
        "validation_policy": {
            "policy_id": "survey-policy", "version": "1.0.0", "semantic_validation_required": False,
        },
    })


def _scenario(
    tmp_path, package, first, second, *, collection_id="survey-run", paused=False,
    second_query=None, assisted=False,
):
    requests = []

    def extract(request):
        requests.append(request)
        observations = []
        for fragment in request.context["evidence_fragments"]:
            for line in fragment["content"].splitlines():
                attribute, value, population, *year = line.split()
                observations.append({
                    "observation_id": attribute, "entity_id": "site", "entity_type": "survey",
                    "entity_label": "Fictional Site", "attribute_id": attribute, "value_json": value,
                    "unit": "", "evidence_fragment_ids": [fragment["fragment_id"]], "missing_reason": "",
                    "conflict_group": "", "geographic_context_json": "{}",
                    "scientific_context_json": json.dumps({"population": population}),
                    "temporal_context_json": json.dumps({"year": int(year[0])} if year else {"period": "2025"}),
                })
        return {"observations": observations}

    if second_query is None:
        second_query = (
            "survey eligible site resident register official report"
            if assisted else "survey eligible site official report"
        )
    first_uri, second_uri = (f"https://evidence.example/{collection_id}/{i}" for i in (1, 2))
    corpus = tmp_path / f"{collection_id}.json"
    corpus.write_text(json.dumps({
        "searches": {
            "survey official report": [{"uri": first_uri, "title": "survey"}],
            second_query: [{"uri": second_uri, "title": second_query}],
        },
        "documents": {
            uri: {"media_type": "text/plain", "content": content}
            for uri, content in ((first_uri, first), (second_uri, second))
        },
    }), encoding="utf-8")
    provider = ReplayAcquisitionProvider(
        corpus, cache_root=tmp_path / f"{collection_id}-cache",
        budget=AcquisitionBudget(max_requests=8, max_results=8, max_bytes=80_000),
    )
    workspace = tmp_path / "workspace"
    registry = PackageLifecycleRegistry(Database(workspace / "lifecycle.sqlite3"))
    digest = package_digest(package)
    try:
        registry.describe(digest)
    except KeyError:
        registry.register(package)
        registry.validate(digest, actor="scientist", rationale="Reviewed synthetic protocol.")
        registry.mark_executable(digest, available_capabilities=set(package.required_capabilities),
                                 actor="scientist", rationale="Checked the synthetic rules.")
        registry.approve(digest, actor="scientist", rationale="Approve the fictional recurring survey.")
        registry.select_for_execution(digest, actor="scientist", rationale="Use the same version for both task instances.")
    app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(extract), lifecycle_registry=registry)
    def plan(request):
        gap = request.context["eligible_gaps"][0]
        return {
            "action": "search", "gap_id": gap["gap_id"], "capability": "information_discovery",
            "search_terms": ["resident register"], "observation_ids": [],
            "rationale": "The register may contain the eligible resident count.",
            "expected_contribution": "Find the approved denominator.",
        }

    coordinator = CollectionCoordinator(app, planning_backend=MockReasoningBackend(plan) if assisted else None)
    run = coordinator.start(
        package, ScientificTask(task_id=collection_id, objective=package.objective, parameters={}),
        provider=provider, objective=DiscoveryObjective(scientific_need=package.objective, terminology=("survey",)),
        collection_id=collection_id, approval=ExecutionApproval.APPROVED,
        budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=8, max_reasoning_calls=8, max_tool_calls=0),
        max_rounds_per_call=1 if paused else None,
        strategy=CollectionStrategy.REASONING_ASSISTED if assisted else CollectionStrategy.DETERMINISTIC,
    )
    return app, coordinator, provider, run, requests


@pytest.mark.parametrize("denominator_population", ["residents", "visitors"])
def test_collection_targets_missing_operand_and_binds_only_compatible_rounds(tmp_path, denominator_population):
    package = _package()
    app, coordinator, provider, run, requests = _scenario(
        tmp_path, package, "cases 2 residents", f"eligible 5 {denominator_population}", paused=True,
    )
    gap = next(gap for gap in run.rounds[0].coverage_report.gaps if gap.kind.value == "missing_derivation_component")
    assert gap.missing_attribute_ids == ("eligible",)
    run = coordinator.resume(run.collection_id, provider=provider)
    assert run.rounds[1].queries == ("survey eligible site official report",)
    need, = run.rounds[1].objective.derivation_needs
    assert (need.derived_attribute_id, need.missing_attribute_ids, need.entity_id) == ("rate", ("eligible",), "site")
    assert need.known_context == {"period": "2025", "population": "residents"}
    current = {obs.attribute_id: obs for obs in app.observations()}
    assert len(requests) == 2
    assert requests[-1].context["collection_working_state"]["known_entities"] == ["site"]
    if denominator_population == "visitors":
        assert "rate" not in current
        assert run.state != CollectionRunState.COMPLETED
        assert any(issue["rule_id"] == "compute-rate" for issue in run.rounds[1].working_state.rule_abstentions)
        return
    assert run.state == CollectionRunState.COMPLETED
    assert current["rate"].value == pytest.approx(0.4)
    derivation = app.repository.derivation_for_output(current["rate"].observation_id)
    assert derivation.input_observation_ids == (current["cases"].observation_id, current["eligible"].observation_id)
    assert set(derivation.evidence_fragment_ids) == {
        fragment_id for key in ("cases", "eligible") for fragment_id in current[key].evidence_fragment_ids
    }
    assert {app.repository.get_observation_context(oid).workflow_run_id for oid in derivation.input_observation_ids} == {
        run.rounds[0].workflow_run_id, run.rounds[1].workflow_run_id,
    }
    assert coordinator.resume(run.collection_id, provider=provider) == run
    assert len(app.observations()) == 3
    rate_id = current["rate"].observation_id
    accepted = app.review.accept(rate_id, reviewer_id="scientist", rationale="Accepted the first calculation.")
    app.review.reject(current["eligible"].observation_id, reviewer_id="scientist", rationale="Denominator later withdrawn.")
    assert app.review.history(rate_id) == (accepted,)
    assert app.review.status(rate_id).value == "deferred"


def test_evolving_evidence_preserves_review_and_invalidates_dependent_output(tmp_path):
    app, coordinator, provider, run, _requests = _scenario(
        tmp_path, _package(evolving=True), "cases 2 residents\neligible 5 residents",
        "cases 3 residents\ndays 4 residents", paused=True, second_query="survey days site official report",
    )
    original = {obs.attribute_id: obs for obs in app.observations()}
    accepted = app.review.accept(original["rate"].observation_id, reviewer_id="scientist", rationale="Initial report.")
    run = coordinator.resume(run.collection_id, provider=provider)
    assert {obs.value for obs in app.observations() if obs.attribute_id == "cases"} == {2, 3}
    assert app.review.history(original["rate"].observation_id) == (accepted,)
    assert app.review.status(original["rate"].observation_id).value == "deferred"
    revalidation = set(run.rounds[1].working_state.revalidation_required_ids)
    assert revalidation == {
        original["rate"].observation_id,
        *(obs.observation_id for obs in app.observations() if obs.attribute_id == "cases"),
    }
    assert run.state != CollectionRunState.COMPLETED
    assert {obs.attribute_id for obs in app.observations()} == {"cases", "eligible", "rate", "days"}
    output = tmp_path / "export"
    app.export(output, workflow_run_id=run.rounds[0].workflow_run_id)
    assert json.loads((output / "accepted.json").read_text()) == []
    assert json.loads((output / "unresolved.json").read_text())[0]["rate"] == pytest.approx(0.4)


def test_recurring_collections_keep_working_state_and_multi_stage_derivations_separate(tmp_path):
    package = _package()
    for key, first, second, rate in (
        ("north", "cases 2 residents", "eligible 5 residents\ndays 4 residents", 0.4),
        ("south", "cases 6 residents", "eligible 8 residents\ndays 2 residents", 0.75),
    ):
        app, _, _, run, _ = _scenario(tmp_path, package, first, second, collection_id=key, assisted=key == "south")
        assert run.state == CollectionRunState.COMPLETED
        assert run.package_digest == package_digest(package)
        assert bool(run.planning_decisions) is (key == "south")
        observations = {obs.attribute_id: obs for obs in app.repository.list_observations(
            workflow_run_id=run.rounds[-1].workflow_run_id
        )}
        assert observations["rate"].value == pytest.approx(rate)
        assert observations["index"].value == pytest.approx(rate * (4 if key == "north" else 2))
        for output in (observations["rate"], observations["index"]):
            derivation = app.repository.derivation_for_output(output.observation_id)
            assert all(app.repository.get_observation_context(oid).workflow_run_id.startswith(key + "-")
                       for oid in derivation.input_observation_ids)


def test_compiler_rejects_cyclic_scientific_rule_dependencies():
    package = _package()
    index_rule, rate_rule = package.declarative_rules
    package = package.model_copy(update={
        "declarative_rules": (index_rule, rate_rule.model_copy(update={"input_attribute_ids": ("index", "eligible")})),
    })
    result = ProjectExecutionCompiler(default_capability_registry()).compile(
        package, ScientificTask(task_id="test-cycle", objective=package.objective, parameters={}),
        approval=ExecutionApproval.APPROVED,
    )
    assert result.workflow is None
    assert any("cyclic attribute dependency" in error for error in result.report.errors)


def test_collection_rejects_incompatible_periods_even_if_source_keys_differ(tmp_path):
    package = _package()
    index_rule, rate_rule = package.declarative_rules
    rule = rate_rule.model_copy(update={
        "applicability": rate_rule.applicability.model_copy(update={"matching_fields": ("scientific_context.population",)}),
    })
    package = package.model_copy(update={"declarative_rules": (index_rule, rule)})
    app, _, _, run, _ = _scenario(tmp_path, package, "cases 2 residents", "eligible 5 residents 2021")
    assert not any(item.attribute_id == "rate" for item in app.observations())
    assert run.state != CollectionRunState.COMPLETED
    assert any("incompatible scientific scope" in " ".join(issue["reasons"])
               for issue in run.rounds[-1].working_state.rule_abstentions)


def test_collection_resume_cannot_change_guided_evidence_route(tmp_path):
    class LiveProvider(ReplayAcquisitionProvider):
        evidence_route = "codex-web"

    package = _package().model_copy(update={"extensions": {"scientific_intent": {"evidence_modes": ["replay"]}}})
    _, coordinator, _, run, _ = _scenario(tmp_path, package, "cases 2 residents", "eligible 5 residents", paused=True)
    provider = LiveProvider(tmp_path / "survey-run.json", cache_root=tmp_path / "other-cache",
                            budget=AcquisitionBudget(max_requests=4, max_results=4, max_bytes=5000))
    with pytest.raises(ValueError, match="does not permit"):
        coordinator.resume(run.collection_id, provider=provider)
    assert provider.budget.requests == 0


def test_switching_active_package_blocks_assisted_resume_before_reasoning(tmp_path):
    package = _package()
    app, coordinator, provider, run, _ = _scenario(
        tmp_path, package, "cases 2 residents", "eligible 5 residents", paused=True, assisted=True,
    )
    registry = app.lifecycle_registry
    assert registry is not None
    replacement = package.model_copy(update={"package_version": "0.2.0"})
    digest = package_digest(replacement)
    registry.register(replacement)
    registry.validate(digest, actor="scientist", rationale="Validate another package version.")
    registry.mark_executable(digest, available_capabilities=set(replacement.required_capabilities),
                             actor="scientist", rationale="Checked the synthetic rules.")
    registry.approve(digest, actor="scientist", rationale="Approve version two.")
    registry.select_for_execution(digest, actor="scientist", rationale="Select version two.")
    stopped = coordinator.resume(run.collection_id, provider=provider)
    assert stopped.stop_reason == "package_authorization_changed"
    assert stopped.planning_decisions == ()
    assert stopped.reasoning_calls == 1
    assert len(stopped.rounds) == 1 and provider.budget.requests == 2

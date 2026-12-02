from __future__ import annotations

import runpy
from pathlib import Path

from hikari.backends.mock import MockReasoningBackend
from hikari.collection.models import CollectionBudget, CollectionRun, CollectionStrategy
from hikari.collection.planning import OperationalAction, PlanningObservation, plan_follow_up
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.coverage.models import CoverageGap, CoverageGapKind
from hikari.discovery.service import DiscoveryObjective


OBJECTIVE = DiscoveryObjective(scientific_need="Find eligible residents.", terminology=("eligible residents",))
GAP = CoverageGap(
    gap_id="missing-eligible", kind=CoverageGapKind.MISSING_DERIVATION_COMPONENT,
    priority=100, entity_id="district-a", attribute_id="ratio", target="ratio:eligible",
    description="The district denominator is missing.", follow_up_objective="Find eligible residents.",
)


def _run(strategy=CollectionStrategy.REASONING_ASSISTED, **updates):
    return CollectionRun(
        collection_id="collection-a", project_id="demo", package_digest="a" * 64,
        package_content={"package_version": "1.0.0"},
        task=ScientificTask(task_id="task-a", objective="Measure enrollment ratio.", parameters={}),
        discovery_objective=OBJECTIVE, approval=ExecutionApproval.APPROVED,
        budget=CollectionBudget(max_rounds=3, max_follow_up_objectives=3, max_reasoning_calls=3, max_tool_calls=0),
        strategy=strategy, **updates,
    )


def _search(**updates):
    return {
        "action": "search", "gap_id": GAP.gap_id, "capability": "information_discovery",
        "search_terms": ["eligibility register"], "observation_ids": ["numerator"],
        "rationale": "The register may contain the denominator.", "expected_contribution": "One candidate denominator.",
    } | updates


def _observation():
    return PlanningObservation(
        observation_id="numerator", entity_id="district-a", attribute_id="enrolled",
        evidence_fragment_ids=("source-fragment",), disposition="supported_draft",
        context={"period": "2025", "population": "eligible residents", "api_key": "example-secret"},
    )


def test_planner_requests_bounded_purpose_specific_context_and_returns_admissible_search():
    requests = []

    def reason(request):
        requests.append(request)
        return _search()

    decision = plan_follow_up(MockReasoningBackend(reason), _run(), (GAP,), OBJECTIVE, scientific_context=(_observation(),))
    assert decision is not None
    assert decision.action is OperationalAction.SEARCH
    assert decision.search_terms == ("eligibility register",)
    assert decision.minimum_acquisition_requests == 2
    assert decision.authorization == "configured_acquisition_provider"
    assert decision.observation_ids == ("numerator",)
    assert decision.reasoning_usage.reasoning_calls == 1
    assert requests[0].available_tools == ()
    assert requests[0].budget.max_reasoning_calls == 1
    assert requests[0].context["scientific_context"][0]["evidence_fragment_ids"] == ["source-fragment"]
    assert "example-secret" not in str(decision.model_dump())
    assert requests[0].context == decision.request_context


def test_disabled_or_exhausted_planner_spends_no_call():
    def unexpected(_request):
        raise AssertionError("planner should not be called")

    backend = MockReasoningBackend(unexpected)
    assert plan_follow_up(backend, _run(CollectionStrategy.DETERMINISTIC), (GAP,), OBJECTIVE) is None
    assert plan_follow_up(backend, _run(reasoning_calls=3), (GAP,), OBJECTIVE) is None
    assert plan_follow_up(backend, _run(acquisition_requests=29), (GAP,), OBJECTIVE) is None
    unapproved = _run().model_copy(update={"approval": ExecutionApproval.UNAPPROVED})
    assert plan_follow_up(backend, unapproved, (GAP,), OBJECTIVE) is None
    assert plan_follow_up(backend, _run(), (), OBJECTIVE) is None


def test_disallowed_actions_and_unseen_references_fall_back_without_transferring_terms():
    for updates in (
        {"capability": "arbitrary_shell"}, {"gap_id": "unknown"},
        {"observation_ids": ["unknown"]}, {"search_terms": ["https://new.example/path"]},
        {"search_terms": ["site:outside.example"]},
        {"search_terms": ["register OR private archive"]},
        {"search_terms": ["source-fragment"]},
        {"search_terms": ["source-fragment survey"]},
        {"search_terms": ["outside.example"]},
        {"search_terms": ["Eligible residents"]},
        {"search_terms": ["eligibility register"], "new_package": {}},
    ):
        decision = plan_follow_up(MockReasoningBackend(_search(**updates)), _run(), (GAP,), OBJECTIVE, scientific_context=(_observation(),))
        assert decision is not None and decision.status == "fallback"
        assert decision.action is None and not decision.search_terms


def test_resuming_a_planned_round_does_not_call_the_model_again():
    backend = MockReasoningBackend(_search())
    initial = plan_follow_up(backend, _run(), (GAP,), OBJECTIVE, scientific_context=(_observation(),))
    assert initial is not None
    run = _run(reasoning_calls=1, planning_decisions=(initial,))
    assert plan_follow_up(backend, run, (GAP,), OBJECTIVE) is None


def test_the_attempt_is_recordable_before_a_reasoning_backend_failure():
    attempts = []

    def fail(request):
        assert attempts[0].request_id == request.request_id
        assert attempts[0].failure_reason == "planning_attempt_interrupted"
        raise RuntimeError("simulated failure after reservation")

    decision = plan_follow_up(MockReasoningBackend(fail), _run(), (GAP,), OBJECTIVE, reserve_attempt=attempts.append)
    assert decision is not None
    assert decision.request_id == attempts[0].request_id
    assert decision.failure_reason == "reasoning_backend_error"


def test_an_injected_follow_up_contributes_to_a_same_package_replay(tmp_path):
    benchmark = Path(__file__).resolve().parents[2] / "benchmarks/synthetic/readiness/operational_planning.py"
    run_comparison = runpy.run_path(str(benchmark))["run_comparison"]
    planning_calls = []

    def propose(request):
        planning_calls.append(request.request_id)
        gap = request.context["eligible_gaps"][0]
        assert gap["missing_attribute_ids"] == ["eligible"]
        return _search(gap_id=gap["gap_id"], observation_ids=[])

    results = run_comparison(tmp_path / "comparison", MockReasoningBackend(propose))["results"]
    base, assisted = results["deterministic"], results["reasoning_assisted"]
    assert base["package_digest"] == assisted["package_digest"]
    assert base["derived_enrollment_fraction"] == []
    assert assisted["derived_enrollment_fraction"] == [0.4]
    assert assisted["unsupported_outputs"] == 0
    assert len(planning_calls) == len(assisted["planning_decisions"]) == 1
    assert assisted["reasoning_calls"] == base["reasoning_calls"] + 2
    rate = next(item for item in assisted["observations"] if item["attribute"] == "enrollment_fraction")
    assert len(rate["evidence_fragments"]) == 2


def test_injected_clarification_stops_before_another_provider_request(tmp_path):
    benchmark = Path(__file__).resolve().parents[2] / "benchmarks/synthetic/readiness/operational_planning.py"
    run_comparison = runpy.run_path(str(benchmark))["run_comparison"]

    def clarify(request):
        return _search(
            action="request_clarification", capability="human_review", search_terms=[], observation_ids=[],
            gap_id=request.context["eligible_gaps"][0]["gap_id"],
            rationale="Confirm which register the scientist allows.", expected_contribution="A permitted source.",
        )

    assisted = run_comparison(tmp_path / "comparison", MockReasoningBackend(clarify))["results"]["reasoning_assisted"]
    assert assisted["stop_reason"] == "planner_request_clarification"
    assert assisted["acquisition_requests"] == 2
    assert assisted["reasoning_calls"] == 2
    assert len(assisted["rounds"]) == 1

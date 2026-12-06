import json
from pathlib import Path

import pytest

from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.cli import main
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.discovery.service import DiscoveryObjective, EntityDiscoveryTarget, ScientificDiscoveryService
from hikari.initialization.design_review import methods_research_budget
from hikari.initialization.domain_research import PublicResearchScope, collect_domain_sources, assess_domain_research
from hikari.initialization.elicitation import Elicitation, IntakeInput
from hikari.initialization.guided import approve_workflow_candidate, build_guided_workflow
from hikari.initialization.workflow_feasibility import require_candidate_workflow_review, review_candidate_workflow
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry, PackageState
from hikari.projects.loader import load_project_package, package_digest
from test_workflow_feasibility import assessment, plan, step


FIXTURE = Path(__file__).resolve().parents[2] / "benchmarks/synthetic/task_specific_research/stadiums.json"


def scope():
    return PublicResearchScope.model_validate({
        "topic": "stadium capacity", "target_fields": ["capacity"],
        "task_parameter": "country", "publisher_domains": ["venues.example"],
        "localities": [{"place": "Germany", "language": "de", "search_terms": ["Stadion Zuschauerkapazität"]}],
    })


def test_regional_comparison_counts_only_attested_distinct_field_support(tmp_path):
    provider = ReplayAcquisitionProvider(FIXTURE, cache_root=tmp_path, budget=AcquisitionBudget(
        max_requests=10, max_results=10, max_bytes=65000,
    ))
    research = collect_domain_sources(provider, scope(), current_scope=lambda: None)
    sources = {source["uri"]: source["source_id"] for source in research["sources"]}
    judgments = [{"source_id": sources[f"https://venues.example/{name}"], "field": "capacity",
                  "quote": "Station-Arena Zuschauerkapazität 18000.", "reason": "The venue states its capacity."}
                 for name in ("official", "duplicate", "attendance")]
    report, policy = assess_domain_research(research, scope(), judgments)
    assert report["status"] == "verified_replay"
    (regional,) = report["comparisons"]
    assert regional["generic"]["supporting_sources"] == 0
    assert regional["localized"]["supporting_sources"] == 1
    assert regional["generic"]["request_limit"] == regional["localized"]["request_limit"]
    assert regional["selected_arm"] == "localized"
    assert report["rejected_claims"] == 1
    assert provider.budget.requests == 5
    assert policy is not None
    objective = DiscoveryObjective(scientific_need="Review venues", terminology=("venue",))
    localized = policy.apply({"country": "Germany"}, objective)
    assert localized.geographic_constraints == ("Germany",)
    assert localized.regional_terms == ("Stadion Zuschauerkapazität",)
    assert localized.preferred_domains == ("venues.example",)
    with pytest.raises(ValueError, match="research.*France"):
        policy.apply({"country": "France"}, objective)


def test_unavailable_or_unrated_comparison_cannot_clear_research(tmp_path):
    provider = ReplayAcquisitionProvider(FIXTURE, cache_root=tmp_path, budget=AcquisitionBudget(
        max_requests=10, max_results=10, max_bytes=65000,
    ))
    research = collect_domain_sources(provider, scope(), current_scope=lambda: None)
    report, policy = assess_domain_research(research, scope(), [])
    assert report["status"] == "insufficient_evidence"
    assert policy is None


def test_separates_vernacular_scout_and_scores_same_content_consistently(tmp_path):
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    generic = "stadium capacity Germany"
    localized = "Stadion Zuschauerkapazität Germany"
    raw["searches"][generic] = raw["searches"][localized][:1]
    raw["searches"][generic].insert(0, {"uri": "https://other.example/irrelevant"})
    raw["terminology_suggestions"] = {generic: [{"term": "Stadion Zuschauerkapazität", "language": "de",
        "role": "target_measurement", "source_uri": "https://venues.example/official",
        "excerpt": "Station-Arena Stadion Zuschauerkapazität"}]}
    corpus = tmp_path / "shared.json"
    corpus.write_text(json.dumps(raw), encoding="utf-8")
    provider = ReplayAcquisitionProvider(corpus, cache_root=tmp_path / "cache", budget=methods_research_budget(scope()))
    public = scope().model_copy(update={"localities": (scope().localities[0].model_copy(update={"search_terms": ()}),)})
    research = collect_domain_sources(provider, public, current_scope=lambda: None)
    comparison = research["comparisons"][0]
    assert comparison["vocabulary_scout"]["suggestions"][0]["source_uri"] == "https://venues.example/official"
    attempts = [event.request_parameters for event in provider.cache.events() if event.operation == "search"]
    assert ["terminology_seeds" in event for event in attempts] == [True, False, False]
    assert [event["publisher_domains"] for event in attempts] == [["venues.example"]] * 3
    duplicate = next(item for item in research["sources"] if item["uri"].endswith("/duplicate"))
    claim = {"source_id": duplicate["source_id"], "field": "capacity", "quote": duplicate["excerpt"], "reason": "Reported capacity."}
    assessed, _ = assess_domain_research(research, public, [claim])
    assert assessed["comparisons"][0]["generic"]["supporting_sources"] == 1
    assert assessed["comparisons"][0]["localized"]["supporting_sources"] == 1
    assert assessed["comparisons"][0]["selected_arm"] == "generic"
    duplicate.update(representation="model_mediated", web_search_observed=True, citations=[])
    rejected, _ = assess_domain_research(research, public, [claim])
    assert rejected["status"] == "insufficient_evidence"


def test_non_geographic_domain_research_assesses_a_scientific_catalog(tmp_path):
    uri = "https://catalog.example/sensors"
    content = "The archive reports dissolved oxygen in milligrams per litre."
    corpus = tmp_path / "catalog.json"
    corpus.write_text(json.dumps({"searches": {"monitoring sensor catalog official documentation": [{"uri": uri}]},
        "documents": {uri: {"media_type": "text/plain", "content": content}}}), encoding="utf-8")
    public = PublicResearchScope(topic="monitoring sensor catalog", target_fields=("oxygen",), publisher_domains=("catalog.example",))
    provider = ReplayAcquisitionProvider(corpus, cache_root=tmp_path / "cache", budget=methods_research_budget(public))
    research = collect_domain_sources(provider, public, current_scope=lambda: None)
    report, regional_policy = assess_domain_research(research, public, [{
        "source_id": research["sources"][0]["source_id"], "field": "oxygen", "quote": content,
        "reason": "The official catalog describes the reported quantity and unit."}])
    assert report["status"] == "verified_replay" and regional_policy is None
    assert report["domain_search"]["supported_fields"] == ["oxygen"]


def test_scoped_research_reaches_review_and_drives_a_replay_run(tmp_path):
    seen = []
    calls = []

    def respond(request):
        calls.append(request.request_id)
        if "-feasibility-" in request.request_id:
            return plan(step("discover", "information_discovery"), step("fetch", "information_acquisition", "discover"),
                step("parse", "document_parsing", "fetch"), step("read", "evidence_extraction", "parse"), evidence_mode="replay")
        if request.request_id.startswith("methods-"):
            assert request.context["brief"]["intent"]["context"] == "INTERNAL DEMO PROJECT"
            domain = request.context["domain_sources"]
            official = next((item for item in domain["sources"] if item["uri"].endswith(("/official", "/es"))),
                            None) if domain else None
            method_ids = [item["source_id"] for item in request.context["methods_sources"]["sources"]]
            return {"summary": "Use publisher sources and preserve citations.", "domain_summary": "Capacity and attendance differ.",
                "geographic_search": "material", "field_support": [{"source_id": official["source_id"], "field": "capacity",
                "quote": official["excerpt"], "reason": "The quote reports venue capacity."}] if official else [], "modules": [{
                "module_id": "regional-search", "purpose": "Search for reviewed venue capacity.", "capabilities": ["information_discovery"],
                "inputs": ["country"], "outputs": ["Venue capacity"], "failure_behavior": "Leave capacity unknown.",
                "source_ids": [*method_ids, *([official["source_id"]] if official else [])], "checks": [{
                    "check_id": "regional-evidence", "scenario": "A country task runs.", "expected": "Use its scoped search profile."}],
            }]}
        if request.request_id.startswith("formulation-"):
            return {"formulation": {"project_summary": "Record venue capacity.", "scientific_objectives": ["Collect capacity."],
                "target_entities": [{"entity_type": "venue", "description": "An inspected venue."}],
                "attributes": [{"attribute_id": "capacity", "description": "Venue capacity", "json_type": "integer", "required": True}],
                "task_variables": [{"variable_id": "country", "input_path": "country", "description": "Research country", "data_type": "string", "required": True}],
                "source_categories": ["official"], "search_terminology": ["stadium capacity"],
                "evidence_requirements": ["Quote the capacity."], "validation_requirements": ["Verify the reported count."],
                "methodology_alternatives": [{"alternative_id": key, "description": key, "tradeoffs": ["Check provenance."]}
                                             for key in ("publisher", "catalog")],
                "required_capabilities": ["evidence_extraction"]}, "collection_policy": None}
        if request.request_id.startswith("critique-"):
            compiled = request.context["compiled"]
            policy = compiled["execution_policies"].get("regional_discovery_policy")
            seen.append(policy)
            if policy:
                assert request.context["domain_research"]["comparisons"][0]["selected_arm"] == "localized"
                assert "policy:regional_discovery_policy" in request.context["available_references"]
            return {"checks": [{"check_id": "regional-evidence", "disposition": "satisfied", "reason": "Checked the workflow.",
                "references": ["policy:regional_discovery_policy" if policy else "graph:compiled"]}]}
        if request.request_id.startswith("semantic-validation-"):
            return {"supported": True, "outcome": "supported", "reasons": ["The source reports capacity."],
                    "qualifiers_preserved": True, "misleading": False}
        if request.request_id.startswith("extract-"):
            record = request.context["evidence_fragments"][0]
            text = record["content"]
            entity, value = ("Spanish arena", "21000") if "Estadio" in text else ("Station-Arena", "18000")
            assert value in text
            return {"observations": [{"observation_id": "capacity", "entity_id": "arena", "entity_label": entity,
                "entity_type": "venue", "attribute_id": "capacity", "value_json": value, "unit": "", "missing_reason": "",
                "conflict_group": "", "geographic_context_json": "", "evidence_fragment_ids": [record["fragment_id"]]}]}
        return assessment()

    backend = MockReasoningBackend(respond)
    engine = Elicitation(tmp_path / "intake", backend)
    session = engine.start(IntakeInput(project_id="venues", workflow_id="survey", objective="Collect stadium capacity by country.",
                                      context="INTERNAL DEMO PROJECT"))
    session = engine.advance(session.session_id, authorized=True)
    session = engine.set_evidence_route(session.session_id, "replay", revision=session.revision)
    session = engine.assess_feasibility(session.session_id, authorized=True)
    options = dict(project_name="Venues", authorized=True, acknowledge_pilot_assumptions=False, backend=backend)
    without, _ = build_guided_workflow(engine, session.session_id, output=tmp_path / "without", **options)
    assert "Geography affects discovery" in " ".join(review_candidate_workflow(without.package)["blockers"])

    public_scope = scope()
    research = ReplayAcquisitionProvider(FIXTURE, cache_root=tmp_path / "research", budget=methods_research_budget(public_scope))
    outcome, _ = build_guided_workflow(engine, session.session_id, output=tmp_path / "with-research",
        research_provider=research, research_scope=public_scope, **options)
    review = review_candidate_workflow(outcome.package)
    assert require_candidate_workflow_review(outcome.package, review["digest"])
    selector = next(item for item in outcome.package.task_variables if item.input_path == "country")
    assert selector.required and selector.variable_id.startswith("region-selector-")
    assert seen[-1]["profiles"][0]["language"] == "de"
    trace = json.loads((tmp_path / "with-research/induction-review.json").read_text(encoding="utf-8"))
    assert "INTERNAL DEMO PROJECT" not in json.dumps(trace["domain_research"])

    provider = ReplayAcquisitionProvider(FIXTURE, cache_root=tmp_path / "runtime-cache", budget=AcquisitionBudget(
        max_requests=8, max_results=12, max_bytes=65000))
    app = ResearchApplication(tmp_path / "execution", extraction_backend=backend, allow_unregistered_experimental=True)
    objective = DiscoveryObjective(scientific_need="Review venue capacity", terminology=("stadium capacity",))
    with pytest.raises(ValueError, match="research for France"):
        app.execute_discovery(outcome.package, ScientificTask(task_id="other", objective=outcome.package.objective,
            parameters={"country": "France"}), provider=provider, objective=objective, run_id="other",
            approval=ExecutionApproval.EXPERIMENTAL)
    assert provider.budget.requests == 0
    result = app.execute_discovery(outcome.package, ScientificTask(task_id="venue", objective=outcome.package.objective,
        parameters={"country": "Germany"}), provider=provider, objective=objective, run_id="venue",
        approval=ExecutionApproval.EXPERIMENTAL)
    assert result.discovery.queries[0] == "Stadion Zuschauerkapazität Germany"
    assert {item.uri for item in result.discovery.selected} == {"https://venues.example/official", "https://venues.example/duplicate"}
    (found,) = app.observations()
    assert found.value == 18000 and found.evidence_fragment_ids
    report = {"research": trace["domain_research"], "reviewed_binding": seen[-1], "runtime_first_query": result.discovery.queries[0],
              "runtime_value": found.value, "runtime_evidence_fragments": list(found.evidence_fragment_ids),
              "unknown_country_provider_requests": 0}

    registry = PackageLifecycleRegistry(Database(engine.root / "lifecycle.sqlite3"))
    scope_file = tmp_path / "spain.json"
    scope_file.write_text(json.dumps({**public_scope.model_dump(mode="json"),
        "localities": [{"place": "Spain", "language": "es", "search_terms": ["Estadio aforo"]}]}), encoding="utf-8")
    refreshed_dir = tmp_path / "refreshed"
    refresh_command = ["intake", "--workspace", str(engine.root), "build", session.session_id,
        "--project-name", "Venues", "--output", str(refreshed_dir), "--methods-replay", str(FIXTURE),
        "--research-scope", str(scope_file), "--refresh-research-from", str(tmp_path / "with-research"),
        "--authorize-external-transfer"]
    assert main(refresh_command, reasoning_backend=backend) != 0
    assert not refreshed_dir.exists()
    original_digest = approve_workflow_candidate(registry, outcome.package, actor="researcher", rationale="Synthetic pilot",
        pilot=True, workflow_review_digest=review["digest"])
    start = len(calls)
    assert main(refresh_command, reasoning_backend=backend) == 0
    assert {identifier.split("-")[0] for identifier in calls[start:]} == {"methods", "critique"}
    refreshed = load_project_package(refreshed_dir / "project-package.json")
    assert refreshed.model_dump(exclude={"regional_discovery_policy", "extensions", "package_version"}) == outcome.package.model_dump(
        exclude={"regional_discovery_policy", "extensions", "package_version"})
    assert [profile["place"] for profile in seen[-1]["profiles"]] == ["Germany", "Spain"]
    child = registry.describe(package_digest(refreshed))
    assert child.parent_digest == original_digest and child.state is PackageState.CANDIDATE
    assert registry.active(outcome.package.project_id).package_digest == original_digest
    after_review = review_candidate_workflow(refreshed)
    approved = approve_workflow_candidate(registry, refreshed, actor="researcher", rationale="Inspected the new search",
        pilot=True, workflow_review_digest=after_review["digest"])
    assert registry.active(outcome.package.project_id).package_digest == approved
    research_app = ResearchApplication(tmp_path / "execution-spain", extraction_backend=backend, allow_unregistered_experimental=True)
    result_spain = research_app.execute_discovery(refreshed, ScientificTask(task_id="spanish-venue", objective=refreshed.objective,
        parameters={"country": "Spain"}), provider=ReplayAcquisitionProvider(FIXTURE, cache_root=tmp_path / "runtime-cache-spain",
        budget=AcquisitionBudget(max_requests=8, max_results=12, max_bytes=65000)), objective=objective,
        run_id="spanish-venue", approval=ExecutionApproval.EXPERIMENTAL)
    (observation_spain,) = research_app.observations()
    assert result_spain.discovery.queries[0] == "Estadio aforo Spain"
    assert observation_spain.value == 21000 and observation_spain.evidence_fragment_ids
    entity = EntityDiscoveryTarget(entity_id="arena", label="Estadio Central")
    scoped_followup = refreshed.regional_discovery_policy.apply({"country": "Spain"}, DiscoveryObjective(
        scientific_need="Fill the missing capacity", terminology=("capacity",), entity_target=entity))
    followup_query = "Estadio Central capacity Estadio aforo Spain"
    replay_rows = json.loads(FIXTURE.read_text(encoding="utf-8"))
    replay_rows["searches"][followup_query] = replay_rows["searches"]["Estadio aforo Spain"]
    seeded = tmp_path / "entity.json"
    seeded.write_text(json.dumps(replay_rows), encoding="utf-8")
    focused_result = ScientificDiscoveryService(ReplayAcquisitionProvider(seeded, cache_root=tmp_path / "focused",
        budget=methods_research_budget(public_scope))).discover(scoped_followup)
    assert focused_result.queries[0] == followup_query
    assert focused_result.selected[0].uri == "https://venues.example/es"
    with pytest.raises(ValueError, match="different reviewed region"):
        refreshed.regional_discovery_policy.apply({"country": "Spain"}, scoped_followup.model_copy(
            update={"geographic_constraints": ("France", "Germany", "Spain")}))
    report["refresh"] = {"preserved_methodology": True, "parent_digest": original_digest, "approved_child_digest": approved,
                         "first_query": result_spain.discovery.queries[0], "value": observation_spain.value,
                         "evidence_fragments": list(observation_spain.evidence_fragment_ids),
                         "named_entity_query": focused_result.queries[0]}
    (tmp_path / "verified-research-result.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

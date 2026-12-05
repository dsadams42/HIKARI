"""Development regressions for entity-scoped scientific search and collection."""

import hashlib
import json
import re
from pathlib import Path
from time import perf_counter

from test_phase_iv_collection import _package

from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.collection.models import CollectionBudget, CollectionRunState
from hikari.collection.service import CollectionCoordinator
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.coverage.models import CoverageGap, CoverageGapKind
from hikari.discovery.service import DiscoveryObjective, ScientificDiscoveryService
from hikari.projects.loader import package_digest


def _acquire(tmp_path, *, names, field, unit, documents, searches, routed, fixed=True, requests=6,
             geography=("reviewed locality",), period=("reviewed period",), public_intent=None):
    tmp_path.mkdir()
    package = _package()
    package = package.model_copy(update={
        "output_schema": {"type": "object", "properties": {field: {"type": "number"}}},
        "coverage_objective": package.coverage_objective.model_copy(update={
            "required_entities": tuple(names) if fixed else (), "required_attributes": (field,),
        }),
    })
    first_label = next(iter(names.values()))
    seed = first_label + " publisher report"
    broad = field.replace("_", " ")
    objective = DiscoveryObjective.model_validate({
        "scientific_need": "Collect source-backed measurements within the reviewed scope.",
        "terminology": (broad,) if routed else (seed,),
        "geographic_constraints": geography,
        "temporal_constraints": period,
        "max_queries": 1, "max_selected_sources": 1,
        "public_retrieval_intent": public_intent,
        **({"initial_terminology": (seed,), "reviewed_entity_labels": names if fixed else {}}
           if routed else {}),
    })
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps({"searches": searches, "documents": {
        uri: {"media_type": "text/plain", "content": content} for uri, content in documents.items()
    }}), encoding="utf-8")
    provider = ReplayAcquisitionProvider(corpus, cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=requests, max_results=9, max_bytes=100_000))

    def interpret(request):
        for fragment in request.context["evidence_fragments"]:
            parts = fragment["content"].split("|")
            if len(parts) != 3:
                name_match = next(((key, name) for key, name in names.items() if name in fragment["content"]), None)
                value_match = re.search(r"\b(\d+) (?:rooms|Zimmer)\b", fragment["content"])
                if not name_match or not value_match:
                    continue
                parts = [*name_match, value_match.group(1)]
            key, name, value = parts
            return {"observations": [{
                    "observation_id": key + "-measurement", "entity_id": key, "entity_type": "station",
                    "entity_label": name, "attribute_id": field, "value_json": value, "unit": unit,
                    "evidence_fragment_ids": [fragment["fragment_id"]], "missing_reason": "",
                    "conflict_group": "", "geographic_context_json": "",
            }]}
        return {"observations": []}

    app = ResearchApplication(tmp_path / "execution", extraction_backend=MockReasoningBackend(interpret),
                              allow_unregistered_experimental=True)
    task = ScientificTask(task_id="routing-diagnostic", objective=objective.scientific_need, parameters={})
    started = perf_counter()
    run = CollectionCoordinator(app).start(
        package, task, provider=provider,
        objective=objective, collection_id="routing-diagnostic", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=3, max_follow_up_objectives=2, max_reasoning_calls=6, max_tool_calls=0,
                                max_acquisition_requests=requests, max_acquisition_results=9,
                                max_acquisition_bytes=100_000),
        table_as_search=not fixed, row_quota=None if fixed else 2,
    )
    wall_seconds = round(perf_counter() - started, 3)
    values = sorted({item.value for item in app.observations() if item.value is not None})
    receipt = {
        "treatment": "reviewed_scope" if routed else "legacy_unscoped_follow_up",
        "reasoning": "injected_extraction",
        "evidence_provider": provider.evidence_route,
        "corpus_sha256": hashlib.sha256(corpus.read_bytes()).hexdigest(),
        "task_sha256": hashlib.sha256(task.model_dump_json().encode()).hexdigest(),
        "package_sha256": package_digest(package),
        "approved_coverage": package.coverage_objective.model_dump(mode="json"),
        "budget": run.budget.model_dump(mode="json"),
        "state": run.state.value,
        "stop_reason": run.stop_reason,
        "reasoning_calls": run.reasoning_calls,
        "reported_model_tokens": None,
        "acquisition_requests": run.acquisition_requests,
        "wall_seconds": wall_seconds,
        "concrete_numeric_values": values,
        "coverage_satisfied": run.rounds[-1].coverage_report.satisfied,
        "scientist_accepted_records": None,
        "rounds": [{
            "queries": row.queries, "sources": row.acquired_source_uris,
            "target_entity": row.objective.entity_target.entity_id if row.objective.entity_target else None,
            "new_entity_search": row.objective.expand_entity_discovery,
            "duplicates": sorted({uri for probe in row.search_probes for uri in probe.duplicate_uris}),
        } for row in run.rounds],
    }
    (tmp_path / "collection-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return run, values


def _leads(uri, label, content):
    return [{"uri": uri, "title": label, "snippet": content, "source_category": "institutional_report"}]


def test_reviewed_roster_targets_one_entity_without_first_entity_terms(tmp_path):
    names = {"nikolai": "The Nikolai Hotel Hamburg", "zleep": "Zleep Hotel Hamburg Volkspark"}
    case_file = Path(__file__).resolve().parents[2] / "benchmarks/phase_vii/oasis/development/cases.json"
    archived = next(item for item in json.loads(case_file.read_bytes())
                    if item["task"]["task_id"] == "oasis-p7-repeated-hamburg")
    documents = {source["source_url"]: source["excerpt"] for source in archived["sources"][:2]}
    first, second = documents
    searches = {
        "The Nikolai Hotel Hamburg publisher report Germany Hamburg official report":
            _leads(first, names["nikolai"], documents[first]),
        "Zleep Hotel Hamburg Volkspark rooms Germany Hamburg 2024-01-01 2025-12-31 official report":
            _leads(second, names["zleep"], documents[second]),
    }
    args = {
        "names": names, "field": "rooms", "unit": "rooms", "documents": documents, "searches": searches,
        "geography": ("Germany", "Hamburg"), "period": ("2024-01-01", "2025-12-31"),
        "public_intent": {
            "objective": "Identify rooms at The Nikolai Hotel Hamburg during its April opening.",
            "target_entity": names["nikolai"], "period": ["April 2024"],
            "required_attributes": ["rooms"], "evidence_locators": ["Nikolai opening"],
        },
    }
    previous, old_values = _acquire(tmp_path / "before", **args, routed=False)
    corrected, values = _acquire(tmp_path / "after", **args, routed=True)
    assert old_values == [94] and not previous.rounds[-1].coverage_report.satisfied
    assert any("The Nikolai Hotel Hamburg" in query for query in previous.rounds[1].queries)
    assert values == [94, 204] and corrected.state is CollectionRunState.COMPLETED
    assert corrected.rounds[1].objective.entity_target.entity_id == "zleep"
    assert corrected.rounds[1].acquired_source_uris == (second,)
    assert corrected.acquisition_requests == 4 and corrected.reasoning_calls == 2
    assert all("Nikolai" not in query for query in corrected.rounds[1].queries)
    events_path = tmp_path / "after" / "cache" / "events.jsonl"
    [_, follow_up] = [event["request_parameters"]["intent"]
                      for line in events_path.read_text().splitlines()
                      if (event := json.loads(line))["operation"] == "retrieve"]
    assert follow_up["target_entity"] == names["zleep"] and "Nikolai" not in follow_up["objective"]
    assert follow_up["period"] == [] and follow_up["evidence_locators"] == []


def test_open_quota_search_uses_reviewed_broad_terms_and_deduplicates(tmp_path):
    names = {"pine": "Pine gauge", "cedar": "Cedar gauge"}
    first, second = "https://example.org/pine", "https://example.org/cedar"
    documents = {first: "pine|Pine gauge|15", second: "cedar|Cedar gauge|22"}
    searches = {
        "Pine gauge publisher report reviewed locality official report":
            _leads(first, "Pine gauge water level reviewed locality", documents[first]),
        "water level reviewed locality reviewed period official report":
            _leads(first, "Pine gauge water level", documents[first]) + _leads(second, "Cedar gauge water level", documents[second]),
    }
    run, values = _acquire(tmp_path / "quota", names=names, field="water_level", unit="meter",
        documents=documents, searches=searches, routed=True, fixed=False, requests=4, public_intent={
            "objective": "Investigate water level at Pine gauge.", "evidence_locators": ["Pine log"],
        })
    assert values == [15, 22] and run.stop_reason == "row_quota_reached"
    assert run.rounds[1].objective.expand_entity_discovery
    assert run.rounds[1].objective.entity_target is None
    assert run.rounds[1].objective.public_retrieval_intent.evidence_locators == ()
    assert "Pine" not in run.rounds[1].objective.public_retrieval_intent.objective
    assert run.rounds[1].search_probes[0].duplicate_uris == (first,)
    assert run.acquisition_requests == 4


def test_roster_exhaustion_preserves_available_value_and_does_not_hit_target(tmp_path):
    names = {"pine": "Pine gauge", "cedar": "Cedar gauge"}
    first = "https://example.org/pine"
    documents = {first: "pine|Pine gauge|15"}
    searches = {"Pine gauge publisher report reviewed locality official report":
                _leads(first, "Pine gauge water level reviewed locality", documents[first])}
    run, values = _acquire(tmp_path / "exhausted", names=names, field="water_level", unit="meter",
        documents=documents, searches=searches, routed=True, requests=5)
    assert values == [15]
    assert run.stop_reason == "no_new_information"
    assert not run.rounds[-1].coverage_report.satisfied
    assert run.acquisition_requests == 4
    assert run.search_requests == 3 and run.retrieval_requests == 1
    assert run.rounds[1].objective.entity_target.entity_id == "cedar"
    coordinator = CollectionCoordinator(ResearchApplication(
        tmp_path / "audit", extraction_backend=MockReasoningBackend(lambda _: {"observations": []}),
    ))
    time_gap = CoverageGap(
        gap_id="required-time", kind=CoverageGapKind.MISSING_TIME_PERIOD, priority=80,
        target="2026", description="The required period is uncovered.",
        follow_up_objective="Find evidence for 2026.",
    )
    report = run.rounds[-1].coverage_report.model_copy(update={"gaps": (time_gap,)})
    remaining = coordinator._select_follow_up_gaps(report, 1, base=run.discovery_objective, rounds=run.rounds)
    assert remaining == (time_gap,)
    assert "2026" in coordinator._collection_objective(run, remaining).temporal_constraints

    field_gap = run.rounds[-1].coverage_report.gaps[0]
    another = field_gap.model_copy(update={"attribute_id": "peak_flow"})
    first_query = ScientificDiscoveryService._queries(coordinator._collection_objective(run, (field_gap,)))[0]
    next_query = ScientificDiscoveryService._queries(coordinator._collection_objective(run, (another,)))[0]
    assert "Cedar gauge" in first_query and "Cedar gauge" in next_query
    assert "peak flow" not in first_query and "peak flow" in next_query

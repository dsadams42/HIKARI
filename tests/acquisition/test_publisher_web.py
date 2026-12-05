from __future__ import annotations

import hashlib
import json
import subprocess
from argparse import Namespace
from pathlib import Path

import pytest

from hikari.acquisition.base import AcquisitionBudgetExceeded, AcquisitionDenied
from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.direct import DirectHttpConfig, DirectHttpResponse
from hikari.acquisition.models import AcquisitionBudget, RetrievalRequest, SearchRequest
from hikari.acquisition.publisher_web import CodexWebDirectHttpProvider
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.collection.models import CollectionBudget, CollectionRunState
from hikari.collection.service import CollectionCoordinator
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import AgentDefinition
from hikari.coverage.models import CoverageObjective
from hikari.discovery.service import DiscoveryObjective, ScientificDiscoveryService
from hikari.evidence.ingestion import DocumentIngestor
from hikari.evidence.models import ArtifactType
from hikari.evidence.store import ArtifactStore
from hikari.projects.models import ProjectPackage
from hikari.review.models import ReviewStatus
from hikari.validation.models import QuoteRequirement, ScientificValidationPolicy
from hikari.validation.quotes import verify_quote

_REPORT = "https://publisher.example/report"
_RAW = b"<h1>Original M\xfchle report</h1><p>The team counted 50 participants.</p>"
_CSV = b"participant_group,reported_count\r\nControl group,The team counted 50 participants.\r\n"
_QUOTE = "The team counted 50 participants."


def _provider(
    tmp_path: Path,
    *,
    codex_authorized: bool = True,
    http_authorized: bool = True,
    robots: bytes = b"User-agent: *\nAllow: /\n",
    publisher_bytes: bool = True,
    content: bytes = _RAW,
    media_type: str = "text/html; charset=iso-8859-1",
) -> CodexWebDirectHttpProvider | CodexWebSearchProvider:
    def run_codex(args, input_text, timeout_seconds):
        output_path = Path(args[args.index("--output-last-message") + 1])
        prompt = json.loads(input_text)
        if prompt["operation"] == "retrieve":
            assert not publisher_bytes
            payload = {
                "uri": _REPORT, "title": "Original report", "media_type": "text/markdown",
                "content": _QUOTE, "completeness": "Excerpt only.",
                "citations": [{"uri": _REPORT, "title": "Original report", "excerpt": _QUOTE}],
            }
        else:
            payload = {"candidates": [{
                "uri": _REPORT, "title": "Original report", "snippet": "A report about participants.",
                "source_category": "official", "citation_text": "Original report",
            }]}
        output_path.write_text(
            json.dumps(payload), encoding="utf-8",
        )
        return subprocess.CompletedProcess(
            args, 0, '{"type":"item.completed","item":{"type":"web_search"}}\n{"type":"turn.completed"}', "",
        )

    def fetch(url, headers, timeout_seconds, max_bytes):
        if url == "https://publisher.example/robots.txt":
            return DirectHttpResponse(200, {"content-type": "text/plain"}, robots)
        assert url == _REPORT
        return DirectHttpResponse(200, {"content-type": media_type}, content)

    search_config = CodexWebConfig(
        allowed_domains=("publisher.example",), external_transfer_authorized=codex_authorized,
        scratch_root=tmp_path / "scratch",
    )
    budget = AcquisitionBudget(max_requests=2, max_results=1, max_bytes=1_000)
    cache_root = tmp_path / "acquisition"
    if not publisher_bytes:
        return CodexWebSearchProvider(search_config, cache_root=cache_root, budget=budget, runner=run_codex)
    return CodexWebDirectHttpProvider(
        search_config,
        DirectHttpConfig(
            allowed_domains=("publisher.example",),
            external_transfer_authorized=http_authorized,
            min_domain_interval_seconds=0,
        ),
        cache_root=cache_root,
        budget=budget,
        runner=run_codex,
        transport=fetch,
    )


@pytest.mark.parametrize(("content", "media_type"), [
    (_RAW, "text/html; charset=iso-8859-1"),
    (_CSV, "text/csv; charset=utf-8"),
], ids=("html", "csv"))
def test_public_search_preserves_original_bytes_for_literal_quote_verification(
    tmp_path: Path, content: bytes, media_type: str,
) -> None:
    provider = _provider(tmp_path, content=content, media_type=media_type)
    discovery = ScientificDiscoveryService(provider)
    usage = []
    with provider.budget.limit(on_usage=lambda metric, count: usage.append((metric, count))):
        selected = discovery.discover(DiscoveryObjective(
            scientific_need="Find the reported number of participants.",
            terminology=("participants",),
            preferred_domains=("publisher.example",),
        ))
        source, = discovery.acquire_selected(selected)

    assert [candidate.uri for candidate in selected.selected] == [_REPORT]
    assert source.content == content
    assert source.provider == "direct-http"
    assert source.content_hash == hashlib.sha256(content).hexdigest()
    assert source.provider_metadata["snapshot_fidelity"] == "publisher_original_bytes"
    assert usage == [("search", 1), ("results", 1), ("retrieval", 1), ("bytes", len(content))]
    assert [(event.operation, event.provider) for event in provider.cache.events()] == [
        ("search", "codex-web"), ("retrieve", "direct-http"),
    ]

    store = ArtifactStore(tmp_path / "archive")
    ingested = DocumentIngestor(store).ingest_bytes(
        source.content, source_uri=source.uri, media_type=source.media_type,
        artifact_type=ArtifactType.WEBPAGE, metadata={"provider_metadata": source.provider_metadata},
    )
    assert store.read_bytes(ingested.artifact.artifact_id) == content
    fragments = ingested.parse_result.fragments
    cited = next(fragment for fragment in fragments if _QUOTE in fragment.content)
    if media_type.startswith("text/html"):
        assert any("Mühle" in fragment.content for fragment in fragments)
        assert cited.location.section == "html-document"
        assert cited.location.character_start is not None and cited.location.character_end is not None
    else:
        assert cited.location.table == "delimited"
        assert (cited.location.row, cited.location.column) == (2, "reported_count")
    check = verify_quote(
        _QUOTE, (cited,), require_literal_value=True, value=50,
        source_artifacts={ingested.artifact.artifact_id: ingested.artifact},
    )
    assert check.quote_fragment_ids == (cited.fragment_id,)
    assert check.literal_value_found is True


def test_blocked_original_retrieval_is_debited_and_never_falls_back(tmp_path: Path) -> None:
    provider = _provider(tmp_path, robots=b"User-agent: *\nDisallow: /\n")
    provider.search(SearchRequest(request_id="search", query="participants", limit=1))
    request = RetrievalRequest(request_id="retrieve", uri=_REPORT)

    with pytest.raises(AcquisitionDenied, match="robots"):
        provider.retrieve(request)
    with pytest.raises(AcquisitionBudgetExceeded, match="request budget"):
        provider.retrieve(request)

    assert provider.budget.requests == 2
    assert provider.budget.bytes == 0
    assert [(event.provider, event.provider_status) for event in provider.cache.events()] == [
        ("codex-web", "live_success"), ("direct-http", "denied"), ("direct-http", "error"),
    ]


@pytest.mark.parametrize(("codex_authorized", "http_authorized"), [(False, True), (True, False)])
def test_composed_route_requires_both_transfer_permissions_before_search(
    tmp_path: Path, codex_authorized: bool, http_authorized: bool,
) -> None:
    with pytest.raises(AcquisitionDenied, match="external transfer"):
        provider = _provider(
            tmp_path, codex_authorized=codex_authorized, http_authorized=http_authorized,
        )
        provider.search(SearchRequest(request_id="search", query="participants", limit=1))


def test_scientific_collection_requires_the_distinct_route_and_preserves_publisher_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = ProjectPackage(
        package_version="0.4.0-provisional",
        project_id="sample-count",
        name="Sample count",
        objective="Collect one supported sample count.",
        required_capabilities=("evidence_extraction", "scientific_validation", "coverage_assessment"),
        ontology={"entity_types": ["sample"], "attributes": ["count"]},
        output_schema={
            "type": "object",
            "properties": {"entity_id": {"type": "string"}, "count": {"type": "integer"}},
            "required": ["entity_id"],
            "additionalProperties": False,
        },
        agents=(AgentDefinition(
            agent_id="sample-extractor", purpose="Extract the reported count.", instructions="Use supplied evidence.",
            capabilities=("evidence_extraction",), completion_criteria=("Return a cited count.",),
        ),),
        workflow={"steps": ["evidence_extraction", "scientific_validation", "coverage_assessment", "human_review"]},
        validation_policy=ScientificValidationPolicy(
            policy_id="literal-count", version="1.0.0", semantic_validation_required=False,
            quote_requirements=(QuoteRequirement(attribute_id="count", require_literal_value=True),),
        ),
        coverage_objective=CoverageObjective(required_entities=("sample-1",), required_attributes=("count",)),
        extensions={"scientific_intent": {"evidence_modes": ["codex-web"]}},
    )

    def extract(request):
        cited = next(item for item in request.context["evidence_fragments"] if _QUOTE in item["content"])
        return {"observations": [{
            "observation_id": "count-1", "entity_id": "sample-1", "entity_type": "sample",
            "entity_label": "Sample 1", "attribute_id": "count", "value_json": "50", "unit": "",
            "supporting_quote": _QUOTE, "evidence_fragment_ids": [cited["fragment_id"]],
            "missing_reason": "", "conflict_group": "", "geographic_context_json": "",
        }]}

    application = ResearchApplication(
        tmp_path / "workspace", extraction_backend=MockReasoningBackend(extract),
        allow_unregistered_experimental=True,
    )
    coordinator = CollectionCoordinator(application)
    provider = _provider(tmp_path)
    options = {
        "provider": provider, "approval": ExecutionApproval.EXPERIMENTAL, "collection_id": "publisher-test",
        "objective": DiscoveryObjective(
            scientific_need="Find the reported number of participants.", terminology=("participants",),
        ),
        "budget": CollectionBudget(
            max_rounds=1, max_follow_up_objectives=0, max_acquisition_requests=2, max_acquisition_results=1,
            max_acquisition_bytes=1_000, max_reasoning_calls=1, max_tool_calls=0,
        ),
    }
    task = ScientificTask(task_id="publisher-task", objective=package.objective, parameters={})
    with pytest.raises(ValueError, match="does not permit"):
        coordinator.start(package, task, **options)
    assert provider.budget.requests == 0

    reviewed = package.model_copy(update={
        "extensions": {"scientific_intent": {"evidence_modes": ["codex-web", "codex-web-direct-http"]}},
    })
    save_discovery = coordinator.store.record_discovery

    def interrupt_after_search(save):
        def record(*args):
            save(*args)
            raise KeyboardInterrupt

        return record

    with monkeypatch.context() as patch:
        patch.setattr(coordinator.store, "record_discovery", interrupt_after_search(save_discovery))
        with pytest.raises(KeyboardInterrupt):
            coordinator.start(reviewed, task, **options)

    saved = coordinator.store.get("publisher-test")
    assert saved.collection_evidence_route == "codex-web-direct-http"
    wrong_provider = _provider(tmp_path / "wrong-resume", publisher_bytes=False)
    with pytest.raises(ValueError, match="original acquisition route"):
        coordinator.resume(saved.collection_id, provider=wrong_provider)
    assert coordinator.store.get(saved.collection_id) == saved
    assert not wrong_provider.cache.events()
    reopened_provider = _provider(tmp_path)
    result = coordinator.resume(saved.collection_id, provider=reopened_provider)
    assert reopened_provider.budget.requests == 1
    assert [(event.provider, event.operation) for event in reopened_provider.cache.events()] == [
        ("codex-web", "search"), ("direct-http", "retrieve"),
    ]
    assert result.state is CollectionRunState.COMPLETED, (result.stop_reason, result.error)
    round_, = result.rounds
    assert (round_.search_requests, round_.retrieval_requests, round_.acquisition_bytes) == (1, 1, len(_RAW))
    artifact_id, = round_.artifact_ids
    source = application.repository.get_artifact(artifact_id)
    assert source.metadata["provider"] == "direct-http"
    assert source.metadata["provider_metadata"]["snapshot_fidelity"] == "publisher_original_bytes"
    assert source.content_hash == hashlib.sha256(_RAW).hexdigest()
    assert application.artifacts.read_bytes(artifact_id) == _RAW
    observation, = application.observations()
    assert observation.value == 50
    validation, = application.repository.validations_for(observation.observation_id)
    assert validation.technical_valid
    assert validation.details["technical"]["quote_check"]["literal_value_found"] is True
    assert application.review.status(observation.observation_id) is ReviewStatus.DRAFT

    provisional_root = tmp_path / "provisional"
    provisional = _provider(provisional_root, publisher_bytes=False)
    control_application = ResearchApplication(
        provisional_root / "workspace", extraction_backend=MockReasoningBackend(extract),
        allow_unregistered_experimental=True,
    )
    control_coordinator = CollectionCoordinator(control_application)
    control_save_discovery = control_coordinator.store.record_discovery
    with monkeypatch.context() as patch:
        patch.setattr(control_coordinator.store, "record_discovery", interrupt_after_search(control_save_discovery))
        with pytest.raises(KeyboardInterrupt):
            control_coordinator.start(
                reviewed, task,
                **(options | {"provider": provisional, "collection_id": "publisher-provisional"}),
            )
    control_saved = control_coordinator.store.get("publisher-provisional")
    assert control_saved.collection_evidence_route is None
    wrong_original_route = _provider(tmp_path / "wrong-original-resume")
    with pytest.raises(ValueError, match="Start a new collection"):
        control_coordinator.resume(control_saved.collection_id, provider=wrong_original_route)
    assert control_coordinator.store.get(control_saved.collection_id) == control_saved
    assert not wrong_original_route.cache.events()
    control = control_coordinator.resume(control_saved.collection_id, provider=provisional)
    control_round, = control.rounds
    assert not control_round.coverage_report.satisfied
    control_id, = control_round.observation_ids
    draft = control_application.repository.get_observation(control_id)
    assert draft.value == observation.value
    assert draft.extensions["supporting_quote"] == observation.extensions["supporting_quote"] == _QUOTE
    control_validation, = control_application.repository.validations_for(control_id)
    assert not control_validation.technical_valid
    assert control_validation.details["technical"]["quote_check"]["literal_value_found"] is False
    assert control_application.review.status(control_id) is ReviewStatus.DRAFT


def test_collection_cli_provider_requires_explicit_publisher_http_authorization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hikari.cli import _collection_provider

    monkeypatch.setattr("hikari.cli.shutil.which", lambda _: "codex")
    args = Namespace(
        provider="codex-web-direct-http",
        authorize_codex_web=True,
        authorize_publisher_http=False,
        codex_web_allowed_domain=["publisher.example"],
        max_acquisition_requests=2,
        max_acquisition_results=1,
        max_acquisition_bytes=1_000,
        timeout_seconds=5,
        model=None,
    )
    with pytest.raises(AcquisitionDenied, match="external transfer"):
        _collection_provider(args, tmp_path)

    args.authorize_publisher_http = True
    provider = _collection_provider(args, tmp_path)
    assert provider.evidence_route == "codex-web-direct-http"

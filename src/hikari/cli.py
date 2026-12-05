"""Command-line operator surface for the integrated HIKARI research system."""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import shutil
import sys
from pathlib import Path
from uuid import uuid4

from hikari.acquisition.base import AcquisitionProvider
from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.direct import DirectHttpAcquisitionProvider, DirectHttpConfig
from hikari.acquisition.models import AcquisitionBudget, RetrievalRequest
from hikari.acquisition.publisher_web import CodexWebDirectHttpProvider
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.adaptation.single_pass import SinglePassAdapter
from hikari.application.services import (
    EvidenceInput,
    FrozenEvidenceCorpus,
    ResearchApplication,
)
from hikari.backends.base import ReasoningBackend
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.backends.mock import MockReasoningBackend
from hikari.collection.models import TERMINAL_COLLECTION_STATES, CollectionBudget, CollectionStrategy
from hikari.collection.service import CollectionCoordinator
from hikari.collection.store import CollectionStore
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.demonstrations.episode_selection import write_episode_receipts
from hikari.demonstrations.episodes import EpisodeAnnotations, prepare_episodes
from hikari.demonstrations.ingestion import ingest_collection
from hikari.demonstrations.source_linking import link_prepared_sources
from hikari.demonstrations.source_preparation import (
    prepare_source_packets,
    review_prepared_sources,
)
from hikari.discovery.service import DiscoveryObjective, ScientificDiscoveryService
from hikari.evidence.ingestion import DocumentIngestor, IngestedDocument
from hikari.evidence.models import ArtifactType
from hikari.evidence.pdf_layout import PdfLayoutPolicy, extract_pdf_layout
from hikari.evidence.store import ArtifactStore
from hikari.geocoding.base import GeocodingProvider
from hikari.geocoding.models import ForwardGeocodeRequest, ReverseGeocodeRequest
from hikari.geocoding.nominatim import NominatimConfig, NominatimProvider
from hikari.initialization.counterexamples import load_development_suite
from hikari.initialization.development_probes import (
    generate_adjudicated_development_probe,
    load_development_intervention,
    discover_development_counterexamples,
    evaluate_generated_development_probe,
    generate_development_evidence_removal,
    load_development_probes,
)
from hikari.initialization.elicitation_cli import add_intake_cli, run_intake_cli
from hikari.initialization.formulation import ProjectFormulationService
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest
from hikari.initialization.service import ProjectInitializationService
from hikari.inventory.cli import add_inventory_commands, run_inventory
from hikari.multilingual.base import LanguageDetector, TranslationProvider
from hikari.multilingual.catalog import ModelCatalog, ModelStore
from hikari.multilingual.m2m100_installer import M2M100Installer
from hikari.multilingual.models import TranslationRequest
from hikari.multilingual.preservation import validate_preservation
from hikari.ocr.models import OcrPolicy
from hikari.ocr.ocrmypdf_provider import OcrMyPdfProvider
from hikari.persistence.database import Database
from hikari.pilots.service import PilotDemonstrationExporter
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import load_project_package
from hikari.workbench.viewmodels import collection_operator_summary
from hikari.workflow.artifact_cli import _bound_inputs, add_artifact_commands, run_artifact_cli
from hikari.workflow.store import WorkflowStore


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    inventory = commands.add_parser("inventory", help="audit records and research inventory gaps")
    add_inventory_commands(inventory)
    add_artifact_commands(commands.add_parser("artifacts", help="run approved artifact workflows and review deliverables"))
    add_intake_cli(commands.add_parser("intake", help="clarify intent and build scientific workflow packages"))

    episodes = commands.add_parser("prepare-episodes", help="prepare a local training episode manifest")
    episodes.add_argument("--demonstrations", type=Path, required=True)
    episodes.add_argument("--workspace", type=Path, required=True)
    episodes.add_argument("--project-id", required=True)
    episodes.add_argument("--episode-annotations", type=Path)
    episodes.add_argument("--products-only", action="store_true", help="Do not import optional evidence packets.")
    episodes.add_argument("--preparation-report", action="store_true", help="Write a local report with sidecar role suggestions.")
    episodes.add_argument("--synthetic", action="store_true")

    probes = commands.add_parser("discover-development-counterexample", help="test adjudicated development probes in replay")
    probes.add_argument("--workspace", type=Path, required=True)
    probes.add_argument("--package", type=Path, required=True)
    probes.add_argument("--development-suite", type=Path, required=True)
    probes.add_argument("--probes", type=Path, required=True)
    probes.add_argument("--development-replay", type=Path, required=True)
    probes.add_argument("--output", type=Path, required=True)
    probes.add_argument("--authorize-external-transfer", action="store_true")
    probes.add_argument("--model")
    probes.add_argument("--timeout-seconds", type=float, default=150.0)

    generate_probe = commands.add_parser("generate-development-probe", help="freeze a development evidence-removal probe")
    evaluate_probe = commands.add_parser("evaluate-generated-development-probe", help="compare frozen packages on a generated probe")
    for command in (generate_probe, evaluate_probe):
        command.add_argument("--development-suite", type=Path, required=True)
        command.add_argument("--development-replay", type=Path, required=True)
        command.add_argument("--case", type=int, required=True, help="One-based source case number.")
        command.add_argument("--intervention", type=Path, help="Frozen expert-adjudicated intervention manifest.")
        command.add_argument("--output", type=Path, required=True)
    evaluate_probe.add_argument("--workspace", type=Path, required=True)
    evaluate_probe.add_argument("--package", type=Path, action="append", required=True)
    evaluate_probe.add_argument("--authorize-external-transfer", action="store_true")
    evaluate_probe.add_argument("--model")
    evaluate_probe.add_argument("--timeout-seconds", type=float, default=150.0)

    run = commands.add_parser("run-local", help="execute a supervised local-evidence task")
    run.add_argument("--workspace", type=Path, required=True)
    run.add_argument("--package", type=Path, required=True)
    run.add_argument("--task", type=Path, required=True)
    run.add_argument("--pilot", action="store_true", help="run an explicitly approved provisional local pilot")
    run.add_argument("--evidence", type=Path, action="append", default=[])
    run.add_argument("--evidence-artifact", action="append", default=[])
    run.add_argument("--artifact-input", action="append", default=[], metavar="PORT=PATH",
                     help="bind a declared reference resource to the composed observation workflow")
    run.add_argument(
        "--fixed-evidence-manifest", type=Path,
        help="preparer's frozen-corpus JSON declaration for supplied discovery and acquisition",
    )
    run.add_argument("--run-id", required=True)
    run.add_argument("--model")
    run.add_argument("--timeout-seconds", type=float, default=180.0)
    run.add_argument("--authorize-external-transfer", action="store_true")
    run.add_argument("--max-operations", type=int)
    _translation_arguments(run)
    _workflow_geocoding_arguments(run)

    resume = commands.add_parser("resume", help="resume a persisted scientific workflow")
    resume.add_argument("--workspace", type=Path, required=True)
    resume.add_argument("--run-id", required=True)
    resume.add_argument("--approve-human-gate", action="store_true")
    resume.add_argument("--review-actor", help="reviewer identity when there are no observations")
    resume.add_argument("--review-rationale", help="reason for closing a review with no observations")
    resume.add_argument("--model")
    resume.add_argument("--timeout-seconds", type=float, default=180.0)
    resume.add_argument("--authorize-external-transfer", action="store_true")
    resume.add_argument("--max-operations", type=int)
    _translation_arguments(resume)
    _workflow_geocoding_arguments(resume)

    status = commands.add_parser("status", help="inspect a persisted workflow")
    status.add_argument("--workspace", type=Path, required=True)
    status.add_argument("--run-id", required=True)

    review = commands.add_parser("review", help="record an immutable observation review")
    review.add_argument("--workspace", type=Path, required=True)
    review.add_argument("--observation-id", required=True)
    review.add_argument("--action", choices=("accept", "reject", "defer"), required=True)
    review.add_argument("--reviewer-id", required=True)
    review.add_argument("--rationale", required=True)

    export = commands.add_parser("export", help="export status-separated scientific data")
    export.add_argument("--workspace", type=Path, required=True)
    export.add_argument("--destination", type=Path, required=True)
    export.add_argument("--run-id", required=True)

    collection = commands.add_parser(
        "run-collection", help="execute bounded repeated discovery and acquisition"
    )
    _collection_arguments(collection, include_package=True)

    resume_collection = commands.add_parser(
        "resume-collection", help="resume a persisted repeated collection"
    )
    _collection_arguments(resume_collection, include_package=False)

    collection_status = commands.add_parser(
        "collection-status", help="inspect a persisted repeated collection"
    )
    collection_status.add_argument("--workspace", type=Path, required=True)
    collection_status.add_argument("--collection-id", required=True)

    discover = commands.add_parser("discover-sources", help="preview bounded search and local terminology")
    discover.add_argument("--workspace", type=Path, required=True)
    discover.add_argument("--terminology", action="append", required=True)
    discover.add_argument("--geography", action="append", default=[])
    discover.add_argument("--period", action="append", default=[])
    discover.add_argument("--max-queries", type=int, default=3)
    discover.add_argument("--max-sources", type=int, default=2)
    discover.add_argument("--scout-local-terminology", action="store_true")
    _acquisition_arguments(discover, max_requests=4, max_results=18)
    discover.add_argument("--model")
    discover.add_argument("--timeout-seconds", type=float, default=120.0)

    initialize = commands.add_parser(
        "initialize-project", help="initialize a project from an objective, demonstrations, or both"
    )
    initialize.add_argument("--workspace", type=Path, required=True)
    initialize.add_argument("--request", type=Path, required=True)
    initialize.add_argument("--output", type=Path, required=True)
    initialize.add_argument("--demonstrations", type=Path)
    initialize.add_argument("--model")
    initialize.add_argument("--timeout-seconds", type=float, default=180.0)
    initialize.add_argument("--authorize-external-transfer", action="store_true")

    pilot_export = commands.add_parser(
        "export-pilot-demonstration",
        help="export reviewed pilot results through the demonstration contract",
    )
    pilot_export.add_argument("--workspace", type=Path, required=True)
    pilot_export.add_argument("--collection-id", required=True)
    pilot_export.add_argument("--destination", type=Path, required=True)

    source_review = commands.add_parser(
        "review-demonstration-sources",
        help="prepare historical source packets and optionally review cited sources live",
    )
    source_review.add_argument("--workspace", type=Path, required=True)
    source_review.add_argument("--demonstrations", type=Path, required=True)
    source_review.add_argument("--prepare-only", action="store_true")
    source_review.add_argument("--provider", choices=("codex-web",), default="codex-web")
    source_review.add_argument("--authorize-codex-web", action="store_true")
    source_review.add_argument("--codex-web-allowed-domain", action="append", default=[])
    source_review.add_argument("--max-acquisition-requests", type=int, default=50)
    source_review.add_argument("--max-acquisition-results", type=int, default=100)
    source_review.add_argument("--max-acquisition-bytes", type=int, default=25_000_000)
    source_review.add_argument("--model")
    source_review.add_argument("--timeout-seconds", type=float, default=120.0)
    source_review.add_argument("--no-moved-source-search", action="store_true")

    source_link = commands.add_parser(
        "link-demonstration-sources",
        help="semantically link historical candidate claims to reviewed source evidence",
    )
    source_link.add_argument("--workspace", type=Path, required=True)
    source_link.add_argument("--demonstrations", type=Path, required=True)
    source_link.add_argument(
        "--authorize-reasoning-transfer",
        action="store_true",
        dest="authorize_external_transfer",
    )
    source_link.add_argument("--model")
    source_link.add_argument("--timeout-seconds", type=float, default=120.0)

    models = commands.add_parser(
        "models", help="inspect and manage approved local translation models"
    )
    model_commands = models.add_subparsers(dest="models_command", required=True)
    for name in ("list", "register", "install", "plan-install", "verify"):
        model_command = model_commands.add_parser(name)
        model_command.add_argument("--workspace", type=Path, required=True)
        model_command.add_argument("--catalog", type=Path, default=_default_catalog())
        model_command.add_argument("--model-store", type=Path)
        if name in {"register", "install", "plan-install"}:
            model_command.add_argument("--entry-id", required=True)
        if name == "register":
            model_command.add_argument("--path", type=Path, required=True)
        if name == "install":
            model_command.add_argument("--authorize-download", action="store_true")

    translate_test = commands.add_parser(
        "translate-test", help="run a non-scientific local translation diagnostic"
    )
    translate_test.add_argument("--workspace", type=Path, required=True)
    translate_test.add_argument("--source-language", required=True)
    translate_test.add_argument("--target-language", required=True)
    translate_test.add_argument("--text", required=True)
    _translation_arguments(translate_test)

    documents = commands.add_parser(
        "documents", help="inspect and exercise bounded document intelligence tools"
    )
    document_commands = documents.add_subparsers(
        dest="documents_command", required=True
    )
    document_status = document_commands.add_parser("status")
    document_status.add_argument("--workspace", type=Path, required=True)
    document_inspect = document_commands.add_parser("inspect")
    document_inspect.add_argument("--workspace", type=Path, required=True)
    document_inspect.add_argument("--path", type=Path, required=True)
    document_inspect.add_argument("--media-type")
    document_inspect.add_argument("--ocr", action="store_true")
    document_inspect.add_argument("--ocr-language", action="append", default=[])
    document_fetch = document_commands.add_parser("fetch", help="archive a known public source")
    document_fetch.add_argument("--workspace", type=Path, required=True)
    document_fetch.add_argument("--url", required=True)
    document_fetch.add_argument("--allowed-domain", action="append", required=True)
    document_fetch.add_argument("--authorize-external-transfer", action="store_true")
    document_fetch.add_argument("--user-agent", default="hikari-science/0.1")

    geocode = commands.add_parser(
        "geocode", help="run review-only forward or reverse geocoding diagnostics"
    )
    geocode_commands = geocode.add_subparsers(dest="geocode_command", required=True)
    geocode_status = geocode_commands.add_parser("status")
    geocode_status.add_argument("--workspace", type=Path, required=True)
    for name in ("forward", "reverse"):
        lookup = geocode_commands.add_parser(name)
        lookup.add_argument("--workspace", type=Path, required=True)
        lookup.add_argument("--authorize-external-transfer", action="store_true")
        lookup.add_argument("--user-agent", required=True)
        lookup.add_argument("--limit", type=int, default=5)
        lookup.add_argument("--language")
        if name == "forward":
            lookup.add_argument("--query", required=True)
            lookup.add_argument("--country-code", action="append", default=[])
        else:
            lookup.add_argument("--latitude", type=float, required=True)
            lookup.add_argument("--longitude", type=float, required=True)
    return parser


def _default_catalog() -> Path:
    return Path(__file__).resolve().parent / "multilingual" / "catalog.json"


def _translation_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--catalog", type=Path, default=_default_catalog())
    parser.add_argument("--model-store", type=Path)
    parser.add_argument(
        "--enable-multilingual",
        action="store_true",
        help="configure local language detection and installed translation routes",
    )


def _collection_arguments(
    parser: argparse.ArgumentParser, *, include_package: bool
) -> None:
    parser.add_argument("--workspace", type=Path, required=True)
    if include_package:
        parser.add_argument("--package", type=Path, required=True)
        parser.add_argument("--task", type=Path, required=True)
        parser.add_argument("--artifact-input", action="append", default=[], metavar="PORT=PATH",
                            help="bind a declared reference resource for artifact finalization")
        parser.add_argument("--terminology", action="append", required=True)
        parser.add_argument("--initial-terminology", action="append", default=[],
                            help="reviewed public search terms for the first collection round only")
        parser.add_argument("--reviewed-entity-labels", type=Path, metavar="ROSTER.json",
                            help="JSON mapping of approved required entity IDs to public names")
        parser.add_argument("--preferred-category", action="append", default=[])
        parser.add_argument("--preferred-domain", action="append", default=[])
        parser.add_argument("--geography", action="append", default=[])
        parser.add_argument("--period", action="append", default=[])
        parser.add_argument("--scout-local-terminology", action="store_true")
        parser.add_argument("--table-as-search", action="store_true",
                            help="target required gaps in an evidence-backed research table")
        parser.add_argument("--row-quota", type=int, help="target complete rows in Table-as-Search mode")
        parser.add_argument(
            "--strategy", type=CollectionStrategy, choices=tuple(item.value for item in CollectionStrategy),
            default=CollectionStrategy.DETERMINISTIC,
            help="use deterministic follow-ups or allow bounded reasoning on consequential gaps",
        )
    _acquisition_arguments(parser, max_requests=30, max_results=100, publisher_bytes=True)
    parser.add_argument("--collection-id", required=True)
    parser.add_argument("--max-rounds", type=int, default=3)
    parser.add_argument("--max-rounds-per-call", type=int)
    parser.add_argument("--max-follow-up-objectives", type=int, default=5)
    parser.add_argument("--max-reasoning-calls", type=int, default=10)
    parser.add_argument("--max-tool-calls", type=int, default=0)
    parser.add_argument("--model")
    parser.add_argument("--timeout-seconds", type=float, default=180.0)
    parser.add_argument("--authorize-external-transfer", action="store_true")
    _translation_arguments(parser)
    _workflow_geocoding_arguments(parser)


def _acquisition_arguments(
    parser: argparse.ArgumentParser, *, max_requests: int, max_results: int, publisher_bytes: bool = False,
) -> None:
    routes = ("replay", "codex-web")
    if publisher_bytes:
        routes = (*routes, CodexWebDirectHttpProvider.evidence_route)
        parser.add_argument("--authorize-publisher-http", action="store_true",
                            help="allow direct HTTP retrieval of selected public publisher originals")
    parser.add_argument("--provider", choices=routes, default="replay")
    parser.add_argument("--replay-corpus", type=Path)
    parser.add_argument("--authorize-codex-web", action="store_true")
    parser.add_argument("--codex-web-allowed-domain", action="append", default=[])
    parser.add_argument("--max-acquisition-requests", type=int, default=max_requests)
    parser.add_argument("--max-acquisition-results", type=int, default=max_results)
    parser.add_argument("--max-acquisition-bytes", type=int, default=10_000_000)


def _workflow_geocoding_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--authorize-geocoding-transfer", action="store_true")
    parser.add_argument("--geocoding-user-agent")


def _model_store(arguments: argparse.Namespace) -> ModelStore:
    catalog = ModelCatalog.from_path(arguments.catalog.resolve(strict=True))
    root = (
        arguments.model_store.resolve()
        if arguments.model_store is not None
        else arguments.workspace.resolve() / "translation-models"
    )
    return ModelStore(root, catalog)


def _runtime_multilingual(
    arguments: argparse.Namespace,
    *,
    provider_override: TranslationProvider | None = None,
) -> tuple[LanguageDetector, TranslationProvider]:
    try:
        from hikari.multilingual.ctranslate2_provider import (
            CTranslate2TranslationProvider,
        )
        from hikari.multilingual.lingua_detector import LinguaLanguageDetector
    except ImportError as exc:
        raise ValueError(
            "multilingual runtime dependencies are unavailable; install HIKARI with "
            "the 'multilingual' extra"
        ) from exc
    provider = provider_override or CTranslate2TranslationProvider(
        _model_store(arguments).installed_models()
    )
    return LinguaLanguageDetector(), provider


def _run_uses_multilingual(workspace: Path, run_id: str) -> bool:
    path = workspace.resolve() / "runs" / run_id / "resources.json"
    if not path.is_file():
        return False
    value = json.loads(path.read_text(encoding="utf-8"))
    return bool(value.get("package", {}).get("language_policy"))


def _codex_backend(arguments: argparse.Namespace) -> ReasoningBackend:
    if not arguments.authorize_external_transfer:
        raise ValueError(
            "execution requires --authorize-external-transfer because evidence is sent to Codex"
        )
    executable = shutil.which("codex")
    if executable is None:
        raise ValueError("Codex CLI is not on PATH")
    return CodexCliBackend(
        CodexCliConfig(
            executable=executable,
            scratch_root=arguments.workspace.resolve() / "codex-scratch",
            timeout_seconds=arguments.timeout_seconds,
            external_transfer_authorized=True,
            model=arguments.model,
        )
    )


def _offline_backend() -> ReasoningBackend:
    return MockReasoningBackend({"observations": []})


def _collection_provider(
    arguments: argparse.Namespace, workspace: Path
) -> AcquisitionProvider:
    budget = AcquisitionBudget(
        max_requests=arguments.max_acquisition_requests,
        max_results=arguments.max_acquisition_results,
        max_bytes=arguments.max_acquisition_bytes,
    )
    if arguments.provider == "replay":
        if arguments.replay_corpus is None:
            raise ValueError("replay acquisition requires --replay-corpus")
        return ReplayAcquisitionProvider(
            arguments.replay_corpus,
            cache_root=workspace / "acquisition-cache",
            budget=budget,
        )
    executable = shutil.which("codex")
    if executable is None:
        raise ValueError("Codex CLI is not on PATH")
    domains = tuple(arguments.codex_web_allowed_domain)
    search_config = CodexWebConfig(
        executable=executable,
        scratch_root=workspace / "codex-web-scratch",
        timeout_seconds=arguments.timeout_seconds,
        external_transfer_authorized=arguments.authorize_codex_web,
        model=arguments.model,
        allowed_domains=domains,
    )
    cache_root = workspace / "acquisition-cache" / arguments.provider
    if arguments.provider == CodexWebDirectHttpProvider.evidence_route:
        retrieval_config = DirectHttpConfig(
            external_transfer_authorized=arguments.authorize_publisher_http, allowed_domains=domains,
        )
        return CodexWebDirectHttpProvider(search_config, retrieval_config, cache_root=cache_root, budget=budget)
    return CodexWebSearchProvider(search_config, cache_root=cache_root, budget=budget)


def _source_review_provider(
    arguments: argparse.Namespace, workspace: Path
) -> AcquisitionProvider:
    if not arguments.authorize_codex_web:
        raise ValueError("live source review requires --authorize-codex-web")
    executable = shutil.which("codex")
    if executable is None:
        raise ValueError("Codex CLI is not on PATH")
    return CodexWebSearchProvider(
        CodexWebConfig(
            executable=executable,
            scratch_root=workspace / "historical-source-review" / "codex-web-scratch",
            timeout_seconds=arguments.timeout_seconds,
            external_transfer_authorized=True,
            model=arguments.model,
            allowed_domains=tuple(arguments.codex_web_allowed_domain),
        ),
        cache_root=workspace / "historical-source-review" / "codex-web-cache",
        budget=AcquisitionBudget(
            max_requests=arguments.max_acquisition_requests,
            max_results=arguments.max_acquisition_results,
            max_bytes=arguments.max_acquisition_bytes,
        ),
    )


def _task(path: Path) -> ScientificTask:
    value = json.loads(path.read_text(encoding="utf-8"))
    return ScientificTask.model_validate(value)


def _evidence(path: Path) -> EvidenceInput:
    resolved = path.resolve(strict=True)
    media_type = mimetypes.guess_type(resolved.name)[0] or "text/plain"
    return EvidenceInput(
        source_uri=resolved.as_uri(),
        media_type=media_type,
        content=resolved.read_bytes(),
        metadata={"operator_supplied": True, "filename": resolved.name},
    )


def _document_status() -> dict[str, object]:
    from hikari.workbench.viewmodels import document_diagnostics

    status = document_diagnostics()
    return {
        "delimited_text": status["delimited_text"],
        "spreadsheets": status["spreadsheet"],
        "pdf_layout": status["pdf_layout"],
        "ocr": status["ocr"],
    }


def _inspect_document(arguments: argparse.Namespace) -> dict[str, object]:
    source = arguments.path.resolve(strict=True)
    content = source.read_bytes()
    media_type = arguments.media_type or mimetypes.guess_type(source.name)[0]
    if media_type is None:
        raise ValueError("document media type could not be determined; provide --media-type")
    provider = OcrMyPdfProvider() if arguments.ocr else None
    store = ArtifactStore(arguments.workspace.resolve() / "document-store")
    ingested = DocumentIngestor(
        store,
        ocr_provider=provider,
    ).ingest_bytes(
        content,
        source_uri=f"operator-upload://{source.name}",
        artifact_type=ArtifactType.DOCUMENT,
        media_type=media_type,
        metadata={"operator_supplied": True, "filename": source.name},
        ocr_policy=(
            OcrPolicy(languages=tuple(arguments.ocr_language or ["eng"]))
            if arguments.ocr
            else None
        ),
    )
    return _document_report(ingested, store)


def _fetch_document(
    arguments: argparse.Namespace, provider: AcquisitionProvider | None
) -> dict[str, object]:
    if not arguments.authorize_external_transfer:
        raise ValueError("direct HTTP retrieval requires explicit transfer authorization")
    workspace = arguments.workspace.resolve()
    config = DirectHttpConfig(
        user_agent=arguments.user_agent,
        allowed_domains=tuple(arguments.allowed_domain),
        external_transfer_authorized=True,
    )
    provider = provider or DirectHttpAcquisitionProvider(
        config,
        cache_root=workspace / "direct-http-cache",
        budget=AcquisitionBudget(max_requests=1, max_results=1, max_bytes=config.max_bytes),
    )
    source = provider.retrieve(RetrievalRequest(
        request_id=f"direct-{uuid4().hex}",
        uri=arguments.url,
    ))
    store = ArtifactStore(workspace / "document-store")
    ingested = DocumentIngestor(store).ingest_bytes(
        source.content,
        source_uri=source.uri,
        artifact_type=ArtifactType.DOCUMENT,
        media_type=source.media_type,
        metadata={
            "execution_mode": source.mode.value,
            "provider": source.provider,
            "provider_metadata": source.provider_metadata,
            "retrieved_at": source.retrieved_at.isoformat(),
            "retrieval_content_hash": source.content_hash,
        },
    )
    return _document_report(ingested, store)


def _document_report(ingested: IngestedDocument, store: ArtifactStore) -> dict[str, object]:
    parsed = ingested.parse_result
    payload: dict[str, object] = {
        "artifact": {
            "artifact_id": ingested.artifact.artifact_id,
            "content_hash": ingested.artifact.content_hash,
            "media_type": ingested.artifact.media_type,
            "derived_from_original": ingested.processing_record is not None,
        },
        "parse": {
            "parser": parsed.parser,
            "complete": parsed.complete,
            "classification": parsed.classification.value,
            "fragment_count": len(parsed.fragments),
            "encoding": parsed.encoding,
            "delimiter": parsed.delimiter,
            "warnings": list(parsed.warnings),
        },
    }
    if (ingested.artifact.media_type or "").partition(";")[0] == "application/pdf":
        layout = extract_pdf_layout(
            ingested.artifact,
            store.read_bytes(ingested.artifact.artifact_id),
            PdfLayoutPolicy(),
        )
        payload["layout"] = {
            "complete": layout.complete,
            "word_fragment_count": len(layout.word_fragments),
            "candidate_table_count": len(layout.tables),
            "warnings": list(layout.warnings),
        }
    return payload


def _geocoding_provider(arguments: argparse.Namespace) -> GeocodingProvider:
    return NominatimProvider(
        NominatimConfig(
            user_agent=arguments.user_agent,
            external_transfer_authorized=arguments.authorize_external_transfer,
            max_results=arguments.limit,
        ),
        cache_root=arguments.workspace.resolve() / "geocoding-cache",
    )


def _workflow_geocoder(
    arguments: argparse.Namespace, provider: GeocodingProvider | None
) -> GeocodingProvider | None:
    if not arguments.authorize_geocoding_transfer:
        return None
    if provider is not None:
        return provider
    if not arguments.geocoding_user_agent:
        raise ValueError("geocoding authorization requires --geocoding-user-agent")
    return NominatimProvider(
        NominatimConfig(
            user_agent=arguments.geocoding_user_agent, external_transfer_authorized=True,
        ),
        cache_root=arguments.workspace.resolve() / "geocoding-cache",
    )


def _archived_evidence(workspace: Path, identifiers: list[str]) -> tuple[EvidenceInput, ...]:
    if not identifiers:
        return ()
    store = ArtifactStore(workspace.resolve() / "document-store")
    evidence: list[EvidenceInput] = []
    for identifier in identifiers:
        artifact = store.get(identifier)
        if not artifact.media_type:
            raise ValueError(f"document artifact has no media type: {identifier}")
        content = store.read_bytes(identifier)
        if hashlib.sha256(content).hexdigest() != artifact.content_hash:
            raise ValueError(f"document artifact content hash mismatch: {identifier}")
        evidence.append(EvidenceInput(
            source_uri=artifact.source_uri,
            media_type=artifact.media_type,
            content=content,
            publisher=artifact.publisher,
            language=artifact.language,
            metadata={**artifact.metadata, "archived_artifact_id": identifier},
        ))
    return tuple(evidence)


def _geocode_request_id(operation: str, value: str) -> str:
    return "geocode-" + hashlib.sha256(f"{operation}:{value}".encode()).hexdigest()[:20]


def main(
    argv: list[str] | None = None,
    *,
    reasoning_backend: ReasoningBackend | None = None,
    translation_provider: TranslationProvider | None = None,
    geocoding_provider: GeocodingProvider | None = None,
    direct_http_provider: AcquisitionProvider | None = None,
    source_review_provider: AcquisitionProvider | None = None,
) -> int:
    arguments = _parser().parse_args(argv)
    try:
        if arguments.command == "inventory":
            payload = run_inventory(arguments)
        elif arguments.command == "artifacts":
            backend = reasoning_backend
            if backend is None and getattr(arguments, "authorize_external_transfer", False):
                backend = _codex_backend(arguments)
            payload = run_artifact_cli(arguments, backend)
        elif arguments.command == "intake":
            payload = run_intake_cli(arguments, reasoning_backend)
        elif arguments.command == "prepare-episodes":
            annotations = EpisodeAnnotations.model_validate_json(
                arguments.episode_annotations.read_text(encoding="utf-8-sig"),
            ) if arguments.episode_annotations else EpisodeAnnotations()
            root = arguments.workspace.resolve()
            collection = ingest_collection(
                arguments.demonstrations, root, project_id=arguments.project_id,
                include_optional_evidence=not arguments.products_only, strict_paths=True,
            )
            manifest = prepare_episodes(
                collection, annotations=annotations, artifact_store=ArtifactStore(root / "artifacts"),
                origin="synthetic" if arguments.synthetic else "historical",
            )
            write_episode_receipts(manifest, root)
            payload = {"manifest": str(root / "training-episodes.json"), "dataset_sha256": manifest.digest,
                       "episodes": manifest.episode_count, "records": manifest.record_count}
            if arguments.preparation_report:
                from hikari.demonstrations.preparation_report import write_preparation_report

                payload["preparation_report"] = str(write_preparation_report(collection, manifest, root))
        elif arguments.command == "discover-development-counterexample":
            if reasoning_backend is None and not arguments.authorize_external_transfer:
                raise ValueError("Authorize the reasoning backend for controlled development replay.")
            payload = discover_development_counterexamples(
                load_project_package(arguments.package), load_development_suite(arguments.development_suite),
                load_development_probes(arguments.probes), arguments.development_replay,
                output=arguments.output, backend=reasoning_backend or _codex_backend(arguments),
            )
        elif arguments.command == "generate-development-probe":
            suite = load_development_suite(arguments.development_suite)
            if arguments.intervention is None:
                payload = generate_development_evidence_removal(
                    suite, arguments.development_replay, case_number=arguments.case, output=arguments.output,
                )
            else:
                payload = generate_adjudicated_development_probe(
                    suite, arguments.development_replay, case_number=arguments.case, output=arguments.output,
                    intervention=load_development_intervention(arguments.intervention),
                )
        elif arguments.command == "evaluate-generated-development-probe":
            if reasoning_backend is None and not arguments.authorize_external_transfer:
                raise ValueError("Authorize the reasoning backend for controlled development replay.")
            payload = evaluate_generated_development_probe(
                tuple(load_project_package(path) for path in arguments.package),
                load_development_suite(arguments.development_suite), arguments.development_replay,
                case_number=arguments.case, output=arguments.output,
                backend=reasoning_backend or _codex_backend(arguments),
                intervention=load_development_intervention(arguments.intervention) if arguments.intervention else None,
            )
        elif arguments.command == "review-demonstration-sources":
            preparation = prepare_source_packets(arguments.demonstrations)
            payload = preparation.model_dump(mode="json")
            if not arguments.prepare_only:
                if not arguments.authorize_codex_web:
                    raise ValueError("live source review requires --authorize-codex-web")
                provider = source_review_provider or _source_review_provider(
                    arguments, arguments.workspace.resolve()
                )
                review = review_prepared_sources(
                    arguments.demonstrations,
                    arguments.workspace,
                    provider,
                    allow_search=not arguments.no_moved_source_search,
                )
                payload["live_review"] = review.model_dump(mode="json")
        elif arguments.command == "link-demonstration-sources":
            if not arguments.authorize_external_transfer:
                raise ValueError(
                    "historical source linking requires --authorize-reasoning-transfer"
                )
            prepare_source_packets(arguments.demonstrations)
            backend = reasoning_backend or _codex_backend(arguments)
            payload = link_prepared_sources(
                arguments.demonstrations,
                arguments.workspace,
                backend,
            ).model_dump(mode="json")
        elif arguments.command == "geocode":
            if arguments.geocode_command == "status":
                from hikari.workbench.viewmodels import geocoding_diagnostics

                payload = geocoding_diagnostics(arguments.workspace)
            else:
                provider = geocoding_provider or _geocoding_provider(arguments)
                if arguments.geocode_command == "forward":
                    request = ForwardGeocodeRequest(
                        request_id=_geocode_request_id("forward", arguments.query),
                        query=arguments.query,
                        country_codes=tuple(arguments.country_code),
                        language=arguments.language,
                        limit=arguments.limit,
                    )
                    payload = provider.forward(request).model_dump(mode="json")
                else:
                    request = ReverseGeocodeRequest(
                        request_id=_geocode_request_id(
                            "reverse", f"{arguments.latitude},{arguments.longitude}"
                        ),
                        latitude=arguments.latitude,
                        longitude=arguments.longitude,
                        language=arguments.language,
                    )
                    payload = provider.reverse(request).model_dump(mode="json")
        elif arguments.command == "documents":
            if arguments.documents_command == "status":
                payload = _document_status()
            elif arguments.documents_command == "fetch":
                payload = _fetch_document(arguments, direct_http_provider)
            else:
                payload = _inspect_document(arguments)
        elif arguments.command == "models":
            store = _model_store(arguments)
            if arguments.models_command == "register":
                installed = store.register_local(arguments.entry_id, arguments.path)
                payload = {
                    "entry_id": installed.entry.entry_id,
                    "route": list(installed.entry.route) if installed.entry.route else None,
                    "license": installed.entry.license,
                    "model_digest": installed.model_digest,
                    "installed": True,
                }
            elif arguments.models_command == "install":
                entry = store.catalog.get(arguments.entry_id)
                if entry.strategy == "transformers_m2m100":
                    installed = M2M100Installer(store, entry.entry_id).install(
                        authorize_download=arguments.authorize_download
                    )
                else:
                    installed = store.install(
                        arguments.entry_id,
                        authorize_download=arguments.authorize_download,
                    )
                payload = {
                    "entry_id": installed.entry.entry_id,
                    "route": list(installed.entry.route) if installed.entry.route else None,
                    "license": installed.entry.license,
                    "model_digest": installed.model_digest,
                    "installed": True,
                }
            elif arguments.models_command == "plan-install":
                plan = M2M100Installer(store, arguments.entry_id).plan()
                payload = {
                    **plan.model_dump(mode="json"),
                    "requires_explicit_authorization": not plan.already_installed,
                }
            elif arguments.models_command == "verify":
                payload = {
                    "installed_models": [
                        {
                            "entry_id": item.entry.entry_id,
                            "model_digest": item.model_digest,
                        }
                        for item in store.installed_models()
                    ],
                    "verified": True,
                }
            else:
                installed_ids = {
                    item.entry.entry_id for item in store.installed_models()
                }
                payload = {
                    "models": [
                        {
                            "entry_id": item.entry_id,
                            "provider": item.provider,
                            "model_id": item.model_id,
                            "strategy": item.strategy,
                            "route": list(item.route) if item.route else None,
                            "supported_languages": list(item.supported_languages),
                            "license": item.license,
                            "upstream_revision": item.upstream_revision,
                            "installed": item.entry_id in installed_ids,
                            "limitations": list(item.limitations),
                        }
                        for item in store.catalog.entries
                    ]
                }
        elif arguments.command == "translate-test":
            _, provider = _runtime_multilingual(
                arguments, provider_override=translation_provider
            )
            if not provider.supports(
                arguments.source_language, arguments.target_language
            ):
                raise ValueError(
                    "no installed approved translation route from "
                    f"{arguments.source_language} to {arguments.target_language}"
                )
            result = provider.translate(
                TranslationRequest(
                    request_id="translation-test",
                    fragment_id="translation-test-fragment",
                    source_text=arguments.text,
                    source_language=arguments.source_language,
                    target_language=arguments.target_language,
                    metadata={"diagnostic_only": True},
                )
            )
            payload = {
                "non_scientific_diagnostic": True,
                "source_language": arguments.source_language,
                "target_language": arguments.target_language,
                "translated_text": result.translated_text,
                "provider": result.provider_id,
                "provider_version": result.provider_version,
                "model_id": result.model_id,
                "model_digest": result.model_digest,
                "route": list(result.route),
                "preservation_checks": [
                    item.model_dump(mode="json")
                    for item in validate_preservation(
                        arguments.text, result.translated_text
                    )
                ],
            }
        elif arguments.command == "initialize-project":
            backend = reasoning_backend or _codex_backend(arguments)
            request = ProjectInitializationRequest.model_validate_json(
                arguments.request.read_text(encoding="utf-8")
            )
            capabilities = default_capability_registry()
            service = ProjectInitializationService(
                formulation_service=ProjectFormulationService(backend, capabilities),
                demonstration_adapter=SinglePassAdapter(backend, capabilities),
            )
            collection = None
            if request.mode in {
                OnboardingMode.DEMONSTRATION_DRIVEN,
                OnboardingMode.HYBRID,
            }:
                if arguments.demonstrations is None:
                    raise ValueError(
                        "demonstration-driven and hybrid initialization require --demonstrations"
                    )
                collection = ingest_collection(
                    arguments.demonstrations,
                    arguments.workspace.resolve() / "demonstrations",
                    project_id=request.project_id,
                )
            outcome = service.initialize(request, collection=collection)
            destination = arguments.output.resolve()
            destination.mkdir(parents=True, exist_ok=True)
            package_path = destination / "project-package.json"
            ledger_path = destination / "knowledge-ledger.json"
            package_path.write_text(
                json.dumps(outcome.package.model_dump(mode="json"), indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
            )
            ledger_path.write_text(
                json.dumps(outcome.ledger.model_dump(mode="json"), indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
            )
            if outcome.formulation_report is not None:
                (destination / "formulation-report.json").write_text(
                    json.dumps(
                        outcome.formulation_report.model_dump(mode="json"),
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )
            if outcome.adaptation_report is not None:
                (destination / "adaptation-report.json").write_text(
                    json.dumps(
                        outcome.adaptation_report.model_dump(mode="json"),
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )
            payload = {
                "mode": outcome.mode.value,
                "package_path": str(package_path),
                "knowledge_ledger_path": str(ledger_path),
                "unresolved_count": len(outcome.package.unresolved),
                "capability_gap_count": len(outcome.package.capability_gaps),
            }
        elif arguments.command == "export-pilot-demonstration":
            application = ResearchApplication(
                arguments.workspace.resolve(), extraction_backend=_offline_backend()
            )
            export_result = PilotDemonstrationExporter(
                application, CollectionStore(application.database)
            ).export(arguments.collection_id, arguments.destination)
            payload = export_result.model_dump(mode="json")
        elif arguments.command == "collection-status":
            collection_run = CollectionStore(
                Database(arguments.workspace.resolve() / "hikari.sqlite3")
            ).get(arguments.collection_id)
            payload = collection_run.model_dump(mode="json")
            if progress := collection_run.row_quota_progress:
                payload["row_quota_progress"] = progress.model_dump(mode="json")
            payload["operator_summary"] = collection_operator_summary(collection_run)
        elif arguments.command == "discover-sources":
            provider = _collection_provider(arguments, arguments.workspace.resolve())
            result = ScientificDiscoveryService(provider).discover(DiscoveryObjective(
                scientific_need=" ".join(arguments.terminology), terminology=tuple(arguments.terminology),
                geographic_constraints=tuple(arguments.geography), temporal_constraints=tuple(arguments.period),
                max_queries=arguments.max_queries, max_selected_sources=arguments.max_sources,
                scout_local_terminology=arguments.scout_local_terminology,
            ))
            payload = result.model_dump(mode="json")
        elif arguments.command == "status":
            run = WorkflowStore(
                Database(arguments.workspace.resolve() / "hikari.sqlite3")
            ).get_run(arguments.run_id)
            payload = run.model_dump(mode="json")
        elif arguments.command == "run-local":
            backend = reasoning_backend or _codex_backend(arguments)
            package = load_project_package(arguments.package)
            multilingual = (
                _runtime_multilingual(
                    arguments, provider_override=translation_provider
                )
                if package.language_policy is not None
                or arguments.enable_multilingual
                else None
            )
            lifecycle = PackageLifecycleRegistry(
                Database(arguments.workspace.resolve() / "lifecycle.sqlite3")
            )
            application = ResearchApplication(
                arguments.workspace,
                extraction_backend=backend,
                lifecycle_registry=lifecycle,
                geocoding_provider=_workflow_geocoder(arguments, geocoding_provider),
                language_detector=multilingual[0] if multilingual else None,
                translation_provider=multilingual[1] if multilingual else None,
            )
            evidence = tuple(_evidence(path) for path in arguments.evidence) + _archived_evidence(
                arguments.workspace, arguments.evidence_artifact,
            )
            corpus = (
                FrozenEvidenceCorpus.model_validate_json(arguments.fixed_evidence_manifest.read_bytes())
                if arguments.fixed_evidence_manifest is not None
                else None
            )
            result = application.execute_local(
                package, _task(arguments.task), evidence,
                run_id=arguments.run_id,
                approval=ExecutionApproval.EXPERIMENTAL if arguments.pilot else ExecutionApproval.APPROVED,
                max_operations=arguments.max_operations,
                frozen_corpus=corpus,
                artifact_resources=_bound_inputs(arguments.artifact_input),
            )
            payload = result.model_dump(mode="json")
        elif arguments.command == "resume":
            backend = reasoning_backend or _codex_backend(arguments)
            multilingual = (
                _runtime_multilingual(
                    arguments, provider_override=translation_provider
                )
                if arguments.enable_multilingual
                or _run_uses_multilingual(arguments.workspace, arguments.run_id)
                else None
            )
            application = ResearchApplication(
                arguments.workspace,
                extraction_backend=backend,
                geocoding_provider=_workflow_geocoder(arguments, geocoding_provider),
                language_detector=multilingual[0] if multilingual else None,
                translation_provider=multilingual[1] if multilingual else None,
            )
            human_input = (
                {"human-review": {
                    "approved_for_review": True,
                    "actor": arguments.review_actor,
                    "rationale": arguments.review_rationale,
                }}
                if arguments.approve_human_gate
                else None
            )
            payload = application.resume(
                arguments.run_id,
                human_input=human_input,
                max_operations=arguments.max_operations,
            ).model_dump(mode="json")
        elif arguments.command == "review":
            application = ResearchApplication(
                arguments.workspace, extraction_backend=_offline_backend()
            )
            event = getattr(application.review, arguments.action)(
                arguments.observation_id,
                reviewer_id=arguments.reviewer_id,
                rationale=arguments.rationale,
            )
            payload = event.model_dump(mode="json")
        elif arguments.command in {"run-collection", "resume-collection"}:
            workspace = arguments.workspace.resolve()
            stopped = (arguments.command == "resume-collection" and CollectionStore(
                Database(workspace / "hikari.sqlite3"),
            ).get(arguments.collection_id).state in TERMINAL_COLLECTION_STATES)
            backend = reasoning_backend or (_offline_backend() if stopped else _codex_backend(arguments))
            collection_package = (
                load_project_package(arguments.package)
                if arguments.command == "run-collection"
                else None
            )
            needs_multilingual = arguments.enable_multilingual or (
                collection_package is not None and collection_package.language_policy is not None
            )
            multilingual = (
                _runtime_multilingual(arguments, provider_override=translation_provider)
                if not stopped and needs_multilingual
                else None
            )
            application = ResearchApplication(
                workspace,
                extraction_backend=backend,
                geocoding_provider=None if stopped else _workflow_geocoder(arguments, geocoding_provider),
                lifecycle_registry=PackageLifecycleRegistry(
                    Database(workspace / "lifecycle.sqlite3")
                ),
                language_detector=multilingual[0] if multilingual else None,
                translation_provider=multilingual[1] if multilingual else None,
            )
            coordinator = CollectionCoordinator(application, planning_backend=backend)
            if arguments.command == "resume-collection":
                collection_result = coordinator.resume(
                    arguments.collection_id,
                    provider=None if stopped else _collection_provider(arguments, workspace),
                    max_rounds_per_call=arguments.max_rounds_per_call,
                )
            else:
                package = collection_package
                if package is None:
                    raise ValueError("collection package is unavailable")
                coverage = package.coverage_objective
                required_attributes = (
                    coverage.required_attributes if coverage is not None else ()
                )
                task = _task(arguments.task)
                labels = (json.loads(arguments.reviewed_entity_labels.read_bytes())
                          if arguments.reviewed_entity_labels is not None else {})
                collection_result = coordinator.start(
                    package,
                    task,
                    provider=_collection_provider(arguments, workspace),
                    objective=DiscoveryObjective(
                        scientific_need=task.objective,
                        terminology=tuple(arguments.terminology),
                        initial_terminology=tuple(arguments.initial_terminology),
                        reviewed_entity_labels=labels,
                        geographic_constraints=tuple(arguments.geography),
                        temporal_constraints=tuple(arguments.period),
                        preferred_source_categories=tuple(
                            arguments.preferred_category
                        ),
                        preferred_domains=tuple(arguments.preferred_domain),
                        required_attributes=required_attributes,
                        scout_local_terminology=arguments.scout_local_terminology,
                    ),
                    collection_id=arguments.collection_id,
                    approval=ExecutionApproval.APPROVED,
                    strategy=arguments.strategy,
                    table_as_search=arguments.table_as_search,
                    row_quota=arguments.row_quota,
                    artifact_resources=_bound_inputs(arguments.artifact_input),
                    budget=CollectionBudget(
                        max_rounds=arguments.max_rounds,
                        max_follow_up_objectives=arguments.max_follow_up_objectives,
                        max_reasoning_calls=arguments.max_reasoning_calls,
                        max_tool_calls=arguments.max_tool_calls,
                        max_acquisition_requests=arguments.max_acquisition_requests,
                        max_acquisition_results=arguments.max_acquisition_results,
                        max_acquisition_bytes=arguments.max_acquisition_bytes,
                    ),
                    max_rounds_per_call=arguments.max_rounds_per_call,
                )
            payload = collection_result.model_dump(mode="json")
            if progress := collection_result.row_quota_progress:
                payload["row_quota_progress"] = progress.model_dump(mode="json")
        else:
            application = ResearchApplication(
                arguments.workspace, extraction_backend=_offline_backend()
            )
            payload = application.export(
                arguments.destination,
                workflow_run_id=arguments.run_id,
            ).model_dump(mode="json")
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

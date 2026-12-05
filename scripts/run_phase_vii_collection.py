"""Run a frozen candidate through bounded scientific discovery and collection."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from time import monotonic

from run_phase_vi_adaptation import write_summary
from run_phase_vi_development import EvidenceRecorder

from hikari.acquisition.base import AcquisitionError, AcquisitionProvider
from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.direct import DirectHttpConfig
from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.publisher_web import CodexWebDirectHttpProvider
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import ResearchApplication
from hikari.collection.models import CollectionBudget
from hikari.collection.service import CollectionCoordinator
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.discovery.service import DiscoveryObjective
from hikari.evaluation.study import write_study_artifact
from hikari.projects.loader import load_project_package, package_digest
from hikari.workbench.shared import codex_backend
from hikari.workflow.scientific_artifacts import ArtifactScope


def _provider(args: argparse.Namespace, root: Path, objective: DiscoveryObjective) -> AcquisitionProvider:
    budget = AcquisitionBudget(
        max_requests=args.max_requests, max_results=args.max_results, max_bytes=args.max_bytes,
    )
    if args.replay_corpus is not None:
        return ReplayAcquisitionProvider(args.replay_corpus, cache_root=root / "acquisition", budget=budget)
    executable = shutil.which("codex")
    if not executable or not objective.preferred_domains:
        raise ValueError("Live development requires Codex CLI and an explicit public publisher allowlist.")
    search_config = CodexWebConfig(
        executable=executable, scratch_root=root / "web-scratch", timeout_seconds=90,
        external_transfer_authorized=args.authorize_public_web or args.authorize_public_web_with_publisher_bytes,
        model=args.model, allowed_domains=objective.preferred_domains,
    )
    cache_root = root / "acquisition"
    if args.authorize_public_web_with_publisher_bytes:
        retrieval_config = DirectHttpConfig(
            external_transfer_authorized=True, allowed_domains=objective.preferred_domains,
        )
        return CodexWebDirectHttpProvider(search_config, retrieval_config, cache_root=cache_root, budget=budget)
    return CodexWebSearchProvider(search_config, cache_root=cache_root, budget=budget)


def draft_observations(app: ResearchApplication, run_ids: tuple[str, ...]) -> list[dict]:
    rows = []
    for run_id in run_ids:
        for observation in app.repository.list_observations(workflow_run_id=run_id):
            evidence = []
            for fragment_id in observation.evidence_fragment_ids:
                fragment = app.repository.get_fragment(fragment_id)
                artifact = app.repository.get_artifact(fragment.artifact_id)
                evidence.append({
                    "fragment_id": fragment_id, "source_uri": artifact.source_uri,
                    "content_sha256": artifact.content_hash, "publisher": artifact.publisher,
                    "location": fragment.location.model_dump(mode="json", exclude_none=True),
                })
            rows.append({
                "run_id": run_id, "observation": observation.model_dump(mode="json"), "evidence": evidence,
                "review_status": app.review.status(observation.observation_id).value,
                "validator_outcomes": [
                    item.scientific_outcome
                    for item in app.repository.validations_for(observation.observation_id)
                ],
            })
    return rows


def save_drafts(app: ResearchApplication, run_id: str, output: Path) -> dict:
    workflow = app.workflow_store.get_run(run_id).workflow
    scope = ArtifactScope(
        project_id=workflow.project_id, package_digest=workflow.package_digest,
        task_id=workflow.task.task_id, run_id=run_id,
    )
    artifact_service = app.artifact_workflows
    stored = artifact_service.inspect(run_id)
    write_summary(output / "artifact-inspection.json", stored)
    drafts = output / "drafts-for-review"
    drafts.mkdir()
    extensions = {"application/vnd.apache.parquet": ".parquet", "application/geo+json": ".geojson",
                  "text/csv": ".csv"}
    outputs = {}
    for name, reference in stored["deliverables"].items():
        content = artifact_service.store.read(reference["artifact_id"], scope=scope)
        filename = name + extensions.get(reference["media_type"], ".json")
        (drafts / filename).write_bytes(content)
        outputs[name] = {"file": filename, "sha256": hashlib.sha256(content).hexdigest(),
                         "artifact_type": reference["artifact_type"]}
    return outputs


def run(args: argparse.Namespace) -> dict:
    package = load_project_package(args.candidate)
    task = ScientificTask.model_validate_json(args.task.read_bytes())
    objective = DiscoveryObjective.model_validate_json(args.objective.read_bytes())
    output = args.output.resolve()
    output.mkdir(parents=True)
    recorder = EvidenceRecorder(
        codex_backend(output, authorized=True, model=args.model, timeout_seconds=120), output, args.max_calls,
    )
    app = ResearchApplication(output / "work", extraction_backend=recorder, allow_unregistered_experimental=True)
    provider = _provider(args, output, objective)
    budget = CollectionBudget(
        max_rounds=args.max_rounds, max_follow_up_objectives=args.max_rounds - 1,
        max_acquisition_requests=args.max_requests, max_acquisition_results=args.max_results,
        max_acquisition_bytes=args.max_bytes, max_reasoning_calls=args.max_calls, max_tool_calls=0,
    )
    result = {
        "case": task.task_id, "task_sha256": hashlib.sha256(args.task.read_bytes()).hexdigest(),
        "package_sha256": package_digest(package), "evidence_route": provider.evidence_route, "model": args.model,
        "replay_corpus_sha256": hashlib.sha256(args.replay_corpus.read_bytes()).hexdigest() if args.replay_corpus else None,
        "budget": budget.model_dump(mode="json"), "review_authority": "pending", "evaluation_scope": "development_only",
    }
    started = monotonic()
    try:
        run = CollectionCoordinator(app).start(
            package, task, provider=provider, objective=objective, collection_id=task.task_id,
            approval=ExecutionApproval.EXPERIMENTAL, budget=budget,
            table_as_search=args.table_as_search, row_quota=args.row_quota,
        )
    except (ValueError, AcquisitionError) as exc:
        result.update(state="blocked", error=str(exc))
    else:
        write_study_artifact(output / "collection.json", run)
        run_ids = tuple(item.workflow_run_id for item in run.rounds if item.workflow_run_id)
        observations = draft_observations(app, run_ids)
        write_summary(output / "observations-for-review.json", {"observations": observations})
        result.update(
            state=run.state.value, observations=len(observations), rounds=len(run.rounds),
            stop_reason=run.stop_reason, artifact_run_id=run.artifact_run_id,
            error=run.error, artifact_finalization_error=run.artifact_finalization_error,
        )
        if run.artifact_run_id:
            result["drafts"] = save_drafts(app, run.artifact_run_id, output)
    events = provider.cache.events()
    write_summary(output / "acquisition-events.json", {"events": [event.model_dump(mode="json") for event in events]})
    result.update(
        acquisition_requests=provider.budget.requests, acquisition_events=len(events),
        reasoning_calls=len(recorder.usages), wall_seconds=round(monotonic() - started, 2),
        reported_input_tokens=sum(item.input_tokens or 0 for item in recorder.usages if item),
        reported_output_tokens=sum(item.output_tokens or 0 for item in recorder.usages if item),
    )
    write_summary(output / "summary.json", result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--objective", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--max-calls", type=int, default=9, choices=range(1, 17))
    parser.add_argument("--max-rounds", type=int, default=2, choices=range(1, 5))
    parser.add_argument("--max-requests", type=int, default=6, choices=range(1, 13))
    parser.add_argument("--max-results", type=int, default=15)
    parser.add_argument("--max-bytes", type=int, default=100_000)
    parser.add_argument("--table-as-search", action="store_true")
    parser.add_argument("--row-quota", type=int)
    parser.add_argument("--authorize-reviewed-transfer", action="store_true", required=True)
    route = parser.add_mutually_exclusive_group(required=True)
    route.add_argument("--replay-corpus", type=Path)
    route.add_argument("--authorize-public-web", action="store_true")
    route.add_argument("--authorize-public-web-with-publisher-bytes", action="store_true",
                       help="authorize Codex public search and direct HTTP retrieval of publisher originals")
    print(json.dumps(run(parser.parse_args()), indent=2))


if __name__ == "__main__":
    main()

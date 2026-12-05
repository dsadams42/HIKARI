"""Replay the learned hotel formula binding against verified public publisher evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from time import monotonic
from typing import Any

from run_phase_vi_adaptation import write_summary
from run_phase_vi_development import EvidenceRecorder
from run_phase_vii_collection import draft_observations

from hikari.application.services import EvidenceInput, FrozenEvidenceCorpus, ResearchApplication
from hikari.backends.base import ReasoningBackend
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.compiler import PRE_WORKFLOW_CAPABILITY_ORDER, ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ExecutionBudget, ReasoningRequest, ReasoningResult, ReasoningStatus, ValidationReport
from hikari.evaluation.study import write_study_artifact
from hikari.evidence.models import ArtifactType, SourceArtifact
from hikari.evidence.parsing import parse_evidence
from hikari.projects.loader import load_project_package, package_content_digest, package_digest
from hikari.projects.models import ProjectPackage
from hikari.resolution.models import EntityCandidate
from hikari.workbench.shared import codex_backend


ROOT = Path(__file__).resolve().parents[1]
CASE = "oasis-p7-component-scenario-hamburg"
SCENARIO_AUTHORITY = "developer_supplied_conditional_test_only"
WITHHELD_ARGUMENT = "scenario_guestsPerRoom"
PUBLISHER_URL = (
    "https://stories.hilton.com/emea/releases/"
    "conrad-hotels-resorts-debuts-in-germany-with-opening-of-conrad-hamburg"
)


def _verified_excerpt(snapshot: Path) -> tuple[EvidenceInput, dict[str, Any]]:
    checks = json.loads((ROOT / "benchmarks/phase_viii/acquisition/publisher-byte-checks.json").read_text())
    check = checks["cases"][CASE]
    snapshot_bytes = snapshot.read_bytes()
    digest = hashlib.sha256(snapshot_bytes).hexdigest()
    if (check["public_source"] != PUBLISHER_URL or digest != check["content_hash"]
            or len(snapshot_bytes) != check["bytes"] or not check["exact_excerpt_found"]):
        raise ValueError("The archived Hilton publisher bytes do not match the documented public snapshot.")
    artifact = SourceArtifact(
        artifact_id="publisher-snapshot", source_uri=PUBLISHER_URL, artifact_type=ArtifactType.WEBPAGE,
        content_hash=digest, local_path=str(snapshot), media_type=check["media_type"], publisher="Hilton",
    )
    parsed = parse_evidence(artifact, snapshot_bytes)
    count_index, = (
        index for index, fragment in enumerate(parsed.fragments)
        if check["exact_excerpt"] in fragment.content and fragment.location.model_dump(
            mode="json", exclude_none=True,
        ) == check["fragment_locator"]
    )
    date_index, = (
        index for index in range(max(0, count_index - 16), count_index)
        if parsed.fragments[index].content == "September 18, 2025"
    )
    lead_index, = (
        index for index in range(date_index, count_index)
        if parsed.fragments[index].content == "HAMBURG, Germany -"
    )
    date, title = parsed.fragments[date_index:date_index + 2]
    if "Opening of Conrad Hamburg" not in title.content:
        raise ValueError("The verified publication date does not belong to the Conrad Hamburg article heading.")
    lead = parsed.fragments[lead_index:count_index + 1]
    excerpt = f"{date.content}\n{title.content}\n{' '.join(fragment.content for fragment in lead)}".encode()
    metadata = {
        "evidence_fidelity": "bounded_public_excerpt_from_verified_publisher_snapshot",
        "publisher_snapshot_sha256": digest, "publisher_snapshot_url": PUBLISHER_URL,
        "publisher_snapshot_parser": parsed.parser,
        "publisher_snapshot_locators": [
            item.location.model_dump(mode="json", exclude_none=True) for item in (date, title, *lead)
        ],
        "excerpt_sha256": hashlib.sha256(excerpt).hexdigest(),
    }
    return EvidenceInput(
        source_uri=PUBLISHER_URL, media_type="text/plain", content=excerpt,
        publisher="Hilton", language="en", metadata=metadata,
    ), metadata


def _scenario_task(package: ProjectPackage) -> tuple[ScientificTask, list[str]]:
    rows = json.loads((ROOT / "benchmarks/phase_vii/oasis/development/cases.json").read_text())
    task = ScientificTask.model_validate(next(row["task"] for row in rows if row["task"]["task_id"] == CASE))
    if task.parameters.get("scenario_authority") != SCENARIO_AUTHORITY:
        raise ValueError("The case lacks the original developer-only hypothetical authority.")
    declared = {item.input_path for item in package.task_variables}
    return task.model_copy(update={"parameters": {
        key: value for key, value in task.parameters.items() if key in declared
    }}), sorted(set(task.parameters) - declared)


def _replay_key(request: ReasoningRequest) -> str:
    if request.request_id.startswith("extract-"):
        context = request.context
        return "extraction:" + package_content_digest({
            "evidence": context["evidence_fragments"], "schema": request.output_schema,
        })
    observation = request.context.get("observation")
    if request.request_id.startswith("semantic-validation-") and isinstance(observation, dict):
        return "semantic-validation:" + package_content_digest({
            "observation": {key: observation.get(key) for key in (
                "attribute_id", "entity_id", "value", "unit", "temporal_context", "scientific_context",
                "geographic_context", "evidence_fragment_ids",
            )},
            "evidence": request.context.get("evidence_fragments"),
        })
    return f"unrecognized-stage:{request.request_id}"


class ArchivedReasoningReplay(ReasoningBackend):
    def __init__(self, directory: Path) -> None:
        self.outputs = {}
        self.hits = []
        self.misses = []
        for path in sorted(directory.glob("*-request.json")):
            request = ReasoningRequest.model_validate_json(path.read_bytes())
            response_path = path.with_name(path.name.replace("-request.json", "-response.json"))
            if response_path.is_file():
                result = ReasoningResult.model_validate_json(response_path.read_bytes())
                if result.status is ReasoningStatus.SUCCEEDED and result.structured_output is not None:
                    self.outputs[_replay_key(request)] = result.structured_output

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        key = _replay_key(request)
        output = self.outputs.get(key)
        if output is None:
            self.misses.append(key)
            errors = ("No same-evidence response was recorded for this stage.",)
            return ReasoningResult(
                status=ReasoningStatus.FAILED, backend_name="archived-replay", errors=errors,
                validation=ValidationReport(valid=False, errors=errors),
            )
        self.hits.append(key)
        return MockReasoningBackend(output).reason(request)


def _run_arm(
    package: ProjectPackage, task: ScientificTask, evidence: EvidenceInput, frozen: FrozenEvidenceCorpus,
    output: Path, backend: ReasoningBackend, limit: int, *, workspace: Path | None = None,
) -> dict[str, Any]:
    application = ResearchApplication(workspace or output / "work", extraction_backend=backend,
                                      allow_unregistered_experimental=True)
    execution = application.execute_fixed_evidence(
        package, task, (evidence,), corpus=frozen, run_id=task.task_id,
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=ExecutionBudget(max_reasoning_calls=limit, max_tool_calls=0, max_retries=0),
    )
    workflow = execution.workflow
    rows = draft_observations(application, (workflow.run_id,))
    write_study_artifact(output / "run.json", workflow)
    write_summary(output / "observations-for-review.json", {"observations": rows})
    formula_ids = {item.rule_id for item in package.formula_bindings}
    outputs = []
    for row in rows:
        observation = row["observation"]
        derivation = application.repository.derivation_for_output(observation["observation_id"])
        if derivation is not None and derivation.rule_id in formula_ids:
            outputs.append({
                "observation_id": observation["observation_id"], "value": observation["value"],
                "unit": observation["unit"], "interpretation": observation["scientific_context"]["estimate_status"],
                "review_status": row["review_status"], "validator_outcomes": row["validator_outcomes"],
                "derivation": derivation.model_dump(mode="json"),
            })
    abstentions = {
        operation_id: [item for item in record.output.get("rule_abstentions", ()) if item["rule_id"] in formula_ids]
        for operation_id, record in workflow.operations.items()
        if record.output and operation_id in {"evidence-synthesis", "deterministic-transformation"}
    }
    return {
        "state": workflow.state.value, "reasoning_calls": workflow.reasoning_calls, "tool_calls": workflow.tool_calls,
        "observations": len(rows), "formula_outputs": outputs, "formula_abstentions": abstentions,
        "operation_errors": {key: value.error for key, value in workflow.operations.items() if value.error},
    }


def run(args: argparse.Namespace) -> dict[str, Any]:
    source, snapshot = _verified_excerpt(args.source)
    package = load_project_package(args.candidate)
    learned_digest = package_digest(package)
    if not package.formula_bindings:
        raise ValueError("The candidate has no learned formula binding.")
    language_overlay = None
    if package.language_policy is not None:
        if not args.original_english_only:
            raise ValueError("Use the declared original-English treatment for this public excerpt to omit translation providers.")
        language_steps = {"language_identification", "evidence_translation"}
        prior_language_policy = package.language_policy.model_dump(mode="json")
        package = ProjectPackage.model_validate({
            **package.model_dump(), "package_version": package.package_version + "-original-english",
            "language_policy": None,
            "required_capabilities": tuple(item for item in package.required_capabilities if item not in language_steps),
            "agents": tuple(agent.model_copy(update={
                "capabilities": tuple(item for item in agent.capabilities if item not in language_steps),
            }) for agent in package.agents if set(agent.capabilities) - language_steps),
            "workflow": {
                **package.workflow,
                "steps": [step for step in package.workflow.get("steps", []) if step not in language_steps],
            },
        })
        language_overlay = {
            "classification": "entire_fixed_excerpt_is_original_english",
            "omitted_capabilities": sorted(language_steps),
            "original_policy_sha256": package_content_digest(prior_language_policy),
        }
    scoped_reference = None
    if args.entity_reference is not None:
        if package.entity_resolution_candidates or "entity_resolution" not in package.required_capabilities:
            raise ValueError("Use a scoped public identity reference only with an unanchored resolver.")
        reference = json.loads(args.entity_reference.read_bytes())
        if reference["source_url"] != source.source_uri or reference["publisher_snapshot_sha256"] != snapshot["publisher_snapshot_sha256"]:
            raise ValueError("The declared entity reference must cite the verified publisher snapshot.")
        anchor = EntityCandidate.model_validate(reference["candidate"])
        package = ProjectPackage.model_validate({
            **package.model_dump(), "package_version": package.package_version + "-scoped",
            "entity_resolution_candidates": (anchor,),
        })
        scoped_reference = {"sha256": hashlib.sha256(args.entity_reference.read_bytes()).hexdigest(),
                            "classification": "supplied_public_entity_anchor_for_fixed_evidence_diagnostic"}
    task, omitted = _scenario_task(package)
    if WITHHELD_ARGUMENT not in task.parameters or not any(
        formula.applies(task.parameters) for formula, _ in package.ordered_formula_bindings()
    ):
        raise ValueError("The candidate does not bind the complete authorized case.")
    missing = task.model_copy(update={
        "task_id": CASE + ("-missing-analyst-replay" if args.replay_complete else "-missing-analyst"),
        "parameters": {key: value for key, value in task.parameters.items() if key != WITHHELD_ARGUMENT},
    })
    frozen = FrozenEvidenceCorpus.prepare(
        (source,), preparer="Phase VIII development", scope=task.objective,
        declaration="Frozen bounded English extract from the verified public publisher snapshot. Scientific output is a draft.",
    )
    compiler = ProjectExecutionCompiler(default_capability_registry())
    checked = {}
    for arm in (task, missing):
        result = compiler.compile(
            package, arm, approval=ExecutionApproval.EXPERIMENTAL,
            externally_satisfied_capabilities=PRE_WORKFLOW_CAPABILITY_ORDER,
        )
        checked[arm.task_id] = {"compiled": result.workflow is not None, "errors": result.report.errors}
    summary: dict[str, Any] = {
        "classification": "development_hypothetical_pending_independent_review", "evidence_route": "fixed_public_excerpt",
        "learned_package_sha256": learned_digest, "execution_package_sha256": package_digest(package),
        "fixed_corpus_sha256": frozen.corpus_digest, "source": snapshot, "scoped_entity_reference": scoped_reference,
        "original_english_treatment": language_overlay,
        "preflight": checked, "omitted_nonpackage_task_fields": omitted, "withheld_parameter": WITHHELD_ARGUMENT,
    }
    args.output.mkdir(parents=True, exist_ok=True)
    write_study_artifact(args.output / "frozen-corpus.json", frozen)
    if scoped_reference or language_overlay:
        write_study_artifact(args.output / "scoped-execution-package.json", package)
    if args.check_only or not all(item["compiled"] for item in checked.values()):
        write_summary(args.output / "summary.json", summary)
        return summary

    started = monotonic()
    if args.replay_complete is None:
        complete_dir = args.output / "complete"
        complete_dir.mkdir()
        backend = EvidenceRecorder(
            codex_backend(complete_dir, authorized=args.authorize_public_snapshot_transfer, model=args.model,
                          timeout_seconds=120), complete_dir, args.max_calls,
        )
        summary["complete"] = _run_arm(package, task, source, frozen, complete_dir, backend, args.max_calls)
        summary.update(
            fresh_model_calls=len(backend.usages),
            reported_input_tokens=sum(item.input_tokens or 0 for item in backend.usages if item is not None),
            reported_output_tokens=sum(item.output_tokens or 0 for item in backend.usages if item is not None),
        )
        write_summary(args.output / "summary.json", summary)
    else:
        complete_dir = args.replay_complete.resolve()
        recorded = json.loads((complete_dir.parent / "summary.json").read_text())
        if (recorded["fixed_corpus_sha256"] != frozen.corpus_digest
                or recorded["execution_package_sha256"] != summary["execution_package_sha256"]
                or "complete" not in recorded):
            raise ValueError("The archived complete arm must use this exact frozen corpus and execution package.")
        summary.update(complete=recorded["complete"], fresh_model_calls=0,
                       complete_arm_receipt=str(complete_dir.parent / "summary.json"))
    replay = ArchivedReasoningReplay(complete_dir)
    missing_dir = args.output / "missing-analyst"
    missing_dir.mkdir()
    summary["missing_analyst"] = _run_arm(
        package, missing, source, frozen, missing_dir, replay, args.max_calls, workspace=complete_dir / "work",
    )
    summary.update(
        missing_arm_replayed_response_count=len(replay.hits),
        missing_arm_unmatched_request_count=len(replay.misses), wall_seconds=round(monotonic() - started, 2),
    )
    write_summary(args.output / "summary.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--entity-reference", type=Path)
    parser.add_argument("--original-english-only", action="store_true")
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--max-calls", type=int, default=8, choices=range(1, 17))
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--replay-complete", type=Path)
    parser.add_argument("--authorize-public-snapshot-transfer", action="store_true")
    args = parser.parse_args()
    if not (args.check_only or args.replay_complete or args.authorize_public_snapshot_transfer):
        parser.error("Authorize transfer of the verified public development material before model reasoning.")
    print(json.dumps(run(args), indent=2))


if __name__ == "__main__":
    main()

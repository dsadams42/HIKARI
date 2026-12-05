"""Run a frozen candidate on bounded public development excerpts without accepting its outputs."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from time import monotonic
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from run_phase_vi_adaptation import write_summary

from hikari.application.services import (
    EvidenceInput,
    FrozenEvidenceCorpus,
    ResearchApplication,
)
from hikari.backends.base import ReasoningBackend
from hikari.compiler.artifact_composition import ARTIFACT_EXTENSION
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import ExecutionBudget, ReasoningRequest, ReasoningResult
from hikari.evaluation.study import write_study_artifact
from hikari.projects.loader import load_project_package, package_digest
from hikari.projects.models import ProjectPackage
from hikari.resolution.models import EntityCandidate
from hikari.workbench.shared import codex_backend
from hikari.workflow.scientific_artifacts import ArtifactScope


class PublicEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_url: HttpUrl
    publisher: str = Field(min_length=1, max_length=140)
    locator: str = Field(min_length=1, max_length=240)
    excerpt: str = Field(min_length=1, max_length=1500)
    language: str = Field(default="en", min_length=2, max_length=8)


class DevelopmentCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    task: ScientificTask
    sources: tuple[PublicEvidence, ...] = Field(min_length=1, max_length=4)
    scoped_entity_candidates: tuple[EntityCandidate, ...] = Field(default=(), max_length=4)


class EvidenceRecorder(ReasoningBackend):
    def __init__(self, backend: ReasoningBackend, directory: Path, limit: int) -> None:
        self.backend = backend
        self.directory = directory
        self.limit = limit
        self.usages = []

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        if len(self.usages) >= self.limit or request.available_tools:
            raise ValueError("The development run exceeded its tool-free reasoning limit.")
        self.usages.append(None)
        prefix = f"{len(self.usages):02d}"
        write_study_artifact(self.directory / f"{prefix}-request.json", request)
        result = self.backend.reason(request)
        self.usages[-1] = result.usage
        trace = tuple(event.model_copy(update={"payload": {}}) for event in result.trace)
        write_study_artifact(self.directory / f"{prefix}-response.json", result.model_copy(update={"trace": trace}))
        return result


def run(candidate: Path, case_file: Path, output: Path, model: str, limit: int) -> dict[str, Any]:
    if not 1 <= limit <= 8:
        raise ValueError("Choose a reasoning limit between 1 and 8.")
    case_bytes = case_file.read_bytes()
    case = DevelopmentCase.model_validate_json(case_bytes)
    package = load_project_package(candidate)
    learned_package_sha = package_digest(package)
    if case.scoped_entity_candidates:
        if package.entity_resolution_candidates or len(case.sources) != 1:
            raise ValueError("A development anchor is limited to one report in a package without existing candidates.")
        package = ProjectPackage.model_validate({
            **package.model_dump(), "package_version": package.package_version + "-scoped",
            "entity_resolution_candidates": case.scoped_entity_candidates,
        })
    evidence = tuple(
        EvidenceInput(
            source_uri=str(source.source_url), media_type="text/plain", content=source.excerpt.encode(),
            publisher=source.publisher, language=source.language,
            metadata={"source_locator": source.locator, "evidence_fidelity": "bounded_public_excerpt"},
        ) for source in case.sources
    )
    corpus = FrozenEvidenceCorpus.prepare(
        evidence, preparer="Phase VI development investigator", scope=case.task.objective,
        declaration="Bounded public source passages for development. External adjudication remains pending.",
    )
    output.mkdir(parents=True)
    if case.scoped_entity_candidates:
        write_study_artifact(output / "scoped-development-candidate.json", package)
    write_study_artifact(output / "frozen-corpus.json", corpus)
    backend = EvidenceRecorder(codex_backend(output, authorized=True, model=model, timeout_seconds=120), output, limit)
    application = ResearchApplication(output / "work", extraction_backend=backend, allow_unregistered_experimental=True)
    started = monotonic()
    result: dict[str, Any] = {
        "case": case.task.task_id, "case_sha256": hashlib.sha256(case_bytes).hexdigest(), "sources": len(case.sources),
        "package_sha256": package_digest(package), "learned_package_sha256": learned_package_sha,
        "scoped_identity_candidates": len(case.scoped_entity_candidates), "frozen_corpus_sha256": corpus.corpus_digest,
        "model": model, "tool_calls": 0, "review_authority": "pending", "evaluation_scope": "development_only",
    }
    try:
        execution = application.execute_fixed_evidence(
            package, case.task, evidence, corpus=corpus, run_id=case.task.task_id,
            approval=ExecutionApproval.EXPERIMENTAL,
            budget=ExecutionBudget(max_reasoning_calls=limit, max_tool_calls=0, max_retries=0),
        )
    except ValueError as exc:
        result.update(state="blocked", error=str(exc))
    else:
        run_result = execution.workflow
        write_study_artifact(output / "run.json", run_result)
        observations = []
        for item in application.repository.list_observations(workflow_run_id=run_result.run_id):
            observations.append({
                "observation_id": item.observation_id, "attribute_id": item.attribute_id, "value": item.value,
                "unit": item.unit, "entity_id": item.entity_id, "reference_context": item.temporal_context,
                "scientific_context": item.scientific_context, "missing_reason": item.missing_reason,
                "source_fragment_ids": item.evidence_fragment_ids, "review": application.review.status(item.observation_id).value,
                "validator_dispositions": [
                    validation.scientific_outcome for validation in application.repository.validations_for(item.observation_id)
                ],
            })
        write_summary(output / "observations-for-review.json", {"observations": observations})
        result.update(
            state=run_result.state.value, observations=len(observations),
            operation_errors={key: value.error for key, value in run_result.operations.items() if value.error},
        )
        if ARTIFACT_EXTENSION in package.extensions:
            service = application.artifact_workflows
            detail = service.inspect(run_result.run_id)
            scope = ArtifactScope(project_id=package.project_id, package_digest=run_result.workflow.package_digest,
                                  task_id=case.task.task_id, run_id=run_result.run_id)
            drafts = output / "drafts-for-review"
            drafts.mkdir()
            files = {}
            for name, ref in detail["deliverables"].items():
                content = service.store.read(ref["artifact_id"], scope=scope)
                suffix = ".parquet" if ref["media_type"] == "application/vnd.apache.parquet" else ".json"
                filename = name + suffix
                (drafts / filename).write_bytes(content)
                files[name] = {"file": filename, "sha256": hashlib.sha256(content).hexdigest(),
                               "artifact_type": ref["artifact_type"]}
            result["drafts"] = files
    result.update(
        reasoning_calls=len(backend.usages), wall_seconds=round(monotonic() - started, 2),
        reported_input_tokens=sum(item.input_tokens or 0 for item in backend.usages if item is not None),
        reported_output_tokens=sum(item.output_tokens or 0 for item in backend.usages if item is not None),
    )
    write_summary(output / "summary.json", result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--authorize-public-excerpt-transfer", action="store_true", required=True)
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--max-calls", type=int, default=8)
    args = parser.parse_args()
    print(json.dumps(run(args.candidate, args.case, args.output, args.model, args.max_calls), indent=2))


if __name__ == "__main__":
    main()

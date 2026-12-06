"""Run an actual-model displacement case against a declared public-evidence boundary."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from pyarrow import parquet
from shapely import from_wkb
from shapely.geometry import mapping, shape

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(HERE.parents[2] / "formal_evaluation_readiness"))
# When executed as a script, avoid shadowing the existing runner with this file.
from importlib.util import module_from_spec, spec_from_file_location

from verification import MODEL, ReceiptedBackend, write

from hikari.application.artifact_runs import ArtifactResource
from hikari.application.services import EvidenceInput, FrozenEvidenceCorpus, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ExecutionBudget, ReasoningRequest, ReasoningResult
from hikari.initialization.artifact_formulation import (
    ArtifactFormulationRequest,
    build_composed_candidate,
    propose_composed_workflow,
)
from hikari.initialization.formulation import ProjectFormulationService
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage

_readiness = spec_from_file_location("readiness_displacement", HERE.parents[2] / "formal_evaluation_readiness/run_displacement.py")
assert _readiness and _readiness.loader
_readiness_module = module_from_spec(_readiness)
_readiness.loader.exec_module(_readiness_module)
archive_run = _readiness_module.archive_run

APPROVAL = ExecutionApproval.EXPERIMENTAL
SUPPLIED = ("information_discovery", "information_acquisition", "document_parsing")
AUTHORITY = (
    "Record directly source-backed measures of displaced people, their units, reporting grain, population definition, "
    "report or observation period, qualifiers, uncertainty and attribution where available. Preserve distinct counts "
    "and location evidence without aggregating unrelated groups or interpreting properties as people. Link only "
    "with evidence of compatible entity, reporting grain, location role and time. Preserve unresolved and partial "
    "observations. Never allocate grouped counts to individual sites or use generic administrative areas as shelter "
    "geography. Do not infer coordinates, spatial extent, source method, date, precision, or present status."
)
PRODUCTS = {
    "population": "parquet_table",
    "geography": "geoparquet_dataset",
    "relationships": "parquet_table",
    "linked_spatial": "geoparquet_dataset",
    "unresolved": "geographic_resolution_report",
    "readback": "artifact_readback_report",
}
PRODUCT_PURPOSE = (
    "Build draft population, geography, relationship, and linked spatial outputs with parseable keys and evidence. "
    "Keep measured population and separately supported geography even if correspondence fails. Distinguish cohort "
    "totals from sites. Withhold unsupported links and document the reason. A supported partial output may be combined "
    "with typed empty unavailable products. All scientific judgments and products require independent review."
)


def load(path: Path) -> Any:
    return json.loads(path.read_bytes())


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def checked_input(folder: Path, filename: str, fingerprint: str) -> bytes:
    candidate = (folder / filename).resolve()
    if candidate.parent != folder.resolve():
        raise ValueError("Input filename must resolve to a direct child of the declared public input folder.")
    content = candidate.read_bytes()
    if digest(content) != fingerprint:
        raise ValueError(f"Frozen public input hash differs for {filename}.")
    return content


def prepare(case: dict, folder: Path) -> tuple[tuple[EvidenceInput, ...], dict[str, ArtifactResource]]:
    sources = []
    for source in case["sources"]:
        checked_input(folder, source["publisher_file"], source["publisher_sha256"])
        evidence = checked_input(folder, source["evidence_file"], source["evidence_sha256"])
        sources.append(EvidenceInput(
            source_uri=source["source_uri"], publisher=source["publisher"], language=source["language"],
            media_type="text/plain", content=evidence,
            metadata={key: source[key] for key in (
                "source_id", "source_locator", "evidence_fidelity", "publisher_sha256",
            )},
        ))
    resources = {}
    reference = case.get("reference_geography")
    if reference:
        checked_input(folder, reference["publisher_file"], reference["publisher_sha256"])
        evidence = checked_input(folder, reference["evidence_file"], reference["evidence_sha256"])
        data = json.loads(evidence)
        if data.get("type") != "FeatureCollection" or not data.get("features"):
            raise ValueError("A declared public geometry reference must be a nonempty FeatureCollection.")
        for feature in data["features"]:
            geometry = shape(feature["geometry"])
            if geometry.is_empty or not geometry.is_valid:
                raise ValueError("A declared public geometry reference contains invalid geometry.")
        resources[reference["name"]] = ArtifactResource(
            content=evidence, media_type=reference["media_type"], source_uri=reference["source_uri"],
            source_sha256=reference["publisher_sha256"],
        )
    return tuple(sources), resources


class AccountedBackend(ReceiptedBackend):
    """Enforce a call ceiling and stop admitting calls at the observed token threshold."""

    def __init__(self, output: Path, max_calls: int, token_stop: int, model: str, timeout_seconds: float):
        super().__init__(output, max_calls, model=model, timeout_seconds=timeout_seconds)
        self.token_stop = token_stop
        self.entries = []
        self.stage = "observation_formulation"

    def usage(self) -> dict:
        known = [entry["usage"] for entry in self.entries if entry.get("usage") is not None]
        input_tokens = sum(item["input_tokens"] or 0 for item in known)
        cached = sum(item["cached_input_tokens"] or 0 for item in known)
        output_tokens = sum(item["output_tokens"] or 0 for item in known)
        counts_missing = sum(
            entry.get("usage") is None
            or entry["usage"]["input_tokens"] is None
            or entry["usage"]["output_tokens"] is None
            for entry in self.entries
        )
        return {
            "attempted_calls": self.calls, "calls_with_missing_token_counts": counts_missing,
            "reported_input_tokens": input_tokens, "reported_cached_input_tokens": cached,
            "reported_output_tokens": output_tokens, "reported_gross_tokens": input_tokens + output_tokens,
            "admission_threshold_gross_tokens": self.token_stop, "admission_limit_calls": self.max_calls,
            "calls": self.entries,
        }

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        prior = self.usage()
        if prior["reported_gross_tokens"] >= self.token_stop or prior["calls_with_missing_token_counts"]:
            raise ValueError("Displacement reasoning has reached its observed-token admission limit or unreported usage.")
        if self.calls >= self.max_calls:
            raise ValueError("Displacement reasoning call allowance exhausted.")
        entry = {"request_id": request.request_id, "stage": self.stage}
        self.entries.append(entry)
        started = time.monotonic()
        try:
            result = super().reason(request)
            entry["status"] = result.status.value
            entry["usage"] = result.usage.model_dump(mode="json") if result.usage is not None else None
            return result
        finally:
            entry["wall_seconds"] = round(time.monotonic() - started, 3)
            write(self.output.parent / "usage.json", self.usage())


def review_records(output: Path, case_id: str, case: dict, summary: dict) -> dict:
    observation_file = output / "drafts/observations-and-evidence.json"
    sources = {item["source_uri"]: item for item in case["sources"]}
    claims = []
    for entry in load(observation_file) if observation_file.exists() else []:
        observed = entry["observation"]
        claims.append({
            "claim_id": observed["observation_id"], "entity": observed["entity_id"],
            "attribute": observed["attribute_id"], "field": observed["attribute_id"],
            "value": observed["value"], "unit": observed["unit"],
            "context": {name: observed.get(name) for name in (
                "scientific_context", "temporal_context", "geographic_context", "uncertainty", "missing_reason",
            )},
            "status": entry["review_status"], "validation": entry["validation"],
            "citations": [{
                "source_id": sources.get(ref["source_uri"], {}).get("source_id", ref["fragment"]["artifact_id"]),
                "source_uri": ref["source_uri"], "source_url": ref["source_uri"], "publisher": ref["publisher"],
                "source_sha256": ref["source_sha256"], "source_locator": ref["source_locator"],
                "fragment_id": ref["fragment"]["fragment_id"], "quote": ref["fragment"]["content"],
                "location": ref["fragment"]["location"],
            } for ref in entry["evidence"]],
        })
    products = summary.get("deliverables", {})
    product_rows = {}
    for name in ("population", "geography", "relationships", "linked_spatial"):
        path = output / "drafts" / f"{name}.parquet"
        if not path.exists():
            continue
        values = parquet.read_table(path).to_pylist()
        for row in values:
            if isinstance(row.get("geometry"), bytes):
                row["geometry"] = mapping(from_wkb(row["geometry"]))
        product_rows[name] = values
    return {
        "case_id": case_id, "objective": case["scope"], "source_boundary": summary["source_boundary"],
        "operational_outcome": summary["outcome"], "runtime_state": summary.get("state"),
        "usage": summary.get("usage", {}), "sources": list(sources.values()),
        "claims": claims, "population": product_rows.get("population", []),
        "geography": product_rows.get("geography", []), "relationships": product_rows.get("relationships", []),
        "linked_spatial": product_rows.get("linked_spatial", []), "products": products,
        "declared_reference": case.get("reference_geography"),
        "release": "draft_only", "scientific_review": "pending",
    }


def compile_run(compiler, package, task, budget, path):
    compilation = compiler.compile(
        package, task, approval=APPROVAL, externally_satisfied_capabilities=SUPPLIED, budget=budget,
    )
    write(path, compilation.report.model_dump(mode="json"))
    return compilation


def replay_proposals(source: Path, output: Path, case: dict, roster_sha256: str, model: str):
    original_boundary = load(source / "boundary.json")
    original_summary = load(source / "summary.json")
    if (original_boundary["roster_sha256"] != roster_sha256 or original_boundary["case"] != case
            or original_summary["model"] != model):
        raise ValueError("The archived formulation must match the frozen case, public source boundary and model.")
    files = {}
    for filename in (
        "observation-package.json", "composition-request.json", "model/call-01.result.json", "model/call-02.result.json",
    ):
        content = (source / filename).read_bytes()
        destination = output / "replayed-model-proposals" / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        files[filename] = digest(content)
    package = ProjectPackage.model_validate_json((source / "observation-package.json").read_bytes())
    if package_digest(package) != original_summary["observation_package_sha256"]:
        raise ValueError("The replayed observation package differs from its original recorded digest.")
    result = load(source / "model/call-02.result.json")
    if result["status"] != "succeeded" or result["structured_output"] is None:
        raise ValueError("The archived artifact proposal must include the original completed model response.")
    write(output / "proposal-replay.json", {
        "source": str(source), "exact_original_payload_sha256": files, "new_formulation_calls": 0,
        "composition_scope": "Replay the archived model proposal through current typed structural validation.",
        "readback_binding": "Canonicalize only a deliverable alias with the same exact producer and output port.",
    })
    return package, MockReasoningBackend(result["structured_output"]), load(source / "composition-request.json")


def execute(args, roster: dict, case: dict, evidence, references):
    args.output.mkdir(parents=True)
    started = time.monotonic()
    summary = {
        "case_id": args.case, "partition": roster["partition"], "outcome": "started",
        "source_boundary": roster["boundary"], "acquisition_autonomy": "not_assessed_operator_staged",
        "geographic_input": "operator_staged_publisher_reference" if references else "source_text_only",
        "model": args.model, "scientific_review": "pending", "release": "draft_only",
        "reasoning_backend_timeout_seconds": args.timeout_seconds,
        "authority": "provisional_evaluation_authority", "formal_evaluation": True, "execution_kind": "none",
        "treatment": "scoped_observations_and_partial_composition" if args.revised else "strict_baseline",
    }
    if args.replay_proposals:
        summary["treatment"] = "diagnostic_replay_of_original_proposals"
    write(args.output / "summary.json", summary)
    reasoning = None
    try:
        model_objective = f'{case["scope"]} {AUTHORITY} {case["geographic_authority"]}'
        task = ScientificTask(task_id=args.case, objective=model_objective, parameters={})
        corpus = FrozenEvidenceCorpus.prepare(
            evidence, preparer="Formal Study B public-evidence boundary", scope=case["scope"],
            declaration="Frozen public publisher evidence supplied by the experimental operator.",
        )
        write(args.output / "frozen-corpus.json", corpus.model_dump(mode="json"))
        write(args.output / "boundary.json", {
            "roster_sha256": digest(args.roster.read_bytes()), "case": case,
            "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
            "scientific_authority": AUTHORITY, "proposed_deliverables": PRODUCTS,
            "input_exposure": "No source text, publisher URI, or assessment labels during formulation or composition.",
            "treatment": summary["treatment"],
        })
        reasoning = AccountedBackend(
            args.output / "model", args.max_calls, args.token_stop, args.model, args.timeout_seconds,
        )
        registry = default_capability_registry()
        compiler = ProjectExecutionCompiler(registry)
        request = ProjectInitializationRequest(
            project_id=f"study-b-{args.case}", project_name="Displacement population and geographic correspondence",
            mode=OnboardingMode.OBJECTIVE_DRIVEN, objective=model_objective,
            intended_downstream_use="Provisional scientific products for independent review.",
        )
        composition_backend = reasoning
        replayed_request = None
        if args.replay_proposals:
            observation_package, composition_backend, replayed_request = replay_proposals(
                args.replay_proposals, args.output, case, digest(args.roster.read_bytes()), args.model,
            )
        else:
            formulation = ProjectFormulationService(reasoning, registry).formulate(
                request, output_directory=args.output / "formulation",
                scientific_task_brief={
                    "scientific_requirements": {
                        "requested_products": list(PRODUCTS), "scientific_authority": model_objective,
                    },
                    "feasibility": {"proposal": {"evidence_mode": "local"}},
                },
                **({"observation_stage_only": True} if args.revised else {}),
            )
            observation_package = formulation.package
        write(args.output / "observation-package.json", observation_package.model_dump(mode="json"))
        summary["observation_package_sha256"] = package_digest(observation_package)

        reasoning.stage = "artifact_composition"
        composition_request = ArtifactFormulationRequest(
            objective=f'{PRODUCT_PURPOSE} {case["geographic_authority"]}',
            inputs={name: "geographic_dataset" for name in references},
            deliverables=PRODUCTS,
        )
        composition_document = composition_request.model_dump(mode="json")
        if replayed_request is not None and replayed_request != composition_document:
            raise ValueError("The archived composition request differs from the current scientific interface.")
        write(args.output / "composition-request.json", composition_document)
        proposal = propose_composed_workflow(
            observation_package, composition_request, backend=composition_backend, registry=registry,
            external_transfer_authorized=True,
            **({"allow_partial_deliverables": True} if args.revised else {}),
        )
        write(args.output / "composition.json", proposal.model_dump(mode="json"))
        summary["composition_unresolved"] = proposal.unresolved
        if args.revised:
            summary["composition_omitted_deliverables"] = proposal.omitted_deliverables
        runtime_budget = ExecutionBudget(
            max_reasoning_calls=args.max_calls - 2, max_tool_calls=0, max_retries=0, timeout_seconds=900,
        )
        package, active_references = observation_package, {}
        if proposal.workflow is not None and not proposal.unresolved:
            candidate = build_composed_candidate(
                observation_package, proposal, package_version=observation_package.package_version + "-composed",
            )
            write(args.output / "candidate.json", candidate.model_dump(mode="json"))
            compilation = compile_run(
                compiler, candidate, task, runtime_budget, args.output / "compilation.json",
            )
            if compilation.workflow is not None:
                allowed = proposal.observation_handoff.reference_inputs
                package = candidate
                active_references = {name: references[name] for name in allowed}
                summary["execution_kind"] = "model_composed"
            else:
                summary["composition_unresolved"] = compilation.report.errors
        if summary["execution_kind"] == "none":
            compilation = compile_run(
                compiler, observation_package, task, runtime_budget, args.output / "observation-compilation.json",
            )
            if compilation.workflow is None:
                summary["outcome"] = "observation_compile_blocked"
                return
            summary["execution_kind"] = "model_observation_only"

        reasoning.stage = "scientific_execution"
        app = ResearchApplication(args.output / "work", extraction_backend=reasoning,
                                  allow_unregistered_experimental=True)
        run = app.execute_fixed_evidence(
            package, task, evidence, corpus=corpus, run_id=args.case, approval=APPROVAL,
            artifact_resources=active_references, budget=runtime_budget,
        ).workflow
        summary.update(archive_run(app, run, args.output))
        summary["formal_evaluation"] = True
        summary["outcome"] = run.state.value
    except Exception as exc:  # Preserve unsuccessful scheduled attempts alongside successful executions.
        summary["outcome"] = "error"
        summary["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        summary["wall_seconds"] = round(time.monotonic() - started, 3)
        if reasoning is not None:
            summary["usage"] = reasoning.usage()
        write(args.output / "summary.json", summary)
        try:
            write(args.output / "review-input.json", review_records(args.output, args.case, case, summary))
        except (KeyError, ValueError, TypeError, OSError) as exc:
            write(args.output / "review-input-error.json", {"error": f"{type(exc).__name__}: {exc}"})
        print(args.case, summary["outcome"], summary["execution_kind"], flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roster", type=Path, default=HERE / "roster-a.json")
    parser.add_argument("--case", required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--max-calls", type=int, default=9)
    parser.add_argument("--token-stop", type=int, default=200_000)
    parser.add_argument("--timeout-seconds", type=float, default=110)
    parser.add_argument("--replay-proposals", type=Path,
                        help="Use archived observation package and actual model artifact response without new formulation calls.")
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--revised", action="store_true",
                        help="Use staged observation formulation and permit disclosed partial draft deliverables.")
    parser.add_argument("--authorize-public-transfer", action="store_true")
    args = parser.parse_args()
    if args.max_calls < 3 or args.token_stop < 1 or args.timeout_seconds <= 0:
        parser.error("Allow two proposal calls, at least one scientific execution call and a positive timeout.")
    if args.replay_proposals and not args.revised:
        parser.error("Use the revised case interface to replay its original proposals.")
    if args.output.resolve().is_relative_to(REPO):
        parser.error("Archive raw receipts outside the Git worktree.")
    if not args.preflight_only and not args.authorize_public_transfer:
        parser.error("Actual-model execution requires authorization to transfer the declared public source evidence.")
    roster = load(args.roster)
    case = roster["cases"].get(args.case)
    if case is None:
        parser.error("Case is not in the declared frozen roster.")
    evidence, references = prepare(case, args.inputs)
    if args.preflight_only:
        args.output.mkdir(parents=True)
        write(args.output / "preflight.json", {
            "case_id": args.case, "status": "source_digests_verified_no_model_calls",
            "roster_sha256": digest(args.roster.read_bytes()), "sources": len(evidence),
            "reference_geometry": list(references), "requested_products": PRODUCTS,
        })
        return
    execute(args, roster, case, evidence, references)


if __name__ == "__main__":
    main()

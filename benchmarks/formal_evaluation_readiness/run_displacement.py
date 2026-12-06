"""Run frozen public development evidence through the composed displacement pathway."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

from pyarrow import BufferReader, parquet
from verification import REPO, ReceiptedBackend, write

from hikari.application.artifact_runs import ArtifactResource
from hikari.application.services import (
    EvidenceInput,
    FrozenEvidenceCorpus,
    ResearchApplication,
)
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ExecutionBudget
from hikari.projects.loader import load_project_package, package_digest
from hikari.projects.models import ProjectPackage
from hikari.workflow.scientific_artifacts import ArtifactScope

PHASE_VII = REPO / "benchmarks/phase_vii/displacement"
PHASE_VIII = REPO / "benchmarks/phase_viii/displacement"
sys.path.insert(0, str(PHASE_VIII / "historical"))
sys.path.insert(0, str(PHASE_VIII))
from prepare_harvey_publisher_page import load_prepared_case
from replay_census_continuity import candidate as census_candidate
from run_harvey_continuity import reference_resources, validate_historical_graph

APPROVAL = ExecutionApproval.EXPERIMENTAL
SUPPLIED_CAPABILITIES = ("information_discovery", "information_acquisition", "document_parsing")


def read(path: Path):
    return json.loads(path.read_bytes())


def source_evidence(case: dict) -> tuple[EvidenceInput, ...]:
    return tuple(EvidenceInput(
        source_uri=source["source_url"], content=source["excerpt"].encode(), media_type="text/plain",
        publisher=source["publisher"], language="en",
        metadata={"source_locator": source["locator"], "evidence_fidelity": "bounded_public_excerpt"},
    ) for source in case["sources"])


def case_inputs(name: str, source: Path, venue: Path | None, historical_reference: Path | None = None):
    if name == "census":
        original = read(source / "run.json")
        resources = read(source / "work/runs" / original["run_id"] / "resources.json")
        observation_package = ProjectPackage.model_validate(resources["package"])
        if package_digest(observation_package) != original["workflow"]["package_digest"]:
            raise ValueError("Archived Census source package does not match the original recorded digest.")
        package = census_candidate(observation_package, prepare_reference=False)
        development = PHASE_VII / "development"
        case = read(development / "census-hps-cycle09.json")
        task = ScientificTask.model_validate(case["task"])
        evidence = source_evidence(case)
        FrozenEvidenceCorpus.model_validate_json((source / "frozen-corpus.json").read_bytes()).verify(evidence)
        publisher = read(PHASE_VII / "source-fingerprints.json")["states2024.zip"]
        references = {"reference_geography": ArtifactResource(
            content=(development / "census-2024-states.geojson").read_bytes(),
            media_type="application/geo+json", source_uri=publisher["url"], source_sha256=publisher["sha256"],
        )}
    elif name == "harvey":
        if venue is None:
            raise ValueError("The Harvey treatment requires its separate diagnostic venue archive.")
        package = load_project_package(source / "candidate.json")
        validate_historical_graph(package)
        task, evidence = load_prepared_case(source)
        references = reference_resources(venue)
        if historical_reference is not None:
            package, references["historical_reference"] = bind_historical_reference(package, historical_reference)
    else:
        pilot = REPO / "benchmarks/phase_vi/displacement"
        case = read(pilot / "development/population-identity-pilot.json")
        task = ScientificTask.model_validate(case["task"])
        evidence = source_evidence(case)
        package = load_project_package(pilot / "receipts/scoped-development-candidate.json")
        references = {}
    return package, task, evidence, references




def preserve_harvey_attribution_span(
    task: ScientificTask, evidence: tuple[EvidenceInput, ...],
) -> tuple[ScientificTask, tuple[EvidenceInput, ...]]:
    """Make two exact contiguous page spans available with whitespace normalized."""
    if len(evidence) != 1 or evidence[0].metadata.get("evidence_fidelity") != "bounded_exact_publisher_pdf_text":
        raise ValueError("The citation-window treatment requires the original byte-verified publisher PDF page.")
    original = evidence[0]
    page = original.content.decode()
    heading_start = page.index("A meeting of the City Council was held")
    heading_end = page.index("\n\n", heading_start)
    briefing_start = page.index("MAYOR’S REPORT")
    briefing_end = len(page.rstrip())
    windows = (
        ("dated-meeting-venue-heading", heading_start, heading_end),
        ("mayor-report-from-speaker-through-count", briefing_start, briefing_end),
    )
    derived = tuple(EvidenceInput(
        source_uri=original.source_uri, publisher=original.publisher, language=original.language,
        media_type="text/plain", content=" ".join(page[start:end].split()).encode(),
        metadata={
            **original.metadata, "source_locator": f"Houston City Council minutes, p. 1, {label}",
            "evidence_fidelity": "contiguous_exact_publisher_page_words_whitespace_normalized",
            "derived_from_sha256": hashlib.sha256(original.content).hexdigest(),
            "source_character_start": start, "source_character_end": end,
        },
    ) for label, start, end in windows)
    adjusted = task.model_copy(update={
        "task_id": "historical-harvey-attribution-span-readiness",
        "objective": task.objective + (
            " The contiguous dated heading and entire provided briefing span preserve the evidence for the count."
            " For any speaker attribution, cite the contiguous briefing span identifying the speaker and the count."
            " Also cite the dated venue heading when attributing the count to the reported venue and date."
        ),
    })
    return adjusted, (*evidence, *derived)


def bind_historical_reference(package: ProjectPackage, manifest_path: Path):
    """Bind a separate operator-declared venue point as a provisional location-only draft."""
    manifest = read(manifest_path)
    geographic_path = manifest_path.parent / manifest["geojson"]
    if geographic_path.parent.resolve() != manifest_path.parent.resolve():
        raise ValueError("The reference GeoJSON must be beside its authority manifest.")
    content = geographic_path.read_bytes()
    if hashlib.sha256(content).hexdigest() != manifest["geojson_sha256"]:
        raise ValueError("The historical reference does not match its declared digest.")
    expected = {item.entity.entity_id for item in package.entity_resolution_candidates}
    reference = json.loads(content)
    if reference.get("type") != "FeatureCollection" or not reference.get("features"):
        raise ValueError("Supply a bounded nonempty historical reference FeatureCollection.")
    for feature in reference["features"]:
        if (feature["properties"].get("entity_id") not in expected
                or feature["geometry"].get("type") != "Point"):
            raise ValueError("Historical reference features need a declared venue identity and point geometry.")
    graph = deepcopy(package.extensions["artifact_workflow"])
    resolver = next(step for step in graph["steps"] if step["capability_id"] == "geographic_reference_resolution")
    resolver["configuration"].update({
        "geometry_types": ["Point"],
        "reference_vintage": manifest["reference_vintage"],
        "reference_valid_from": manifest["reference_valid_from"],
        "reference_valid_through": manifest["reference_valid_through"],
        "reference_basis": manifest["reference_basis"],
    })
    candidate = ProjectPackage.model_validate({
        **package.model_dump(), "package_version": package.package_version + "-venue-point",
        "extensions": {**package.extensions, "artifact_workflow": graph},
    })
    validate_historical_graph(candidate)
    return candidate, ArtifactResource(
        content=content, media_type="application/geo+json", source_uri=manifest["source_uri"],
        source_sha256=manifest["source_sha256"],
    )



def bind_harvey_report_date(package: ProjectPackage, task: ScientificTask) -> tuple[ProjectPackage, ScientificTask]:
    """Apply a narrower developer-selected reporting-date rule to the existing graph."""
    graph = deepcopy(package.extensions["artifact_workflow"])
    assembler = next(step for step in graph["steps"] if step["capability_id"] == "scientific_record_assembly")
    fields = assembler["configuration"]["fields"]
    fields["reference_start"]["required"] = False
    fields["report_date"] = fields.pop("reference_end")
    resolver = next(step for step in graph["steps"] if step["capability_id"] == "geographic_reference_resolution")
    resolver["configuration"].update(observation_start_field="report_date", observation_end_field=None)
    candidate = ProjectPackage.model_validate({
        **package.model_dump(), "package_version": package.package_version + "-report-date",
        "extensions": {**package.extensions, "artifact_workflow": graph},
    })
    validate_historical_graph(candidate)
    adjusted = task.model_copy(update={
        "task_id": "historical-harvey-report-date-readiness",
        "objective": task.objective + (
            " For the named-venue location-anchor product, treat the dated City Council briefing as a single"
            " report date. Provide the supported briefing date as the latest report date. Retain any"
            " measurement interval or explicit start only if separately evidenced, otherwise withhold it."
            " The briefing date provides no hour, tally interval, or onset of historical shelter occupancy."
        ),
    })
    return candidate, adjusted


def archive_run(app, run, output: Path) -> dict:
    write(output / "run.json", run.model_dump(mode="json"))
    scope = ArtifactScope(project_id=run.workflow.project_id, package_digest=run.workflow.package_digest,
                          task_id=run.workflow.task.task_id, run_id=run.run_id)
    store = app.artifact_workflows.store
    drafts = output / "drafts"
    drafts.mkdir()
    observations = []
    for observation in app.repository.list_observations(workflow_run_id=run.run_id):
        citations = []
        for identifier in observation.evidence_fragment_ids:
            fragment = app.repository.get_fragment(identifier)
            source = app.repository.get_artifact(fragment.artifact_id)
            citations.append({
                "fragment": fragment.model_dump(mode="json"), "source_uri": source.source_uri,
                "source_sha256": source.content_hash, "publisher": source.publisher,
                "source_locator": source.metadata.get("source_locator"),
                "evidence_fidelity": source.metadata.get("evidence_fidelity"),
            })
        observations.append({
            "observation": observation.model_dump(mode="json"), "evidence": citations,
            "review_status": app.review.status(observation.observation_id).value,
            "validation": [entry.model_dump(mode="json")
                           for entry in app.repository.validations_for(observation.observation_id)],
        })
    write(drafts / "observations-and-evidence.json", observations)
    materialization = run.operations.get("artifact-inputs")
    handoff = materialization.output if materialization is not None else None
    deliverables = {}
    if handoff:
        write(drafts / "observation-handoff.json", handoff)
        for name, artifact_id in handoff["artifacts"].items():
            ref = store.resolve(artifact_id, scope=scope)
            if ref.artifact_type != "scientific_dataset":
                continue
            data = store.read(artifact_id, scope=scope)
            suffix = "parquet" if ref.media_type == "application/vnd.apache.parquet" else "json"
            (drafts / f"supported-{name}.{suffix}").write_bytes(data)
    if "artifact-review" in run.operations:
        detail = app.artifact_workflows.inspect(run.run_id)
    else:
        observation_review = run.operations.get("human-review")
        detail = {"deliverables": {}, "review": observation_review.output if observation_review else None}
    for name, ref in detail["deliverables"].items():
        content = store.read(ref["artifact_id"], scope=scope)
        if hashlib.sha256(content).hexdigest() != ref["content_hash"]:
            raise ValueError("Draft bytes differ from their scoped artifact reference.")
        is_parquet = ref["media_type"] == "application/vnd.apache.parquet"
        suffix = "parquet" if is_parquet else "json"
        (drafts / f"{name}.{suffix}").write_bytes(content)
        if is_parquet:
            table = parquet.read_table(BufferReader(content))
            metadata = table.schema.metadata or {}
            details = {"rows": table.num_rows, "fields": table.column_names,
                       **({"geo": json.loads(metadata[b"geo"])} if b"geo" in metadata else {})}
        else:
            details = {"report": json.loads(content)}
        deliverables[name] = {"reference": ref, **details}
    write(drafts / "review.json", detail["review"])
    return {
        "state": run.state.value, "reasoning_calls": run.reasoning_calls, "tool_calls": run.tool_calls,
        "observation_count": len(observations), "package_sha256": run.workflow.package_digest,
        "operation_errors": {name: status.error for name, status in run.operations.items() if status.error},
        "deliverables": deliverables, "formal_evaluation": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("census", "harvey", "venezuela"))
    parser.add_argument("--source", type=Path, default=Path("."))
    parser.add_argument("--venue", type=Path)
    parser.add_argument("--historical-reference", type=Path, help="Separate operator-declared Harvey point manifest.")
    parser.add_argument("--harvey-attribution-span", action="store_true",
                        help="Add exact contiguous date and briefing spans derived from the preserved publisher PDF.")
    parser.add_argument("--harvey-report-date", action="store_true",
                        help="Use a single documented report date under the retrospective venue-anchor policy.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-calls", type=int)
    parser.add_argument("--compile-only", action="store_true")
    parser.add_argument("--authorize-reviewed-transfer", action="store_true")
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(REPO):
        parser.error("Keep development execution receipts outside the publication repository.")
    if not args.compile_only and not args.authorize_reviewed_transfer:
        parser.error("Live reasoning requires authorization to transfer the reviewed public inputs.")
    if (args.historical_reference is not None or args.harvey_attribution_span or args.harvey_report_date
            ) and args.case != "harvey":
        parser.error("The historical point and reporting options apply to the Harvey case.")
    if args.harvey_report_date and (args.historical_reference is None or not args.harvey_attribution_span):
        parser.error("Supply the reference manifest and contiguous citation spans for the report-date treatment.")
    package, task, evidence, references = case_inputs(args.case, args.source, args.venue, args.historical_reference)
    if args.harvey_attribution_span:
        task, evidence = preserve_harvey_attribution_span(task, evidence)
    if args.harvey_report_date:
        package, task = bind_harvey_report_date(package, task)
    corpus = FrozenEvidenceCorpus.prepare(
        evidence, preparer="Readiness development verification", scope=task.objective,
        declaration="Fixed public source evidence. Position and population products require separate scientific review.",
    )
    compiler = ProjectExecutionCompiler(default_capability_registry())
    compilation = compiler.compile(
        package, task, approval=APPROVAL, externally_satisfied_capabilities=SUPPLIED_CAPABILITIES,
    )
    args.output.mkdir(parents=True)
    write(args.output / "compilation.json", compilation.report.model_dump(mode="json"))
    write(args.output / "candidate.json", package.model_dump(mode="json"))
    write(args.output / "frozen-corpus.json", corpus.model_dump(mode="json"))
    if args.historical_reference is not None:
        write(args.output / "historical-reference-manifest.json", read(args.historical_reference))
    if compilation.workflow is None:
        raise SystemExit("The case failed to compile. Consult compilation.json.")
    if args.compile_only:
        return
    limit = args.max_calls if args.max_calls is not None else (24 if args.case == "census" else 9)
    backend = ReceiptedBackend(args.output / "model", limit)
    app = ResearchApplication(args.output / "work", extraction_backend=backend,
                              allow_unregistered_experimental=True)
    run = app.execute_fixed_evidence(
        package, task, evidence, corpus=corpus, run_id=task.task_id, approval=APPROVAL,
        budget=ExecutionBudget(max_reasoning_calls=limit, max_tool_calls=0, max_retries=0, timeout_seconds=2400),
        artifact_resources=references,
    ).workflow
    summary = archive_run(app, run, args.output)
    write(args.output / "summary.json", summary)
    print(args.case, summary["state"], summary["observation_count"], flush=True)


if __name__ == "__main__":
    main()

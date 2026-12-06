
"""Fixed-evidence execution and source-first review adapters for Experiment 003."""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from hikari.application.study import _isolation_probe, capture_study_run
from hikari.compiler.models import ScientificTask
from hikari.core.contracts import ExecutionBudget
from hikari.evaluation.scientific_review import (
    ContextFact, ReviewAbstention, ReviewArgument, ReviewAuthority, ReviewCase, ReviewCitation,
    ReviewClaim, ReviewDerivation, ReviewEvidence, ReviewFormula, ReviewRequirement, ScientificSubmission,
)
from hikari.evaluation.study import StudyCorpus, StudyRunSpec, StudySource, canonical_digest
from hikari.evidence.models import Entity
from hikari.projects.loader import load_project_package, package_digest
from hikari.projects.output_design import OutputDesign
from hikari.resolution.models import EntityCandidate
from hikari.transformations.formula_models import ArgumentSource, FormulaArgumentBinding, FormulaBinding, ScientificFormula
from hikari.workbench.shared import codex_backend


MEASURE = "measure_value"
DERIVED = "conditional_expected_persons"


def read(path):
    return json.loads(path.read_bytes())


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def evidence_bundle(row):
    allowed = set(row["discovery"]["allowed_domains"])
    sources, review = [], []
    for index, item in enumerate(row["sources"], 1):
        uri = urlsplit(item["source_url"])
        if uri.scheme != "https" or uri.hostname not in allowed or uri.username or uri.password:
            raise ValueError("The fixed corpus uses an out-of-scope source.")
        excerpt = "\n".join((item["title"],
                            f"Publisher {item['publisher']}. Publication date {item.get('publication_date') or 'not stated'}.",
                            f"Source locator {item['locator']}.",
                            item["excerpt"]))
        sources.append(StudySource(uri=item["source_url"], text=excerpt))
        review.append(ReviewEvidence(evidence_id=f"public-{index:02}", source_url=item["source_url"],
                                     locator=item["locator"], excerpt=excerpt))
    task = row["task"]
    corpus = StudyCorpus(corpus_id=f"corpus-{task['task_id']}", preparer="Experiment 003 source custody",
                         scope=task["objective"],
                         declaration="Fixed original-language passages with publisher and exact locators.",
                         sources=tuple(sources))
    return corpus, tuple(review)


def requirement_case(row, authority, specification):
    _, evidence = evidence_bundle(row)
    task = row["task"]
    p = task["parameters"]
    count = len(row["entities"])
    description = (
        "The specifically requested organizer-reported number of attendees or named group at the meeting."
        if row["measurement_kind"] == "direct"
        else "Operating guest-room inventory for the named hotel, preserving scope including suites when supported."
    )
    requirements = [ReviewRequirement(requirement_id=MEASURE, definition=description,
                                      entity=row["entities"][0] if count == 1 else None,
                                      required_fields=("unit", "entity", "time", "scope"), minimum_observations=count,
                                      unit_equivalences=(("people", "person"), ("attendees", "person"))
                                      if row["measurement_kind"] == "direct" else (("rooms", "room"),))]
    formulas = ()
    if p.get("scenario_id"):
        requirements.append(ReviewRequirement(requirement_id=DERIVED, definition="Conditional expected persons at night under the declared hypothetical scenario and authoritative formula.",
                                               entity=row["entities"][0], requires_derivation=True))
        bindings = tuple(
            FormulaArgumentBinding(argument_id=item.argument_id, source=ArgumentSource.SOURCE_OBSERVATION, selector=MEASURE)
            if item.search_eligible else
            FormulaArgumentBinding(argument_id=item.argument_id, source=ArgumentSource.ANALYST_ASSUMPTION,
                                   selector=item.allowed_task_paths[0])
            for item in specification.arguments
        )
        formulas = (ReviewFormula(
            formula=specification, binding=FormulaBinding(formula_id=specification.formula_id,
                                                         formula_version=specification.version, arguments=bindings),
            parameters=tuple(ContextFact(key=key, value=value) for key,value in sorted(p.items())),
        ),)
    documents = (ReviewAuthority(authority_id="experiment-003-scientific-contract",
                                 provenance="experiment_specific",
                                 content=json.dumps(authority, ensure_ascii=False, sort_keys=True)),)
    return ReviewCase(case_id=task["task_id"], task_objective=task["objective"], requirements=tuple(requirements),
                      evidence=evidence, authority_documents=documents, formulas=formulas)


def scoped_identity_package(package, row):
    if "entity_resolution" not in package.required_capabilities or package.entity_resolution_candidates:
        return package
    parameters = row["task"]["parameters"]
    primary = parameters["facility_class"]
    vocabulary = {primary}
    vocabulary.update(
        item["entity_type"] for item in package.ontology.get("entity_types", [])
        if isinstance(item, dict) and isinstance(item.get("entity_type"), str)
    )
    candidates = tuple(
        EntityCandidate(entity=Entity(
            entity_id="public-" + canonical_digest([row["task"]["task_id"], name, kind])[:20],
            semantic_type=kind, labels=(name,),
            attributes={"municipality":parameters["locality"],"country":parameters["country"]},
        ))
        for name in row["entities"] for kind in sorted(vocabulary)
    )
    return type(package).model_validate({
        **package.model_dump(), "entity_resolution_candidates": candidates,
    })


def bind_fixed_task(package, row, authority):
    task = ScientificTask.model_validate(row["task"])
    known = {var.input_path for var in package.task_variables}
    parameters = {key:value for key,value in task.parameters.items() if key in known}
    return task.model_copy(update={"objective": task.objective + "\n\nShared scientific authority\n"
                                  + json.dumps(authority,ensure_ascii=False,sort_keys=True),
                                  "parameters":parameters})


def fixed_run(args):
    if args.canary is not None and _isolation_probe(args.canary).probe != "permission_denied":
        raise ValueError("Evaluator custody must be inaccessible before dispatch.")
    row = read(args.case)
    common = read(args.common)
    supplied = common["scientific_task_brief"]["scientific_requirements"]
    package = load_project_package(args.candidate)
    original_digest = package_digest(package)
    package = scoped_identity_package(package, row)
    task = bind_fixed_task(package, row, supplied)
    corpus, _ = evidence_bundle(row)
    output = args.output
    output.mkdir(parents=True)
    write(output/"execution-envelope.json",{
        "scientific_partition":row["partition"],"runtime_capture_class":"experimental supervised scientific drafts",
        "learned_package_digest":original_digest,"runtime_package_digest":package_digest(package),
        "task_sha256":canonical_digest(row),"corpus_digest":corpus.digest,
        "public_identity_overlay":package_digest(package)!=original_digest,
        "undeclared_task_parameters":sorted(set(row["task"]["parameters"])-task.parameters.keys()),
    })
    schema = OutputDesign.model_validate(common["training_scope"]["output_design"]).measurement_schema()
    spec = StudyRunSpec(
        arm_id=args.arm, experiment_id=getattr(args, "experiment_id", "oasis-experiment-003"), comparison="practical",
        treatment="t3_learned_package", route="compiled", replicate=args.replicate,
        framework_version=args.framework_version, framework_digest=args.framework_digest,
        task=task, corpus=corpus, output_schema=schema, package=package,
        approval={"actor":"experiment-003-operator","pilot_only":True,
                  "rationale":"Supervised research comparison of isolated scientific drafts on fixed public evidence."},
        model_configuration={"backend":"codex-cli","version":args.codex_version,"model":args.model},
        budget=ExecutionBudget(max_reasoning_calls=args.calls,max_tool_calls=0,max_retries=0,timeout_seconds=args.seconds),
    )
    backend = codex_backend(output, authorized=True, model=args.model, timeout_seconds=min(args.seconds,150))
    capture = capture_study_run(spec, output, backend=backend, evaluator_canary=args.canary)
    if args.canary and read(capture).get("isolation", {}).get("probe") != "permission_denied":
        raise ValueError("Final research draft execution did not demonstrate evaluator-custody isolation.")
    print(capture)


def submission_scope(scientific_context, *, direct=False):
    for name in ("inventory_scope", "population_scope", "scope", "measurement_scope"):
        if value := scientific_context.get(name):
            if isinstance(value, str):
                return value
    population = scientific_context.get("population")
    return population if direct and isinstance(population, str) and population.strip() else None


def submission_time(temporal_context, *, preserve_scientific_fields=True):
    roles = ("date", "effective_date", "event_date", "period")
    if preserve_scientific_fields:
        roles = ("date", "effective_date", "event_date", "observation_date",
                 "period", "reporting_period", "reporting_year", "reference_period")
    for role in roles:
        value = temporal_context.get(role)
        if isinstance(value, str) and value.strip():
            return value
        if preserve_scientific_fields and role == "reporting_year" and type(value) is int:
            return str(value)
    return None


def scientific_submission(row, directory, *, submission_id=None, preserve_scientific_fields=False):
    corpus, evidence = evidence_bundle(row)
    anchors = {fragment["fragment_id"]:(source,fragment["content"])
               for material, source in zip(corpus.sources, evidence, strict=True)
               for fragment in material.fragments()}
    captures = sorted(directory.glob("study-*/capture.json"))
    run_dir = captures[0].parent if len(captures) == 1 else None
    snapshot = run_dir/"draft-observations.json" if run_dir else None
    entries = read(snapshot).get("observations", []) if snapshot and snapshot.is_file() else []
    claims, abstentions = [], []
    has_formula = bool(row["task"]["parameters"].get("scenario_id"))
    entities, superseded = {}, set()
    database = run_dir/"workspace"/"hikari.sqlite3" if run_dir else None
    if database and database.is_file():
        with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as connection:
            for identifier, content in connection.execute("SELECT entity_id, content_json FROM entities"):
                entities[identifier] = json.loads(content)
            superseded.update(item[0] for item in connection.execute(
                "SELECT i.input_observation_id FROM derivation_inputs i JOIN derivations d USING(derivation_id) "
                "WHERE d.rule_id LIKE 'resolution-entity-%'"
            ))
    for entry in entries:
        o = entry["observation"]
        if o["observation_id"] in superseded:
            continue
        ctx = o.get("scientific_context") or {}
        temporal = o.get("temporal_context") or {}
        geographic = o.get("geographic_context") or {}
        entity = entities.get(o["entity_id"], {})
        names = entity.get("labels",[])
        label = next(iter(names), None)
        field = o["attribute_id"]
        if field not in ((MEASURE,DERIVED) if has_formula else (MEASURE,)):
            continue
        if o["value"] is None:
            if reason := o.get("missing_reason"):
                abstentions.append(ReviewAbstention(abstention_id=o["observation_id"],requirement_id=field,reason=reason))
            continue
        citations = []
        wanted_quote = o.get("extensions", {}).get("supporting_quote")
        for fragment_id in o["evidence_fragment_ids"]:
            if (entry_pair := anchors.get(fragment_id)) is None:
                continue
            source, part = entry_pair
            quote = (
                wanted_quote if isinstance(wanted_quote,str) and wanted_quote in part
                else part if part in source.excerpt else None
            )
            if quote and not any(c.evidence_id==source.evidence_id and c.quote==quote for c in citations):
                citations.append(ReviewCitation(evidence_id=source.evidence_id,quote=quote))
        lineage = o.get("extensions",{}).get("formula")
        derivation = None
        if isinstance(lineage,dict) and lineage.get("arguments"):
            derivation=ReviewDerivation(
                formula_id=lineage["formula_id"],formula_version=lineage["version"],
                arguments=tuple(ReviewArgument(argument_id=ident,value=data["value"],unit=data["unit"],source=data["source"])
                                for ident,data in lineage["arguments"].items()),
            )
        def facts(item):
            return tuple(ContextFact(key=k,value=v) for k,v in sorted(item.items()) if isinstance(v,(str,int,float,bool)))
        claims.append(ReviewClaim(
            claim_id=o["observation_id"],requirement_id=field,value=o["value"],unit=o.get("unit"),entity=label,
            time=submission_time(temporal, preserve_scientific_fields=preserve_scientific_fields),
            geography=geographic.get("municipality") or geographic.get("locality") or geographic.get("country"),
            scope=submission_scope(ctx, direct=preserve_scientific_fields and row["measurement_kind"]=="direct"),
            qualifier=ctx.get("qualifier") or (o.get("uncertainty") or {}).get("qualifier"),
            temporal_context=facts(temporal),scientific_context=facts(ctx),evidence=tuple(citations),derivation=derivation,
        ))
    workflow_file = run_dir/"workflow.json" if run_dir else None
    if workflow_file and workflow_file.is_file() and has_formula:
        workflow = read(workflow_file)["workflow"]
        seen = set()
        for key in ("deterministic-transformation","evidence-synthesis"):
            operation = workflow["operations"].get(key,{}).get("output") or {}
            for item in operation.get("rule_abstentions", ()):
                if not item.get("rule_id","").startswith("formula-"):
                    continue
                reason = " ".join(item.get("reasons",[]))
                missing = tuple(item.get("missing_dependency_ids", ()))
                if missing:
                    reason += " Missing arguments: " + ", ".join(missing) + "."
                if reason and reason not in seen:
                    seen.add(reason)
                    abstentions.append(ReviewAbstention(
                        abstention_id=f"rule-{canonical_digest(item)[:20]}", requirement_id=DERIVED, reason=reason,
                        missing_argument_ids=missing if preserve_scientific_fields else (),
                    ))
    return ScientificSubmission(submission_id=submission_id or directory.name,claims=tuple(claims),abstentions=tuple(abstentions))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("case","common","candidate","output"):
        parser.add_argument("--"+key,type=Path,required=True)
    parser.add_argument("--canary",type=Path)
    parser.add_argument("--experiment-id",default="oasis-experiment-003")
    for key in ("arm","framework-version","framework-digest","codex-version","model"):
        parser.add_argument("--"+key,required=True)
    for key in ("calls","seconds","replicate"):
        parser.add_argument("--"+key,type=int,required=True)
    fixed_run(parser.parse_args())


if __name__=="__main__":
    main()

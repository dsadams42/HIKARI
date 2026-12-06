"""Bounded Experiment 005 driver. Raw evidence and model records stay in the local archive."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from hikari.application.study import capture_study_run
from hikari.backends.base import ReasoningBackend
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import AgentDefinition, ExecutionBudget
from hikari.evaluation.scientific_review import (
    ContextFact, IndependentScientificEvaluator, ReviewAbstention, ReviewAuthority,
    ReviewCase, ReviewCitation, ReviewClaim, ReviewEvidence, ReviewRequirement,
    ScientificReviewContext, ScientificSubmission, SealedJudgment, SealedReconstruction,
)
from hikari.evaluation.study import StudyCorpus, StudyRunSpec, StudySource, canonical_digest
from hikari.initialization.formulation import FormulationError, ProjectFormulationService
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage
from hikari.projects.output_design import OutputDesign
from hikari.validation.models import ScientificValidationPolicy
from hikari.workbench.shared import codex_backend

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
START = "833ab722be9cd0e417b1b27e47c41e228cf766db"
MODEL = "gpt-5.6-luna"
BUNDLE = REPO / "benchmarks/phase_vi/oasis/germany-demonstrations"
REVIEWER = HERE.parent / "experiment_003/evaluator_context/reviewer_context.json"
ARMS = ("t0-r01", *(f"t{arm}-r{rep:02}" for arm in (1, 2) for rep in (1, 2, 3)))
LOCKED = ("protocol.md", "scientific-authority.json", "run_study.py", "test_projection.py")
TOKEN_CEILING = 10_000_000
TOKEN_BUFFER = 200_000
SECONDS = 7 * 3600
PREPARE_CALLS = 12


def read(path):
    return json.loads(path.read_bytes().decode("utf-8-sig"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def put(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_suffix(".tmp")
    stage.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stage.replace(path)


def command(*args):
    return subprocess.check_output(args, cwd=REPO, text=True, encoding="utf-8").strip()


def scopes(context):
    """Project one explicit scope label, retaining ambiguity for the original facts."""
    roles = ("inventory_scope", "population_scope", "scope", "measurement_scope",
             "population_or_inventory_scope", "population_or_inventory_definition")
    values = {value.strip() for role in roles if isinstance((value := context.get(role)), str) and value.strip()}
    return next(iter(values)) if len(values) == 1 else None


def time_role(context):
    for role in ("event_date", "observation_date", "effective_date", "date",
                 "period", "reporting_period", "reference_period", "reporting_year"):
        value = context.get(role)
        if isinstance(value, str) and value.strip():
            return value
        if role == "reporting_year" and type(value) is int:
            return str(value)
    return None


def sources_and_case(row, authority):
    sources, evidence = [], []
    for index, (title, publisher, locator, excerpt) in enumerate(row["sources"], 1):
        url = f'https://experiment-005.example.invalid/{row["id"]}/document-{index}'
        text = "\n".join((title, f"Publisher: {publisher}.", f"Locator: {locator}.", excerpt))
        sources.append(StudySource(uri=url, text=text))
        evidence.append(ReviewEvidence(evidence_id=f"document-{index}", source_url=url, locator=locator, excerpt=text))
    entity = row["entities"][0] if len(row["entities"]) == 1 else None
    requirements = [ReviewRequirement(
        requirement_id="measure_value", definition=row["definition"], entity=entity,
        required_fields=("entity", "unit", "scope"), scientific_fields=("entity", "unit"),
        minimum_observations=row["n"], unit_equivalences=tuple(map(tuple, row["equivalences"])),
    )]
    if row.get("withholding"):
        requirements.append(ReviewRequirement(
            requirement_id="patient_presence", definition=row["withholding"], entity=entity,
            required_fields=("entity", "unit"),
        ))
    review = ReviewCase(
        case_id=row["id"], task_objective=row["objective"], evidence=tuple(evidence), requirements=tuple(requirements),
        authority_documents=(ReviewAuthority(
            authority_id=authority["authority_id"], provenance="experiment_specific",
            content=json.dumps(authority, ensure_ascii=False, sort_keys=True),
        ),),
    )
    corpus = StudyCorpus(
        corpus_id=f'case-005-{row["id"]}', sources=tuple(sources), preparer="Experiment 005",
        scope=row["objective"], declaration="Frozen authored fixture. No live discovery or measured real facility data.",
    )
    return corpus, review


def observations(path, corpus, case, submission_id, completed):
    roots = {fragment["fragment_id"]: (evidence, fragment["content"])
             for source, evidence in zip(corpus.sources, case.evidence, strict=True) for fragment in source.fragments()}
    entities, superseded = {}, set()
    database = path / "workspace/hikari.sqlite3"
    if database.is_file():
        with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as db:
            entities = {key: json.loads(value) for key, value in db.execute("SELECT entity_id, content_json FROM entities")}
            superseded = {item[0] for item in db.execute(
                "SELECT i.input_observation_id FROM derivation_inputs i JOIN derivations d USING(derivation_id) "
                "WHERE d.rule_id LIKE 'resolution-entity-%'")}
    trace = path / "draft-observations.json"
    rows = read(trace)["observations"] if trace.exists() else ()
    analysis_fields = {requirement.requirement_id for requirement in case.requirements}
    claims, abstentions = [], []
    for index, item in enumerate(rows, 1):
        observation = item["observation"]
        if observation["observation_id"] in superseded:
            continue
        field = observation["attribute_id"]
        # A produced but unsolicited measurement remains assessable for relevance.
        identifier = f"claim-{index:03}"
        if observation["value"] is None:
            if field in analysis_fields and (reason := observation.get("missing_reason")):
                abstentions.append(ReviewAbstention(abstention_id=identifier, requirement_id=field, reason=reason))
            continue
        quote = observation.get("extensions", {}).get("supporting_quote")
        citations = {}
        for fragment in observation.get("evidence_fragment_ids", []):
            if fragment not in roots:
                continue
            source, content = roots[fragment]
            if isinstance(quote, str) and quote in content and quote in source.excerpt:
                citations[source.evidence_id, quote] = ReviewCitation(evidence_id=source.evidence_id, quote=quote)
            # Fallback preserves the full exact claimed fragment, not a fabricated quote.
            elif content in source.excerpt:
                citations[source.evidence_id, content] = ReviewCitation(evidence_id=source.evidence_id, quote=content)
        context = observation.get("scientific_context") or {}
        temporal = observation.get("temporal_context") or {}
        geography = observation.get("geographic_context") or {}
        names = entities.get(observation["entity_id"], {}).get("labels", [])

        def facts(values):
            return tuple(ContextFact(key=k, value=v) for k, v in sorted(values.items())
                         if isinstance(v, (str, int, float, bool)))

        claims.append(ReviewClaim(
            claim_id=identifier, requirement_id=field if field in analysis_fields else "measure_value",
            value=observation["value"], unit=observation.get("unit"), entity=next(iter(names), None),
            scope=scopes(context), qualifier=context.get("qualifier") or (observation.get("uncertainty") or {}).get("qualifier"),
            time=time_role(temporal), geography=geography.get("municipality") or geography.get("locality"),
            evidence=tuple(citations.values()), temporal_context=facts(temporal),
            scientific_context=facts({**context, "submitted_attribute_id": field}),
        ))
    return ScientificSubmission(submission_id=submission_id, claims=tuple(claims), abstentions=tuple(abstentions),
                                operational_completion="completed" if completed else "failed")


def training(prepared):
    manifest_path = prepared / "training-episodes.json"
    episodes = read(manifest_path)["episodes"]
    declared = {(e["task"]["sha256"], e["product"]["sha256"]): e for e in episodes}
    material, inventory = [], []
    for folder in sorted(BUNDLE.glob("demo_*")):
        task, product = folder / "input.json", folder / "output.csv"
        hashes = digest(task), digest(product)
        episode = declared[hashes]
        if episode["origin"] != "synthetic" or episode["supervision"] != {
            "products": True, "grounded": False, "procedure": False, "corrective": False,
            "contrastive": False, "constraints": False, "behavioral": False,
        }:
            raise ValueError("Unexpected supervision in the authorized public episode manifest")
        with product.open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        if len(rows) != episode["record_count"]:
            raise ValueError("Example rows changed after preparation")
        material.append({"origin": "synthetic paired task and draft product, not independently validated",
                         "episode_id": episode["episode_id"], "historical_task_example": read(task),
                         "illustrative_output_rows": rows})
        inventory.append({"episode": episode["episode_id"], "rows": len(rows),
                          "task": task.relative_to(REPO).as_posix(), "task_sha256": hashes[0],
                          "product": product.relative_to(REPO).as_posix(), "product_sha256": hashes[1]})
    if len(inventory) != 6 or sum(item["rows"] for item in inventory) != 50:
        raise ValueError("The public treatment must contain the six prepared episodes and 50 illustrative rows")
    return material, inventory


def reference(authority):
    capabilities = ("evidence_extraction", "scientific_validation")
    design = OutputDesign.model_validate(authority["output_design"])
    agent = AgentDefinition(
        agent_id="scoped-evidence-executor", purpose="Execute the scoped scientific evidence reference.",
        instructions="Use the named targets and supplied source passages. Return one observation per distinct supported target. "
                     "Place units, population or inventory scope, consequential qualifiers, and available supported time on "
                     "each observation. Preserve exact supporting quotations and fragment citations. Skip unsupported numbers.",
        completion_criteria=("Preserve supported observations and exact source anchors.",), capabilities=capabilities,
    )
    return ProjectPackage(
        project_id="oasis-equivalent-evidence-005", package_version="0.1.0", name="Scoped facility evidence reference",
        objective=authority["objective"], required_capabilities=capabilities, agents=(agent,),
        workflow={"steps": [*capabilities, "human_review"], "output_state": "requires_review"},
        ontology={"entity_types": [{"entity_type": "facility", "description": "Named facility in the scientific task"}],
                  "attributes": design.attributes()},
        output_schema=design.measurement_schema(),
        validation_policy=ScientificValidationPolicy(
            policy_id="scoped-evidence-validation", version="0.1.0", semantic_validation_required=True,
        ),
    )


def compile_preflight(package, authority):
    return ProjectExecutionCompiler(default_capability_registry()).compile(
        package, ScientificTask(task_id="common-task-interface", objective=authority["objective"], parameters={}),
        approval=ExecutionApproval.EXPERIMENTAL,
        externally_satisfied_capabilities=("information_discovery", "information_acquisition", "document_parsing"),
    )


def semantic_summary(package, compilation):
    extension = package.extensions.get("initialization", {})
    operations = [] if compilation.workflow is None else [
        {"capability": item.capability_id, "kind": item.kind.value, "dependencies": list(item.dependencies)}
        for item in compilation.workflow.operations]
    structural = {
        "compiled_operations": operations, "capabilities": list(package.required_capabilities),
        "required_inputs": [item.input_path for item in package.task_variables if item.required],
        "active_rules": [item.model_dump(mode="json") for item in package.declarative_rules],
        "validation": package.validation_policy.model_dump(mode="json", exclude={"policy_id", "version"})
        if package.validation_policy else None,
        "coverage": package.coverage_objective.model_dump(mode="json") if package.coverage_objective else None,
        "enforced_collection_policy": package.collection_policy.model_dump(mode="json") if package.collection_policy else None,
    }
    return {
        **structural, "operational_structure_digest": canonical_digest(structural), "package_digest": package_digest(package),
        "optional_inputs": [item.input_path for item in package.task_variables if not item.required],
        "evidence_guidance": extension.get("evidence_requirements", []),
        "validation_guidance": extension.get("validation_requirements", []),
        "planned_search_terms": extension.get("search_terminology", []),
        "source_categories": extension.get("source_categories", []),
        "candidate_methods": extension.get("methodology_alternatives", []),
        "knowledge_rule_count": len(package.knowledge_rules),
        "knowledge": [{"category": item.category, "status": item.status.value, "proposal": item.statement}
                      for item in package.knowledge_rules],
        "unresolved_count": len(package.unresolved),
        "formula_count": len(package.formula_bindings),
    }


class Meter:
    def __init__(self, archive):
        self.lock = Lock()
        self.path = archive / "dispatch.json"
        self.events = read(self.path) if self.path.is_file() else []
        self.freeze_start = archive / "start.json"
        if not self.freeze_start.is_file():
            put(self.freeze_start, {"epoch": time.time()})
        self.start = read(self.freeze_start)["epoch"]

    def reserve(self, stage, label):
        with self.lock:
            attempted = sum(event["stage"] == stage for event in self.events)
            caps = {"initialization": PREPARE_CALLS, "production": 168, "review": 40}
            total = sum((event.get("input_tokens") or 0) + (event.get("output_tokens") or 0) for event in self.events)
            pending = sum(event["status"] == "dispatched" for event in self.events)
            if (attempted >= caps[stage] or total + (pending + 1) * TOKEN_BUFFER >= TOKEN_CEILING
                    or time.time() - self.start >= SECONDS):
                raise RuntimeError("Frozen experimental resource ceiling reached")
            event = {"stage": stage, "slot": label, "status": "dispatched"}
            self.events.append(event)
            put(self.path, self.events)
            return len(self.events) - 1

    def finish(self, index, *, result=None, wall_seconds, error=None):
        with self.lock:
            usage = result.usage.model_dump(mode="json") if result is not None and result.usage else {}
            self.events[index].update(status=result.status.value if result is not None else "exception",
                                      wall_seconds=round(wall_seconds, 3), backend_error=error, **usage)
            put(self.path, self.events)


class TracedBackend(ReasoningBackend):
    def __init__(self, root, meter, stage, label, cli_version, *, repair=None):
        self.root, self.meter, self.stage, self.label = root, meter, stage, label
        self.cli_version, self.repair = cli_version, repair
        self.backend = codex_backend(root, authorized=True, model=MODEL, timeout_seconds=100)

    def reason(self, request):
        if request.available_tools:
            raise ValueError("Tools are outside the frozen fixed-evidence study")
        if self.repair:
            request = request.model_copy(update={
                "context": {**request.context, "prior_technical_failure": self.repair},
                "constraints": (*request.constraints, "Correct only this schema or compiler/binding failure. Preserve the objective and authorized scope."),
            })
        ticket = self.meter.reserve(self.stage, self.label)
        request_path = self.root / f"{ticket:04d}.request.json"
        put(request_path, request.model_dump(mode="json"))
        start = time.monotonic()
        try:
            result = self.backend.reason(request)
        except Exception as exc:
            self.meter.finish(ticket, wall_seconds=time.monotonic() - start, error=type(exc).__name__)
            raise
        self.meter.finish(ticket, result=result, wall_seconds=time.monotonic() - start, error="; ".join(result.errors) or None)
        put(request_path.with_suffix(".result.json"), result.model_dump(mode="json", exclude={"trace"}))
        if result.backend_version != self.cli_version or result.backend_configuration.get("model") != MODEL:
            raise ValueError("Actual reasoning backend configuration differs from the frozen protocol")
        return result


class Study:
    def __init__(self, archive, prepared):
        self.archive = archive
        self.prepared = prepared
        self.authority = read(HERE / "scientific-authority.json")
        self.reviewer = ScientificReviewContext.model_validate_json(REVIEWER.read_bytes())
        self.reviewer = self.reviewer.model_copy(update={"judgment_profile": "orthogonal"})
        self.material, self.inventory = training(prepared)
        self.roster = read(archive / "roster.json")
        self.freeze_path = archive / "freeze.json"
        self.configurations = archive / "configurations"
        self.cli_version = command("codex", "--version")
        self.backend = None

    def frozen_inputs(self):
        return {
            "framework_commit": START,
            "runtime_source_git_tree": command("git", "rev-parse", f"{START}:src/hikari"),
            "instance_checkout_commit": command("git", "rev-parse", "HEAD"),
            "pinned_files": {name: digest(HERE / name) for name in LOCKED},
            "roster_sha256": digest(self.archive / "roster.json"),
            "reference_digest": package_digest(reference(self.authority)),
            "supervision": self.inventory,
            "reviewer_context": {"path": REVIEWER.relative_to(REPO).as_posix(), "digest": self.reviewer.digest,
                                 "judgment_profile": "orthogonal", "independent_human": "pending"},
            "model": MODEL, "codex_cli": self.cli_version, "python": platform.python_version(),
            "javascript": command("node", "--version"), "host": platform.system(),
            "partitions": [{"cluster": r["id"], "partition": r["partition"], "positive_targets": r["n"],
                            "negative_targets": int(bool(r.get("withholding"))),
                            "task_sha256": canonical_digest(r["objective"]),
                            "matched_corpus_sha256": sources_and_case(r, self.authority)[0].digest,
                            "review_case_sha256": canonical_digest(sources_and_case(r, self.authority)[1].model_dump(mode="json"))}
                           for r in self.roster],
            "planned_slots": [{"arm": arm, "cluster": r["id"], "partition": r["partition"]}
                              for r in self.roster for arm in ARMS],
            "unavailable_t3": {"initializations": 3, "cells": 15, "reason": "No authorized distinct methodological supervision"},
            "limits": {"ordinary_calls": 4, "repeated_calls": 6, "production_calls": 168, "review_calls": 40,
                       "initialization_calls": 12, "concurrency": 2, "tokens": TOKEN_CEILING, "seconds": SECONDS,
                       "acquisition_requests": 0, "mutations": 0},
            "withheld_answer_custody": "No investigator key available. Prospective proof is study-level scheduling, sealed source-first review, and no reference requests at induction or production. No independently custodied holdout is claimed.",
        }

    def freeze(self):
        if self.freeze_path.exists():
            raise FileExistsError("The experimental inputs were already frozen")
        if command("git", "rev-parse", "HEAD:src/hikari") != command("git", "rev-parse", f"{START}:src/hikari"):
            raise ValueError("Generalized HIKARI source differs from the consolidated baseline")
        if len(self.roster) != 5 or Counter(row["partition"] for row in self.roster) != {"development": 2, "prospective": 3}:
            raise ValueError("The frozen core requires two development and three prospective case clusters")
        put(self.freeze_path, self.frozen_inputs())

    def validate(self):
        frozen = read(self.freeze_path)
        current = self.frozen_inputs()
        # A subsequent publication-only commit does not change the frozen runtime source or study driver.
        current["instance_checkout_commit"] = frozen["instance_checkout_commit"]
        if current != frozen or command("git", "rev-parse", "HEAD:src/hikari") != frozen["runtime_source_git_tree"]:
            raise ValueError("Frozen inputs, backend or framework changed")
        if command("git", "diff", "HEAD", "--name-only", "--", "src/hikari"):
            raise ValueError("Working framework source differs from the frozen Git tree")

    def initialise(self, arm):
        folder = self.configurations / arm
        report = folder / "decision.json"
        if report.exists():
            return
        try:
            self._initialise(arm, folder, report)
        except Exception as exc:
            put(report, {"status": "harness_error", "error": f"{type(exc).__name__}: {exc}"})
            print(arm, "harness_error", type(exc).__name__, flush=True)

    def _initialise(self, arm, folder, report):
        attempts = []
        if arm.startswith("t0"):
            package = reference(self.authority)
            compilation = compile_preflight(package, self.authority)
        else:
            request = ProjectInitializationRequest(
                project_id="oasis-equivalent-evidence-005", project_name="Facility evidence study",
                mode=OnboardingMode.OBJECTIVE_DRIVEN, objective=self.authority["objective"],
                intended_downstream_use="Review source-backed observations and useful scientific components for PDT.",
            )
            brief = {"intent": {"output_design": self.authority["output_design"]},
                     "scientific_requirements": self.authority,
                     "feasibility": {"proposal": {"evidence_mode": "local"}}}
            material = tuple(self.material) if arm.startswith("t2") else ()
            repair = None
            for number in (1, 2):
                raw = folder / f"attempt-{number}"
                if raw.exists():
                    put(report, {"status": "interrupted_initialization_preserved", "attempts": attempts})
                    return
                adapter = ProjectFormulationService(
                    TracedBackend(raw, self.backend, "initialization", arm, self.cli_version, repair=repair),
                    default_capability_registry(),
                )
                try:
                    outcome = adapter.formulate(request, supporting_materials=material, scientific_task_brief=brief)
                    package = outcome.package
                    compilation = compile_preflight(package, self.authority)
                    put(raw / "candidate-package.json", package.model_dump(mode="json"))
                    put(raw / "ledger.json", outcome.ledger.model_dump(mode="json"))
                    put(raw / "formulation.json", outcome.report.model_dump(mode="json"))
                    put(raw / "compilation.json", compilation.report.model_dump(mode="json"))
                    if compilation.workflow is None:
                        raise FormulationError("Compiler refused the common task interface: " +
                                               "; ".join((*compilation.report.errors,
                                                         *(gap.capability_id for gap in compilation.report.capability_gaps))))
                    attempts.append({"attempt": number, "status": "compiled", "package_digest": package_digest(package)})
                    break
                except FormulationError as exc:
                    results = sorted(raw.glob("*.result.json"))
                    prior = read(results[-1]) if results else {}
                    technical = prior.get("status") == "succeeded" or bool(prior.get("structured_output")) or any(
                        marker in str(exc).lower() for marker in (
                            "structured output", "structured-output", "json schema", "output schema", "invalid json",
                        )
                    )
                    attempts.append({"attempt": number, "status": "technical_failure" if technical else "backend_failure",
                                     "error": str(exc)})
                    if not technical or number == 2:
                        put(report, {"status": "failed", "attempts": attempts})
                        print(arm, "initialization_failed", flush=True)
                        return
                    repair = {"diagnostic": str(exc), "prior_proposal": prior.get("structured_output")}
        if compilation.workflow is None:
            put(report, {"status": "failed", "error": compilation.report.errors, "attempts": attempts})
            return
        put(folder / "package.json", package.model_dump(mode="json"))
        put(report, {"status": "compiled", "attempts": attempts,
                     "configuration": semantic_summary(package, compilation)})
        print(arm, "compiled", flush=True)

    def candidate_lock(self):
        choices = {}
        for arm in ARMS:
            folder = self.configurations / arm
            if not (folder / "decision.json").is_file():
                raise ValueError("Initialization stage is incomplete")
            decision = read(folder / "decision.json")
            choices[arm] = {"status": decision["status"]}
            if decision["status"] == "compiled":
                choices[arm]["file_sha256"] = digest(folder / "package.json")
                choices[arm]["package_digest"] = decision["configuration"]["package_digest"]
        return choices

    def cell(self, row, arm, config):
        folder = self.archive / "production" / row["id"] / arm
        endpoint = folder / "status.json"
        if endpoint.exists():
            return
        if folder.exists():
            put(endpoint, {"status": "interrupted_production_preserved"})
            return
        if config["status"] != "compiled":
            put(endpoint, {"status": "unavailable_initialization"})
            return
        path = self.configurations / arm / "package.json"
        if digest(path) != config["file_sha256"]:
            raise ValueError("A selected configuration changed after freeze")
        try:
            package = ProjectPackage.model_validate_json(path.read_bytes())
            task = ScientificTask(
                task_id=row["id"], parameters={},
                objective=row["objective"] + "\n\nCommon scientific authority\n" +
                json.dumps(self.authority, ensure_ascii=False, sort_keys=True),
            )
            corpus, _ = sources_and_case(row, self.authority)
            spec = StudyRunSpec(
                arm_id=arm, experiment_id="oasis-experiment-005", comparison="practical",
                treatment="t5_explicit_rule_reference" if arm.startswith("t0") else "t3_learned_package",
                # The generic lifecycle disallows pilot packages in its formal holdout mode.
                # The outer study separately freezes and schedules the fresh prospective partition.
                partition="development", route="compiled", replicate=int(arm[-2:]),
                framework_version=START[:12], framework_digest=canonical_digest(read(self.freeze_path)["runtime_source_git_tree"]),
                task=task, corpus=corpus, output_schema=OutputDesign.model_validate(self.authority["output_design"]).measurement_schema(),
                package=package, approval={"actor": "experiment-005-operator", "pilot_only": True,
                                          "rationale": "Bounded fictional fixed-evidence scientific research comparison."},
                model_configuration={"backend": "codex-cli", "version": self.cli_version, "model": MODEL},
                budget=ExecutionBudget(max_reasoning_calls=6 if row["n"] == 2 else 4, max_tool_calls=0,
                                       max_retries=0, timeout_seconds=320),
            )
            path = capture_study_run(spec, folder, backend=TracedBackend(
                folder / "backend", self.backend, "production", f'{row["id"]}/{arm}', self.cli_version))
            capture = read(path)
            failures = capture["failures"]
            put(endpoint, {"status": "technical_failure" if failures else "execution_completed",
                           "receipt_dir": path.parent.name, "capture_sha256": digest(path),
                           "runtime_state": capture["state"], "reasons": failures,
                           "reasoning_calls": capture["reasoning_calls"], "wall_seconds": capture["runtime_seconds"]})
        except Exception as exc:
            put(endpoint, {"status": "technical_failure", "reasons": [f"{type(exc).__name__}: {exc}"]})
        print(row["id"], arm, read(endpoint)["status"], flush=True)

    def evaluate(self, row, configs):
        base = self.archive / "evaluator" / row["id"]
        corpus, case = sources_and_case(row, self.authority)
        seal = base / "reconstruction.json"
        if not seal.exists():
            evaluator = IndependentScientificEvaluator(
                TracedBackend(base / "source-first", self.backend, "review", f'{row["id"]}/source-first', self.cli_version),
                self.reviewer, expected_context_digest=self.reviewer.digest, timeout_seconds=100,
            )
            evaluator.reconstruct(case, base)
        reconstruction = SealedReconstruction.model_validate_json(seal.read_bytes())
        ordered_arms = sorted(configs, key=lambda arm: canonical_digest([digest(self.freeze_path), row["id"], arm]))
        for index, arm in enumerate(ordered_arms, 1):
            production = self.archive / "production" / row["id"] / arm
            status = read(production / "status.json")
            if not status.get("receipt_dir"):
                continue
            opaque = f"submission-{index:02}"
            folder = base / opaque
            endpoint = folder / "judgment.json"
            if endpoint.exists():
                continue
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "reconstruction.json").write_bytes(seal.read_bytes())
            submission = observations(production / status["receipt_dir"], corpus, case, opaque,
                                      status["status"] == "execution_completed")
            put(folder / "submission.json", submission.model_dump(mode="json"))
            evaluator = IndependentScientificEvaluator(
                TracedBackend(folder / "backend", self.backend, "review", opaque, self.cli_version),
                self.reviewer, expected_context_digest=self.reviewer.digest, timeout_seconds=100,
            )
            result = evaluator.judge(case, submission, folder)
            print(row["id"], opaque, reconstruction.state, result.state, result.task_attainment, flush=True)

    def run(self):
        self.validate()
        self.backend = Meter(self.archive)
        lock_path = self.archive / "configurations-frozen.json"
        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(self.initialise, ARMS))
            configs = self.candidate_lock()
            if lock_path.exists() and read(lock_path) != configs:
                raise ValueError("Initial configurations changed after the prospective lock")
            put(lock_path, configs)
            for partition in ("development", "prospective"):
                rows = [row for row in self.roster if row["partition"] == partition]
                jobs = [(row, arm, configs[arm]) for row in rows for arm in ARMS]
                futures = [executor.submit(self.cell, *job) for job in jobs]
                for job in futures:
                    job.result()
                futures = [executor.submit(self.evaluate, row, configs) for row in rows]
                for row, job in zip(rows, futures, strict=True):
                    try:
                        job.result()
                    except Exception as exc:
                        put(self.archive / "evaluator" / row["id"] / "stage-error.json",
                            {"error": f"{type(exc).__name__}: {exc}"})
                        print(row["id"], "review_stage_error", type(exc).__name__, flush=True)


def summarize(study):
    frozen = read(study.freeze_path)
    configs = {arm: read(study.configurations / arm / "decision.json") for arm in ARMS}
    rows = []
    for case in study.roster:
        base = study.archive / "evaluator" / case["id"]
        arms = sorted(ARMS, key=lambda arm: canonical_digest([digest(study.freeze_path), case["id"], arm]))
        for index, arm in enumerate(arms, 1):
            state = read(study.archive / "production" / case["id"] / arm / "status.json")
            row = {"cluster": case["id"], "partition": case["partition"], "arm": arm, "production": state}
            endpoint = base / f"submission-{index:02}" / "judgment.json"
            if endpoint.is_file():
                judgment = SealedJudgment.model_validate_json(endpoint.read_bytes())
                row.update(review_status=judgment.state, scientific_attainment=judgment.task_attainment,
                           judgment_digest=judgment.digest, review_errors=list(judgment.errors))
                if judgment.state == "completed":
                    reviewed = [item for item in judgment.claims if item.scientific_relevance == "relevant"]
                    supported = [item for item in reviewed if item.evidence_support in {"supported", "supports_partial"}
                                 and item.measurement_correctness == "correct"
                                 and item.entity_attribution == "match"]
                    row.update(
                        distinct_supported_targets=len({item.finding_id for item in supported if item.finding_id}),
                        scoped_complete_records=sum(item.complete_observations for item in judgment.requirements),
                        useful_partial_targets=sum(item.useful_partial_observations or 0 for item in judgment.requirements),
                        claims=len(judgment.claims),
                        unsupported_claims=sum(item.evidence_support == "unsupported" for item in judgment.claims),
                        incorrect_measurements=sum(item.measurement_correctness == "incorrect" for item in judgment.claims),
                        claim_dispositions=dict(Counter(item.record_disposition for item in judgment.claims)),
                        claim_axes=[{"disposition": item.record_disposition, "evidence_support": item.evidence_support,
                                     "measurement_correctness": item.measurement_correctness,
                                     "relevance": item.scientific_relevance, "entity": item.entity_attribution,
                                     "scope": item.alignments.scope, "qualifier": item.alignments.qualifier,
                                     "scientific_completeness": item.scientific_completeness,
                                     "product_completeness": item.product_completeness,
                                     "method_applicability": item.method_applicability,
                                     "status": item.adjudication_required,
                                     "finding_id": item.finding_id, "rationale": item.rationale}
                                    for item in judgment.claims],
                        abstentions=dict(Counter(item.disposition for item in judgment.abstentions)),
                        requirements=[item.model_dump(mode="json") for item in judgment.requirements],
                    )
            error_path = base / "stage-error.json"
            if error_path.is_file() and "review_status" not in row:
                row["review_error"] = read(error_path)["error"]
            rows.append(row)
    groups = {}
    for partition in ("development", "prospective", "overall"):
        for arm in ("t0", "t1", "t2"):
            relevant = [row for row in rows if row["arm"].startswith(arm)
                        and (partition == "overall" or row["partition"] == partition)]
            complete = [row for row in relevant if row["production"]["status"] == "execution_completed"]
            covered = [row for row in complete if row.get("review_status") == "completed"]
            targets = sum(row["distinct_supported_targets"] for row in covered)
            attained = sum(row["scientific_attainment"] == "attained" for row in covered)
            metrics = {"scheduled": len(relevant), "completed": len(complete), "completed_and_reviewed": len(covered),
                       "supported_distinct_targets": targets, "scientifically_attained": attained,
                       "supported_targets_per_scheduled_cell": round(targets / len(relevant), 3),
                       "supported_targets_per_completed_and_reviewed_cell": round(targets / len(covered), 3) if covered else None,
                       "attainment_per_scheduled_cell": round(attained / len(relevant), 3),
                       "attainment_per_completed_and_reviewed_cell": round(attained / len(covered), 3) if covered else None,
                       "production_states": dict(Counter(row["production"]["status"] for row in relevant)),
                       "independent_human_decisions": 0}
            for key in ("scoped_complete_records", "useful_partial_targets", "unsupported_claims", "incorrect_measurements", "claims"):
                metrics[key] = sum(row[key] for row in covered)
            abstentions = Counter()
            for row in covered:
                abstentions.update(row["abstentions"])
            metrics["explicit_abstention_dispositions"] = dict(abstentions)
            groups[f"{partition}/{arm}"] = metrics
    meter = read(study.archive / "dispatch.json")
    stages = {}
    for name in ("initialization", "production", "review"):
        subset = [event for event in meter if event["stage"] == name]
        stages[name] = {"dispatched": len(subset), "with_reported_usage": sum("input_tokens" in event for event in subset),
                        "statuses": dict(Counter(event["status"] for event in subset))}
        for key in ("input_tokens", "cached_input_tokens", "output_tokens", "wall_seconds"):
            stages[name][key] = round(sum(event.get(key) or 0 for event in subset), 3)
    for arm in ("t0", "t1", "t2"):
        selected = [event for event in meter if event["stage"] == "production"
                    and event["slot"].split("/")[-1].startswith(arm)]
        group = groups[f"overall/{arm}"]
        tokens = sum((event.get("input_tokens") or 0) + (event.get("output_tokens") or 0) for event in selected)
        group["production_calls"] = len(selected)
        group["reported_production_tokens"] = tokens
        group["observed_supported_targets_per_million_reported_production_tokens"] = (
            round(1_000_000 * group["supported_distinct_targets"] / tokens, 3) if tokens else None)
    put(HERE / "frozen-manifest.json", {**frozen, "freeze_sha256": digest(study.freeze_path),
                                      "configuration_lock": read(study.archive / "configurations-frozen.json")})
    put(HERE / "supervision-inventory.json", {"T0": [], "T1": [], "T2": study.inventory,
                                             "T3": "Unavailable", "methodological_exposure": []})
    put(HERE / "configuration-summaries.json", configs)
    put(HERE / "fixed-evidence-results.json", rows)
    put(HERE / "treatment-metrics.json", groups)
    put(HERE / "resource-accounting.json", {"stages": stages, "acquisition_requests": 0,
                                          "model": MODEL, "human_effort_unmeasured": True,
                                          "scientific_mutations": 0, "discovery_cells": 0,
                                          "elapsed_comparative_seconds": round(time.time() - read(study.archive / "start.json")["epoch"], 3)})
    print("Publication summaries written. Review the excerpts and diagnostics before committing.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "run", "report"))
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--prepared", type=Path, required=True)
    args = parser.parse_args()
    study = Study(args.archive.resolve(), args.prepared.resolve())
    if args.action == "freeze":
        study.freeze()
    elif args.action == "run":
        study.run()
    else:
        study.validate()
        summarize(study)


if __name__ == "__main__":
    main()

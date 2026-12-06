"""Run the bounded fixed-evidence scientific mutation pilot."""

from __future__ import annotations

import argparse
import fcntl
import os
import shutil
import subprocess
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import mkdtemp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiment_003"))

from fixed_science import bind_fixed_task, read, requirement_case, scoped_identity_package, write
from run_study import MODEL, REPO, TERMINAL, Experiment, RecordedReviewBackend, atomic, digest, utc

from hikari.adaptation.iterative import (
    DevelopmentEvaluation,
    IterativeAdaptationLimits,
    IterativeAdaptationResult,
    IterativePackageAdapter,
    ObjectiveRepairRequirements,
    SelectionCriteria,
)
from hikari.adaptation.scientific_refinement import (
    ScientificDevelopmentReceipt,
    ScientificOutcomeVector,
    ScientificRefinementContract,
    development_feedback_from_review,
)
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval
from hikari.core.capability_registry import CapabilityStatus, default_capability_registry
from hikari.demonstrations.models import DatasetPartition
from hikari.evaluation.metrics import EvaluationMetrics
from hikari.evaluation.scientific_review import SealedDiagnosis, SealedJudgment
from hikari.evaluation.study import canonical_digest
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import load_project_package, package_digest

ARMS = {"objective-01": "t1", "demonstration-02": "t2"}
STAGES = ("dev-baseline", "mutation-01", "mutation-02", "mutation-03", "confirm-parent", "confirm-selected")
RESOURCES = {
    "parallel_cells_max": 2,
    "runtime_calls_repeated": 32,
    "runtime_wall_seconds_repeated": 540,
    "runtime_calls_direct_or_formula": 12,
    "runtime_wall_seconds_single": 360,
    "pause_at_reported_tokens": 11_000_000,
    "maximum_baseline_and_mutation_cells": 32,
    "maximum_confirmation_cells": 16,
    "maximum_total_scientific_dispatches": 48,
    "maximum_total_reasoning_dispatches": 912,
    "maximum_mutation_rounds_per_arm": 3,
    "maximum_technical_repairs_per_proposal": 1,
    "review_or_learner_call_wall_seconds": 135,
    "maximum_learned_search_wall_seconds_per_arm": 12_600,
    "runtime_external_tools": 0,
}


def freeze(archive: Path, original: Path, *, admission_recovery=False) -> None:
    protocol = archive / "protocol"
    private = archive / "restricted"
    commit = subprocess.check_output(("git", "-C", str(REPO), "rev-parse", "HEAD"), text=True).strip()
    if subprocess.check_output(("git", "-C", str(REPO), "status", "--porcelain"), text=True):
        raise ValueError("Freeze the reviewed pilot from a clean checkout.")
    if (protocol / "frozen-manifest.json").exists():
        raise ValueError("The pilot input bundle is already frozen.")
    original_manifest = read(original / "protocol/frozen-manifest.json")
    prior = read(original / "experiment-completion-ledger.json")
    if prior["state"] != "execution_finished" or prior["freeze_sha256"] != digest(
        original / "protocol/frozen-manifest.json"
    ):
        raise ValueError("Experiment 003 ledger does not match its terminal freeze.")
    required = [
        "protocol/common-authority.json", "protocol/formula-authority.json",
        "protocol/reviewer-context.json", "restricted/development-cases.json",
    ]
    for relative in required:
        source = original / relative
        if digest(source) != original_manifest["file_digests"][relative]:
            raise ValueError(f"The original pinned scientific input changed at {relative}.")
        target = archive / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    rows = read(private / "development-cases.json")
    ids = [item["task"]["task_id"] for item in rows]
    if len(set(ids)) != 4 or {row["measurement_kind"] for row in rows} != {"direct", "complete", "withheld", "repeat"}:
        raise ValueError("The frozen pilot requires four distinct development task types.")
    if any(row["partition"] != "development" or "potsdam" in row["task"]["objective"].lower() for row in rows):
        raise ValueError("Only the authorized development cases may enter the pilot.")
    parents = {}
    for arm, prefix in ARMS.items():
        eligible = [
            (key, selected) for key, selected in sorted(prior["initializations"].items())
            if key.startswith(prefix + "-") and selected["state"] == "completed"
            and all((cell := prior["cells"][f"dev-baseline/{key}/{task_id}"])["state"] == "completed"
                    and cell["review_state"] == "completed" for task_id in ids)
        ]
        if not eligible:
            raise ValueError("The original study has no eligible archived parent for a supervision condition.")
        key, selection = eligible[0]
        source = original / selection["candidate"]
        if digest(source) != selection["sha256"]:
            raise ValueError("The eligible parent is different from its archived initialization.")
        package = load_project_package(source)
        fingerprint = package_digest(package)
        if len(package.formula_bindings) != 1:
            raise ValueError("The archived parent does not support the common scoped formula.")
        if any(prior["cells"][f"dev-baseline/{key}/{case}"]["package_digest"] != fingerprint for case in ids):
            raise ValueError("Parent configuration does not match the development receipts.")
        relative = f"restricted/parents/{arm}.json"
        target = archive / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        required.append(relative)
        parents[arm] = {"source_replicate": key, "path": relative, "package_digest": fingerprint}
    if admission_recovery:
        required.append("protocol/admission-recovery.json")
    required.append("restricted/evaluator-only/os-isolation-canary")
    canary = archive / required[-1]
    canary.parent.mkdir(parents=True, exist_ok=True)
    canary.write_bytes(os.urandom(32))
    cells = {
        f"{stage}/{arm}/{task_id}": {"phase": stage, "arm": arm, "task_id": task_id, "state": "scheduled"}
        for arm in ARMS for stage in STAGES for task_id in ids
    }
    software = sha256(subprocess.check_output(
        ("git", "-C", str(REPO), "archive", commit, "src/hikari"),
    )).hexdigest()
    target = protocol / "frozen-manifest.json"
    write(target, {
        "experiment": "experiment-004", "freeze_date_utc": utc(), "hikari_commit": commit,
        "software_content_sha256": software, "model": MODEL, "original_archive": str(original),
        "codex_version": subprocess.check_output(("codex", "--version"), text=True).strip(),
        "review_context_digest": original_manifest["review_context_digest"],
        "original_experiment_freeze": prior["freeze_sha256"], "parents": parents, "cells": cells, "resources": RESOURCES,
        "file_digests": {name: digest(archive / name) for name in required},
        "selection": {
            "parents": "Earliest archived executable replicate per supervision condition with all four baseline cells and judgments complete. Held-out measures and development scores are unused.",
            "candidates": "Frozen scientific admissibility and Pareto dominance; outcome vectors deduplicate target-backed claims and abstentions.",
            "confirmation": "For the final retained revision of each origin, run its immediate parent and the selected revision on all four development cases under the original budgets.",
        },
    })
    for relative in required:
        (archive / relative).chmod(0o400)
    target.chmod(0o400)


class Pilot(Experiment):
    experiment_id = "oasis-experiment-004"
    preserve_scientific_fields = True

    def extra_hidden_paths(self, *, learner):
        original = Path(self.frozen["original_archive"])
        return (original, self.paths.private / "cells") if learner else (original,)

    def evaluate_cases(self, arm, stage, package, *, diagnose=True):
        work = self.paths.private / "search" / arm / stage
        package_path = work / "package.json"
        package_fingerprint = package_digest(package)
        if not package_path.exists():
            write(package_path, package.model_dump(mode="json"))
        elif package_digest(load_project_package(package_path)) != package_fingerprint:
            raise ValueError("A resume would overwrite a different candidate at this slot.")
        for row in self.dev:
            if self.stopped.is_set():
                raise RuntimeError("The resource ceiling deferred additional scientific execution.")
            self.production(f"{stage}/{arm}/{row['task']['task_id']}", row, package_path, diagnose=diagnose)
        feedback, seals = [], {}
        counts = Counter()
        for row in self.dev:
            task = row["task"]["task_id"]
            cell = self.ledger["cells"][f"{stage}/{arm}/{task}"]
            counts["slots"] += len(row["entities"]) + int(row["measurement_kind"] == "complete")
            counts["technical"] += cell["state"] != "completed"
            counts["calls"] += cell.get("runtime_reasoning_calls") or 0
            decision = cell.get("judgment")
            if decision is None or cell.get("review_state") != "completed":
                # An incomplete review cannot silently become a successful scientific task
                # or a production failure. The frozen contract rejects incomplete coverage.
                continue
            judgment_file = self.paths.archive / decision
            judgment = SealedJudgment.model_validate_json(judgment_file.read_bytes())
            seals[task] = judgment.digest
            counts["attained"] += judgment.task_attainment == "attained"
            counts["accepted"] += sum(min(r.complete_observations, r.required_observations)
                                      for r in judgment.requirements if not (
                                          row["measurement_kind"] == "withheld"
                                          and r.requirement_id == "conditional_expected_persons"))
            for field, values in score_assertions(judgment).items():
                counts[field] += len(values)
            diagnosis_file = judgment_file.with_name("diagnosis.json")
            if diagnosis_file.is_file():
                diagnosis = SealedDiagnosis.model_validate_json(diagnosis_file.read_bytes())
                feedback.extend(development_feedback_from_review(judgment, diagnosis))
        receipt = ScientificDevelopmentReceipt(
            evaluator_digest=self.context.digest, authority_digest=canonical_digest(self.authority),
            development_digest=digest(self.paths.private / "development-cases.json"),
            package_digest=package_fingerprint, judgment_digests=seals, feedback=tuple(feedback[:100]),
            outcomes=ScientificOutcomeVector(
                scheduled_tasks=4, evaluated_tasks=len(seals), target_slots=counts["slots"],
                scientifically_attained_tasks=counts["attained"],
                accepted_unique_observations=min(counts["slots"], counts["accepted"]),
                correct_assertions=counts["correct"], unsupported_assertions=counts["unsupported"],
                consequential_errors=counts["consequential"], unassessed_assertions=counts["unassessed"],
                appropriate_abstentions=counts["withheld"], unnecessary_abstentions=counts["unnecessary"],
                technical_failures=counts["technical"], model_calls=counts["calls"],
                scientifically_complete_records=counts["complete_records"],
                verified_derivations=counts["derivations"], useful_partial_observations=counts["partial"],
            ),
        )
        metrics = EvaluationMetrics(
            record_correctness=0, field_correctness=0, reference_coverage=0, correct_coverage=0,
            provenance_completeness=0, unsupported_observation_rate=0, matched_records=0,
            reference_records=0, predicted_records=0, reasoning_calls=counts["calls"], tool_calls=0, runtime_seconds=0,
        )
        evaluation = DevelopmentEvaluation(
            evaluation_id=f"{stage}-{arm}", partition=DatasetPartition.DEVELOPMENT,
            task_ids=tuple(row["task"]["task_id"] for row in self.dev), metrics=metrics, scientific=receipt,
        )
        atomic(work / "evaluation.json", evaluation.model_dump(mode="json"))
        return evaluation

    def compile_candidate(self, root, candidate, iteration, attempt):
        stage = f"mutation-{iteration:02}"
        trial = root / stage / f"preflight-{attempt}.json"
        results = {}
        for row in self.dev:
            package = scoped_identity_package(candidate, row)
            task = bind_fixed_task(package, row, self.authority)
            compilation = ProjectExecutionCompiler(default_capability_registry()).compile(
                package, task, approval=ExecutionApproval.EXPERIMENTAL,
                externally_satisfied_capabilities=("information_discovery", "information_acquisition", "document_parsing"),
            )
            results[task.task_id] = compilation.model_dump(mode="json")
        trial.parent.mkdir(parents=True, exist_ok=True)
        atomic(trial, {"candidate": candidate.model_dump(mode="json"), "compilations": results})
        errors = [
            str(error) for value in results.values() if not value["report"]["executable"]
            for error in (value["report"]["errors"] or value["report"]["capability_gaps"] or ["not executable"])
        ]
        if errors:
            raise ValueError("; ".join(dict.fromkeys(errors))[:500])
        return stage

    def run_arm(self, arm):
        from grounding import verified_hypotheses

        root = self.paths.private / "search" / arm
        root.mkdir(parents=True, exist_ok=True)
        parent = load_project_package(self.paths.archive / self.frozen["parents"][arm]["path"])
        baseline = self.evaluate_cases(arm, "dev-baseline", parent)
        contract = ScientificRefinementContract(
            evaluator_digest=self.context.digest, authority_digest=canonical_digest(self.authority),
            development_digest=digest(self.paths.private / "development-cases.json"), task_ids=baseline.task_ids,
        )
        engine = root / "history.json"
        if engine.exists():
            result = IterativeAdaptationResult.model_validate_json(engine.read_bytes())
        else:
            lifecycle = PackageLifecycleRegistry(Database(Path(mkdtemp(prefix="lifecycle-", dir=root)) / "registry.sqlite3"))
            lifecycle.register(parent)
            assigned = {package_digest(parent): "dev-baseline"}
            available = {item.capability_id for item in default_capability_registry().definitions()
                         if item.status is CapabilityStatus.IMPLEMENTED}
            available -= {"language_identification", "evidence_translation", "geocoding"}
            adapter = IterativePackageAdapter(RecordedReviewBackend(self, root / "proposals", learner=True), lifecycle)

            def evaluate(package):
                stage = assigned[package_digest(package)]
                return baseline if stage == "dev-baseline" else self.evaluate_cases(arm, stage, package)

            def compile_candidate(candidate, iteration, attempt):
                assigned[package_digest(candidate)] = self.compile_candidate(root, candidate, iteration, attempt)

            def hypotheses(package, receipt):
                return verified_hypotheses(self, arm, assigned[receipt.package_digest], package, receipt)

            def checkpoint(record):
                atomic(root / f"iteration-{record.iteration:02}.json", record.model_dump(mode="json"))
                print(f"{arm} mutation {record.iteration}: {record.decision.value} — {record.decision_rationale}", flush=True)

            result = adapter.refine(
                initial_digest=package_digest(parent), evaluate_development=evaluate, available_capabilities=available,
                limits=IterativeAdaptationLimits(
                    max_iterations=3, max_candidates=3, max_reasoning_calls=6,
                    max_runtime_seconds=self.resources["maximum_learned_search_wall_seconds_per_arm"],
                ),
                criteria=SelectionCriteria(), scientific_contract=contract, mutation_hypotheses=hypotheses,
                compile_candidate=compile_candidate, checkpoint_iteration=checkpoint,
                repair_requirements=ObjectiveRepairRequirements(
                    authoritative_objective=parent.objective, scientific_requirements=tuple(self.authority.values()),
                    protected_package_paths=("scientific_formulas",),
                    required_capabilities=("evidence_extraction", "scientific_validation"),
                ),
            )
            if self.stopped.is_set():
                return
            atomic(engine, result.model_dump(mode="json"))
        retained = [step for step in result.iterations if step.decision.value == "accepted"]
        if retained:
            step = retained[-1]
            prior = parent if len(retained) == 1 else retained[-2].proposed_package
            before = self.evaluate_cases(arm, "confirm-parent", prior, diagnose=False)
            after = self.evaluate_cases(arm, "confirm-selected", step.proposed_package, diagnose=False)
            status, reason = contract.assess(before.scientific.outcomes, after.scientific.outcomes)
            atomic(root / "confirmation.json", {"status": status, "reason": reason,
                                                "parent": before.model_dump(mode="json"),
                                                "selected": after.model_dump(mode="json")})
        for stage in STAGES[1:]:
            for row in self.dev:
                key = f"{stage}/{arm}/{row['task']['task_id']}"
                if self.ledger["cells"][key]["state"] == "scheduled":
                    self.put("cells", key, state="not_executed", reason="No distinct approved trial for this slot.")
        self.put("refinements", arm, state="completed", selected_digest=result.selected_digest,
                 candidates_evaluated=result.candidates_evaluated)

    def run(self):
        self.check_token_limit()
        self.phase(self.reconstruct, self.dev)
        if not self.stopped.is_set():
            self.phase(self.run_arm, tuple(ARMS))
        complete = all(row["state"] in TERMINAL for row in self.ledger["cells"].values())
        self.seal_state("execution_finished" if complete else "deferred")


def score_assertions(judgment):
    scores = {name: set() for name in (
        "correct", "unsupported", "consequential", "unassessed", "withheld", "unnecessary",
        "derivations", "complete_records", "partial",
    )}
    for claim in judgment.claims:
        finding = claim.independent_reconstruction
        submitted = claim.submitted_claim
        support_key = (claim.requirement_id, finding.finding_id if finding is not None else None)
        assertion_key = (claim.requirement_id, canonical_digest({
            "entity": submitted.entity, "time": submitted.time, "value": submitted.value, "unit": submitted.unit,
        }))
        if claim.measurement_correctness == "correct" and claim.evidence_support in {"supported", "supports_partial"} and finding:
            scores["correct"].add(support_key)
        if finding and claim.record_disposition == "partial_scientifically_useful":
            scores["partial"].add(support_key)
        if finding and claim.record_disposition in {"accepted", "accepted_with_qualification"}:
            scores["complete_records"].add(support_key)
        if claim.evidence_support == "unsupported":
            scores["unsupported"].add(assertion_key)
        if claim.measurement_correctness == "incorrect" or claim.derivation_validity == "incorrect":
            scores["consequential"].add(assertion_key)
        if claim.measurement_correctness == "unknown" or claim.evidence_support == "unverifiable" or claim.adjudication_required:
            scores["unassessed"].add(assertion_key)
        if claim.derivation_validity == "verified" and claim.record_disposition in {"accepted", "accepted_with_qualification"}:
            scores["derivations"].add(support_key)
    for abstention in judgment.abstentions:
        if abstention.disposition == "appropriate":
            scores["withheld"].add(abstention.requirement_id)
        if abstention.disposition in {"unnecessary", "inadequate", "contradictory"}:
            scores["unnecessary"].add(abstention.requirement_id)
    return scores


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "run"))
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--original", type=Path)
    options = parser.parse_args()
    archive = options.archive.resolve(strict=True)
    with (archive / ".execution.lock").open("a") as guard:
        fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if options.action == "freeze":
            if options.original is None:
                parser.error("Freeze requires the private Experiment 003 archive.")
            freeze(archive, options.original.resolve(strict=True))
        else:
            Pilot(archive).run()


if __name__ == "__main__":
    main()

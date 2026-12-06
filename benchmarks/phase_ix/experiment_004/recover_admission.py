"""Evaluate a real Experiment 004 proposal excluded by the first repair gate."""

import argparse
import fcntl
import os
import shutil
from pathlib import Path

from run_pilot import ARMS, STAGES, Pilot, atomic, digest, freeze, read, write
from grounding import verified_hypotheses

from hikari.adaptation.iterative import AdaptationIteration, CandidateDecision, IterativeAdaptationResult, MutationAttempt
from hikari.adaptation.mutation_search import check_technical_repair
from hikari.adaptation.scientific_mutation import ScientificMutationProposal, apply_scientific_mutation_with_receipt
from hikari.adaptation.scientific_refinement import ScientificRefinementContract, preserve_scientific_safeguards
from hikari.core.capability_registry import CapabilityStatus, default_capability_registry
from hikari.evaluation.study import canonical_digest
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import compare_packages, load_project_package, package_digest


def prepare(archive: Path, first: Path, *, original_round: int | None = None) -> None:
    frozen = read(first / "protocol/frozen-manifest.json")
    ledger = read(first / "experiment-completion-ledger.json")
    if ledger["state"] != "execution_finished" or ledger["freeze_sha256"] != digest(first / "protocol/frozen-manifest.json"):
        raise ValueError("Admission recovery requires the preserved terminal first pass.")
    if any(row["phase"] != "dev-baseline" and row["state"] != "not_executed" for row in ledger["cells"].values()):
        raise ValueError("Changing admission after observing candidate outcomes would invalidate the amendment.")
    folders = (
        "restricted/cells/dev-baseline",
        "restricted/evaluator-only/development/reconstructions",
        "restricted/evaluator-only/development/judgments/dev-baseline",
    )
    for name in folders:
        shutil.copytree(first / name, archive / name)
    receipt_paths = list((first / "restricted/cells/dev-baseline").rglob("cell.json"))
    receipt_paths.extend((first / "restricted/evaluator-only/development").rglob("judgment.json"))
    receipt_paths.extend((first / "restricted/evaluator-only/development").rglob("reconstruction.json"))
    candidates = {}
    for arm in ARMS:
        root = first / "restricted/search" / arm
        for path in sorted(root.glob("iteration-*.json")):
            step = read(path)
            if original_round is not None and step["iteration"] != original_round:
                continue
            attempts = step["mutation_attempts"]
            if len(attempts) != 2 or not all(item.get("proposal") for item in attempts):
                continue
            if (attempts[0].get("diagnostic") != "proposal must cite authorized development hypothesis identifiers"
                    or attempts[1].get("diagnostic") != "technical repair must address the same scientific hypothesis"):
                continue
            old = tuple(ScientificMutationProposal.model_validate(item["proposal"]) for item in attempts)
            request_paths = [root / "proposals" / (item["request_id"] + ".request.json") for item in attempts]
            result_paths = [root / "proposals" / (item["request_id"] + ".result.json") for item in attempts]
            archived = [read(path) for path in result_paths]
            if not all(
                item["status"] == "succeeded" and item["backend_name"] == "codex-cli"
                and item["usage"] is not None and item["structured_output"] == attempt["proposal"]
                for attempt, item in zip(attempts, archived, strict=True)
            ):
                raise ValueError("An archived proposal is not supported by its recorded actual model result.")
            context = read(request_paths[1])["context"]
            if context["parent_digest"] != frozen["parents"][arm]["package_digest"]:
                raise ValueError("The first-pass model receipt names a different parent.")
            try:
                check_technical_repair(*old, context["hypotheses"], "feedback")
            except ValueError:
                continue
            files = [path, *request_paths, *result_paths]
            candidates[arm] = {
                "iteration": step["iteration"], "history": path.relative_to(first).as_posix(),
                "files": {f.relative_to(first).as_posix(): digest(f) for f in files},
            }
            break
    if not candidates:
        raise ValueError("The preserved first pass has no unchanged proposal eligible for technical revalidation.")
    write(archive / "protocol/admission-recovery.json", {
        "first_archive": str(first), "first_freeze_sha256": ledger["freeze_sha256"],
        "first_terminal_ledger_sha256": digest(first / "experiment-completion-ledger.json"),
        "change": "Allow restoring the unique omitted feedback reference for the same originally proposed operation and target.",
        "selection": (
            "Earliest actual typed repair satisfying the corrected binding for each original parent."
            if original_round is None else
            f"Additional distinct archived repair from original round {original_round}, screened only on the corrected binding."
        ),
        "model_proposals_authorized": 0, "candidate_evaluation_slots_authorized_per_origin": 4,
        "scientific_conditions": "Same parent, sources, reviewer, projection, compiler, holdouts excluded, scoring policy and budgets as the first pass.",
        "trials": candidates,
        "reused_receipts": {path.relative_to(first).as_posix(): digest(path) for path in receipt_paths},
    })
    freeze(archive, Path(frozen["original_archive"]), admission_recovery=True)


class Recovery(Pilot):
    def __init__(self, root):
        super().__init__(root)
        self.recovery = read(self.paths.protocol / "admission-recovery.json")
        self.first = Path(self.recovery["first_archive"])
        if digest(self.first / "experiment-completion-ledger.json") != self.recovery["first_terminal_ledger_sha256"]:
            raise ValueError("The original terminal pilot ledger changed.")
        for relative, expected in self.recovery["reused_receipts"].items():
            if digest(root / relative) != expected:
                raise ValueError("A reused baseline or reconstruction receipt differs from its pinned original.")

    def extra_hidden_paths(self, *, learner):
        return (*super().extra_hidden_paths(learner=learner), self.first)

    def run_arm(self, arm):
        root = self.paths.private / "search" / arm
        parent = load_project_package(self.paths.archive / self.frozen["parents"][arm]["path"])
        baseline = self.evaluate_cases(arm, "dev-baseline", parent)
        selected = package_digest(parent)
        history = ()
        selection = self.recovery["trials"].get(arm)
        published_history = root / "history.json"
        if published_history.is_file():
            existing = IterativeAdaptationResult.model_validate_json(published_history.read_bytes())
            history, selected = existing.iterations, existing.selected_digest
        elif selection:
            for relative, expected in selection["files"].items():
                if digest(self.first / relative) != expected:
                    raise ValueError("An original actual proposal receipt changed after the recovery freeze.")
            old = read(self.first / selection["history"])
            original, repair = [ScientificMutationProposal.model_validate(item["proposal"]) for item in old["mutation_attempts"]]
            allowed = verified_hypotheses(self, arm, "dev-baseline", parent, baseline.scientific)
            check_technical_repair(original, repair, allowed, "feedback")
            available = {spec.capability_id for spec in default_capability_registry().definitions()
                         if spec.status is CapabilityStatus.IMPLEMENTED}
            available -= {"language_identification", "evidence_translation", "geocoding"}
            applied = apply_scientific_mutation_with_receipt(parent, repair, available_capabilities=available)
            candidate = applied.package
            preserve_scientific_safeguards(parent, candidate)
            original_round = selection["iteration"]
            stage = self.compile_candidate(root, candidate, original_round, 2)
            lifecycle = PackageLifecycleRegistry(Database(root / "recovery-lifecycle.sqlite3"))
            lifecycle.register(parent)
            descriptor = lifecycle.register(candidate, parent_digest=selected)
            if descriptor.state.value == "candidate":
                lifecycle.validate(descriptor.package_digest, actor="admission-recovery",
                                   rationale="Revalidated original model proposal and preserved authorities.")
                lifecycle.mark_executable(descriptor.package_digest, available_capabilities=available,
                                          actor="admission-recovery", rationale="Compiled every frozen development case.")
            revised = self.evaluate_cases(arm, stage, candidate)
            contract = self.contract(baseline)
            for evaluation, fingerprint in ((baseline, selected), (revised, descriptor.package_digest)):
                contract.validate_receipt(evaluation.scientific, package_digest=fingerprint, task_ids=evaluation.task_ids)
            state, reason = contract.assess(baseline.scientific.outcomes, revised.scientific.outcomes)
            history = (AdaptationIteration(
                iteration=original_round, parent_digest=selected, proposer_parent_digest=selected,
                candidate_digest=descriptor.package_digest, proposed_package=candidate,
                addressed_failure_ids=repair.addressed_feedback_ids, parent_evaluation=baseline, candidate_evaluation=revised,
                decision=CandidateDecision(state), decision_rationale=reason,
                backend_name="codex-cli", backend_version=old.get("backend_version"),
                proposal_rationale=repair.scientific_hypothesis,
                changed_components=compare_packages(parent, candidate).changed_sections,
                mutation_attempts=(MutationAttempt(
                    request_id=old["mutation_attempts"][1]["request_id"], status="compiled", repair=True,
                    proposal=repair.model_dump(mode="json"), candidate_digest=descriptor.package_digest,
                    receipt=applied.receipt.model_dump(mode="json"),
                ),),
            ),)
            if state == "accepted":
                selected = descriptor.package_digest
            print(f"{arm} revalidated actual proposal: {state} — {reason}", flush=True)
        selected_eval = history[-1].candidate_evaluation if history and history[-1].decision.value == "accepted" else baseline
        if not published_history.exists():
            atomic(published_history, IterativeAdaptationResult(
                initial_digest=package_digest(parent), selected_digest=selected, selected_evaluation=selected_eval,
                iterations=history, reasoning_calls_used=0, candidates_evaluated=len(history), elapsed_seconds=0,
                scientific_contract=self.contract(baseline), revision_strategy="feedback",
                alternative_digests=tuple(step.candidate_digest for step in history if step.decision.value == "alternative"),
            ).model_dump(mode="json"))
        if history and history[-1].decision.value == "accepted":
            before = self.evaluate_cases(arm, "confirm-parent", parent, diagnose=False)
            after = self.evaluate_cases(arm, "confirm-selected", history[-1].proposed_package, diagnose=False)
            status, reason = self.contract(baseline).assess(before.scientific.outcomes, after.scientific.outcomes)
            atomic(root / "confirmation.json", {
                "status": status, "reason": reason, "parent": before.model_dump(mode="json"),
                "selected": after.model_dump(mode="json"),
            })
        for stage in STAGES[1:]:
            for row in self.dev:
                key = f"{stage}/{arm}/{row['task']['task_id']}"
                if self.ledger["cells"][key]["state"] == "scheduled":
                    self.put("cells", key, state="not_executed", reason="No additional trial within the corrective amendment.")
        self.put("refinements", arm, state="completed", selected_digest=selected, candidates_evaluated=len(history))

    def contract(self, baseline):
        return ScientificRefinementContract(
            evaluator_digest=self.context.digest, authority_digest=canonical_digest(self.authority),
            development_digest=digest(self.paths.private / "development-cases.json"), task_ids=baseline.task_ids,
        )


class RecoverySealer(Recovery):
    """Finalize comparisons from terminal receipts after an evaluator timeout without dispatch."""

    def verify_checkout(self, version, status):
        if status:
            raise ValueError("Archive finalization requires a committed implementation.")
        self.finalizer_commit = version

    def production(self, key, row, package_path, *, diagnose=False):
        cell = self.ledger["cells"][key]
        if cell["state"] not in ("completed", "failed"):
            raise ValueError("Archive-only finalization cannot start or replace an unexecuted cell.")
        archived = self.paths.private / "cells" / key / "cell.json"
        if read(archived).get("package_digest") != package_digest(load_project_package(package_path)):
            raise ValueError("Candidate output does not match the frozen package.")
        return cell

    def compile_candidate(self, root, candidate, iteration, attempt):
        stage = f"mutation-{iteration:02}"
        compiled = read(root / stage / f"preflight-{attempt}.json")
        if compiled["candidate"] != candidate.model_dump(mode="json") or not all(
            item["report"]["executable"] for item in compiled["compilations"].values()
        ):
            raise ValueError("Archive-only finalization requires the same original compiled candidate.")
        return stage

    def seal(self):
        if self.ledger["state"] == "execution_finished":
            return
        for arm, selection in self.recovery["trials"].items():
            stage = f"mutation-{selection['iteration']:02}"
            cells = [self.ledger["cells"][f"{stage}/{arm}/{row['task']['task_id']}"] for row in self.dev]
            if any(cell["state"] not in ("completed", "failed") for cell in cells) or not any(
                cell.get("review_state") != "completed" for cell in cells
            ):
                raise ValueError("Archive-only finalization requires a completed run with unavailable scientific review.")
        snapshot = self.paths.protocol / "ledger-before-review-finalization.json"
        if not snapshot.exists():
            write(snapshot, self.ledger)
        for arm in ARMS:
            self.run_arm(arm)
        atomic(self.paths.protocol / "review-finalization.json", {
            "code_commit": self.finalizer_commit, "archived_ledger_sha256": digest(snapshot),
            "reason": "Preserve incomplete review as a missing judgment and apply the original frozen selection policy.",
            "new_model_calls": 0,
        })
        self.seal_state("execution_finished")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "run", "finalize"))
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--first", type=Path)
    parser.add_argument("--original-round", type=int, choices=(1, 2, 3))
    options = parser.parse_args()
    archive = options.archive.resolve(strict=True)
    with (archive / ".execution.lock").open("a") as guard:
        fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if options.action == "freeze":
            if options.first is None:
                parser.error("Freeze requires the original completed pilot.")
            prepare(archive, options.first.resolve(strict=True), original_round=options.original_round)
        elif options.action == "run":
            Recovery(archive).run()
        else:
            RecoverySealer(archive).seal()


if __name__ == "__main__":
    main()

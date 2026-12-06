"""Review the two matched displacement outputs with the original scientific seals."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from shutil import copyfile, which
import sys

BENCHMARK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BENCHMARK))

from hikari.evaluation.scientific_review import ReviewCase, SealedReconstruction
from hikari.evaluation.study import canonical_digest
from review_projection import displacement_cell, read
from source_first_review import _assessment, _evaluator, _invoke, blind_cell, pool, review_context, seal_input, write


def evaluate(args, key):
    frozen_directory = args.baseline_review / "displacement" / key / "source-first"
    original_case = ReviewCase.model_validate_json((frozen_directory / "case.json").read_bytes())
    reconstruction = SealedReconstruction.model_validate_json((frozen_directory / "reconstruction.json").read_bytes())
    context = review_context()
    if reconstruction.context_digest != context.digest or reconstruction.case_digest != original_case.digest:
        raise ValueError("Baseline reconstruction does not match the frozen case and review context.")
    roster = read(args.roster)
    descriptor = roster["cases"][key]
    raw = {
        "parent": displacement_cell(args.parent_root / key, descriptor, args.inputs),
        "revised": displacement_cell(args.revised_root / key, descriptor, args.inputs),
    }
    passages, coverage, local = pool(raw, original_case.task_objective)
    if passages != [item.model_dump(mode="json") for item in original_case.evidence]:
        raise ValueError("The matched evidence differs from the original reconstruction inputs.")
    return score_pair(args, key, original_case, reconstruction, frozen_directory / "reconstruction.json",
                      raw, passages, coverage, local,
                      "Identical provisional source-first reconstruction from the frozen baseline case.")


def score_pair(args, key, original_case, reconstruction, reconstruction_path, raw, passages,
               coverage, local, boundary, target=None):
    run_review = args.output / key
    seal_input(run_review / "case.json", original_case.model_dump(mode="json"))
    seal_input(run_review / "evidence-coverage.json", coverage)
    summary = {
        "case_id": key, "case_digest": original_case.digest, "context_digest": args.context_digest,
        "reconstruction_digest": reconstruction.digest if reconstruction is not None else None,
        "reconstruction": str(reconstruction_path) if reconstruction is not None else None,
        "reference_reuse": boundary,
        "scientific_authority": "provisional AI-assisted evaluation, independent investigator assessment pending",
        "arms": {},
    }

    context = review_context()
    if context.digest != args.context_digest:
        raise ValueError("Review context differs from the frozen context digest.")
    secret = args.blinding_salt.read_text(encoding="utf-8").strip()
    ordering = sorted(raw, key=lambda name: canonical_digest([secret, "matched", key, name]))
    evaluator = _evaluator(args, context) if not args.receipt_only else None
    for index, arm in enumerate(ordering, 1):
        identifier = "submission-" + canonical_digest([secret, "matched", key, index])[:18]
        submission, links = blind_cell(arm, raw[arm], passages, coverage["owners"], local[arm], identifier)
        directory = run_review / "blinded" / identifier
        seal_input(directory / "submission.json", submission.model_dump(mode="json"))
        judgment = None
        if not (submission.claims or submission.abstentions):
            reason = "no_submitted_scientific_records"
        elif evaluator is None:
            reason = "receipt_only"
        elif reconstruction is None:
            reason = "review_reconstruction_unavailable"
        elif reconstruction.state != "completed":
            reason = "reconstruction_did_not_complete"
        else:
            reference = directory / "reconstruction.json"
            if not reference.is_file():
                copyfile(reconstruction_path, reference)
            judgment = _invoke(
                "judgment", directory, lambda: evaluator.judge(original_case, submission, directory),
                args.output / "review-budget.json", args.token_ceiling,
            )
            reason = "review_budget_unavailable" if judgment is None else None
        summary["arms"][arm] = {
            "submission_id": identifier, "review_unavailability": reason,
            **_assessment(raw[arm], judgment, links, coverage["owners"], arm, target),
        }
    write(run_review / "review-summary.json", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roster", required=True, type=Path)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--baseline-review", required=True, type=Path)
    parser.add_argument("--parent-root", required=True, type=Path)
    parser.add_argument("--revised-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--case", action="append", required=True)
    parser.add_argument("--blinding-salt", required=True, type=Path)
    parser.add_argument("--context-digest", required=True)
    parser.add_argument("--token-ceiling", type=int, default=120_000)
    parser.add_argument("--timeout-seconds", type=int, default=105)
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--codex", default=which("codex") or "codex")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--authorize-public-review", action="store_true")
    mode.add_argument("--receipt-only", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    for key in args.case:
        result = evaluate(args, key)
        for arm, row in result["arms"].items():
            print(key, arm, row["candidate_state"], row["review_state"], row["review_unavailability"], flush=True)


if __name__ == "__main__":
    main()

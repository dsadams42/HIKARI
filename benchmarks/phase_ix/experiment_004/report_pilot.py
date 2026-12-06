"""Generate the Experiment 004 outcome from archived receipts without dispatching work."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

TERMINAL = {"completed", "failed", "not_executed", "structurally_unavailable"}
ARM_LABELS = {
    "objective-01": "objective_only",
    "demonstration-02": "historical_demonstrations",
}
COMPONENTS = {
    "agents": "operational_policy",
    "validation_policy": "scientific_validation",
    "knowledge_rules": "scientific_knowledge",
    "formula_bindings": "executable_rules",
    "workflow": "workflow_structure",
}
COUNTERS = (
    "scheduled_tasks",
    "evaluated_tasks",
    "target_slots",
    "scientifically_attained_tasks",
    "accepted_unique_observations",
    "scientifically_complete_records",
    "verified_derivations",
    "useful_partial_observations",
    "correct_assertions",
    "unsupported_assertions",
    "consequential_errors",
    "unassessed_assertions",
    "appropriate_abstentions",
    "unnecessary_abstentions",
    "technical_failures",
    "model_calls",
)
GAIN = (
    "scientifically_attained_tasks",
    "accepted_unique_observations",
    "scientifically_complete_records",
    "verified_derivations",
    "correct_assertions",
    "appropriate_abstentions",
)
LOSS = (
    "unsupported_assertions",
    "consequential_errors",
    "unassessed_assertions",
    "unnecessary_abstentions",
    "technical_failures",
)


def read(path):
    return json.loads(path.read_bytes())


def optional(path):
    return read(path) if path.is_file() else None


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def canonical(data):
    encoded = json.dumps(
        data, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def inside(archive, relative):
    path = (archive / relative).resolve()
    if Path(relative).is_absolute() or not path.is_relative_to(archive):
        raise ValueError(f"Expected an archive-relative path: {relative}")
    return path


def write(path, content):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        version = Path(stream.name)
        try:
            stream.write(content.encode())
            stream.flush()
            os.fchmod(stream.fileno(), 0o600)
            os.fsync(stream.fileno())
            version.replace(path)
        finally:
            version.unlink(missing_ok=True)


def write_json(path, data):
    write(
        path,
        json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
        + "\n",
    )


def load_run(archive):
    manifest_path = archive / "protocol/frozen-manifest.json"
    manifest = optional(manifest_path)
    ledger = optional(archive / "experiment-completion-ledger.json")
    if ledger and (not manifest or ledger.get("freeze_sha256") != sha(manifest_path)):
        raise ValueError("The ledger does not match the frozen manifest.")
    if not manifest:
        return {}, ledger or {}, {}
    for path, digest in manifest["file_digests"].items():
        if sha(inside(archive, path)) != digest:
            raise ValueError(f"Frozen input changed: {path}")
    roster = manifest["cells"]
    for key, cell in (ledger or {}).get("cells", {}).items():
        frozen = roster.get(key)
        if not frozen or any(
            frozen[field] != cell[field] for field in ("phase", "task_id", "arm")
        ):
            raise ValueError("The ledger contains a cell outside the frozen schedule.")
    return (
        manifest,
        ledger or {},
        {
            key: (ledger or {}).get("cells", {}).get(key, row)
            for key, row in roster.items()
        },
    )


def load_review(archive, manifest, cell):
    if not cell.get("judgment"):
        return None
    data = read(inside(archive, cell["judgment"]))
    actual = canonical({key: value for key, value in data.items() if key != "digest"})
    if (
        data["digest"] != actual
        or cell["judgment_digest"] != actual
        or cell["task_id"] != data["task_id"]
    ):
        raise ValueError(
            "An archived scientific judgment does not match its ledger seal."
        )
    if manifest["review_context_digest"] != data["context_digest"]:
        raise ValueError(
            "An archived scientific judgment has a different frozen reviewer context."
        )
    return data


def read_cell_rows(archive, manifest, cells):
    private_rows = []
    for key, cell in sorted(cells.items()):
        review = load_review(archive, manifest, cell)
        capture_path = inside(archive, cell["capture"]) if cell.get("capture") else None
        if capture_path is None:
            observed = list(
                (archive / "restricted/cells" / key / "production").glob(
                    "study-*/capture.json"
                )
            )
            if len(observed) == 1:
                capture_path = observed[0]
        capture = optional(capture_path) if capture_path else None
        valid = review is not None and review["state"] == "completed"
        private_rows.append(
            {
                "cell": key,
                "arm": cell["arm"],
                "phase": cell["phase"],
                "task_id": cell["task_id"],
                "state": cell["state"],
                "captured": capture is not None,
                "review_completed": valid,
                "reason": cell.get("reason", cell.get("failure")),
                "package_digest": cell.get("package_digest"),
                "judgment": cell.get("judgment"),
                "judgment_digest": review.get("digest") if valid else None,
                "capture": capture_path.relative_to(archive).as_posix()
                if capture_path
                else None,
                "claim_count": cell.get("claim_count"),
                "abstention_count": cell.get("abstention_count"),
                "runtime_reasoning_calls": cell.get("runtime_reasoning_calls"),
                "task_attainment": review["task_attainment"] if valid else None,
                "review_dispositions": dict(
                    Counter(value["record_disposition"] for value in review["claims"])
                )
                if valid
                else None,
                "abstention_dispositions": dict(
                    Counter(value["disposition"] for value in review["abstentions"])
                )
                if valid
                else None,
            }
        )
    return private_rows


def outcomes(evaluation):
    return (evaluation or {}).get("scientific", {}).get("outcomes") or {}


def reviewed_tasks(evaluation):
    return set((evaluation or {}).get("scientific", {}).get("judgment_digests", {}))


def public_score(evaluation):
    vector = outcomes(evaluation)
    return {
        "available": bool(vector),
        **{name: vector.get(name) for name in COUNTERS},
    }


def comparison(before, after):
    left, right = outcomes(before), outcomes(after)
    left_cases, right_cases = reviewed_tasks(before), reviewed_tasks(after)
    matched = len(left_cases & right_cases)
    comparable = bool(
        matched
        and left_cases == right_cases
        and left.get("scheduled_tasks") == right.get("scheduled_tasks") == matched
    )
    deltas = {
        name: right[name] - left[name]
        for name in COUNTERS
        if comparable and left.get(name) is not None and right.get(name) is not None
    }
    return {
        "matched_reviewed_cases": matched,
        "fully_matched": comparable,
        "delta": deltas if comparable else None,
        "scientific_improvements": sorted(
            [key for key in GAIN if deltas.get(key, 0) > 0]
            + [key for key in LOSS if deltas.get(key, 0) < 0]
        ),
        "scientific_regressions": sorted(
            [key for key in GAIN if deltas.get(key, 0) < 0]
            + [key for key in LOSS if deltas.get(key, 0) > 0]
        ),
    }


def verify_evaluation(manifest, index, arm, stage, evaluation):
    if evaluation is None:
        return
    receipt = evaluation["scientific"]
    if receipt["evaluator_digest"] != manifest["review_context_digest"]:
        raise ValueError(
            f"The {stage} evaluation has a different frozen reviewer context."
        )
    roster = {
        row["task_id"]: row
        for row in index
        if row["arm"] == arm and row["phase"] == stage
    }
    if set(evaluation["task_ids"]) != roster.keys():
        raise ValueError(
            f"The {stage} evaluation does not match its frozen task roster."
        )
    for task_id, digest in receipt["judgment_digests"].items():
        if roster[task_id]["judgment_digest"] != digest:
            raise ValueError(
                f"The {stage} evaluation refers to a different judgment receipt."
            )


def read_arm(archive, manifest, ledger, index, arm):
    root = archive / "restricted/search" / arm
    frozen = manifest["parents"][arm]
    arm_cells = [cell for cell in index if cell["arm"] == arm]
    stages = sorted({cell["phase"] for cell in arm_cells})
    evaluations = {
        stage: optional(root / stage / "evaluation.json") for stage in stages
    }
    for stage, evaluation in evaluations.items():
        verify_evaluation(manifest, index, arm, stage, evaluation)
    history = optional(root / "history.json")
    iterations = (history or {}).get("iterations")
    if iterations is None:
        iterations = [read(path) for path in sorted(root.glob("iteration-*.json"))]
    baseline = evaluations.get("dev-baseline")
    before, after = (
        evaluations.get("confirm-parent"),
        evaluations.get("confirm-selected"),
    )
    confirmation = optional(root / "confirmation.json")
    if confirmation and (
        confirmation["parent"] != before or confirmation["selected"] != after
    ):
        raise ValueError(
            "Confirmation summary does not match archived parent and selected evaluations."
        )
    ancestry = {
        frozen["package_digest"]: "dev-baseline",
        **{
            row["candidate_digest"]: f"mutation-{row['iteration']:02}"
            for row in iterations
            if row.get("candidate_digest")
        },
    }
    private, aggregate, trajectory = [], [], []
    for iteration in iterations:
        number = iteration["iteration"]
        stage = f"mutation-{number:02}"
        candidate_eval = evaluations[stage]
        if (
            candidate_eval
            and iteration.get("candidate_evaluation")
            and iteration["candidate_evaluation"] != candidate_eval
        ):
            raise ValueError(
                "Iteration candidate evaluation does not match its separately archived receipt."
            )
        parent_stage = ancestry.get(
            iteration.get("proposer_parent_digest", iteration["parent_digest"])
        )
        parent_eval = evaluations.get(parent_stage)
        if parent_eval and parent_eval != iteration["parent_evaluation"]:
            raise ValueError(
                "Iteration parent evaluation does not match its separately archived receipt."
            )
        attempts = []
        for attempt in iteration.get("mutation_attempts", ()):
            position = 2 if attempt["repair"] else 1
            preflight = root / stage / f"preflight-{position}.json"
            details = optional(preflight)
            applied = attempt.get("receipt")
            passed = bool(
                details
                and len(details["compilations"]) == 4
                and all(
                    task["report"]["executable"]
                    for task in details["compilations"].values()
                )
            )
            sections = [change["field"] for change in (applied or {}).get("diff", [])]
            operation = (attempt.get("proposal") or {}).get("operation")
            operation_kind = (
                operation.get("kind") if isinstance(operation, dict) else None
            )
            attempts.append(
                {
                    "attempt": position,
                    "repair": attempt["repair"],
                    "status": attempt["status"],
                    "provider_returned_proposal": attempt.get("proposal") is not None,
                    "applied": applied is not None,
                    "preflight_archived": details is not None,
                    "compiled_all_development_tasks": passed,
                    "operation_kind": operation_kind if applied else None,
                    "scientific_components": sorted(
                        {COMPONENTS[field] for field in sections if field in COMPONENTS}
                    ),
                }
            )
        deltas = comparison(parent_eval, candidate_eval)
        candidate_cells = [row for row in arm_cells if row["phase"] == stage]
        aggregate.append(
            {
                "round": number,
                "decision": iteration["decision"],
                "attempts": attempts,
                "parent_checkpoint": parent_stage,
                "candidate_result": public_score(candidate_eval),
                "empirical_capture": any(row["captured"] for row in candidate_cells),
                "versus_parent": deltas,
            }
        )
        private.append(
            {
                "round": number,
                "stage": stage,
                "parent_digest": iteration.get("proposer_parent_digest")
                or iteration["parent_digest"],
                "candidate_digest": iteration.get("candidate_digest"),
                "decision": iteration["decision"],
                "decision_rationale": iteration["decision_rationale"],
                "hypothesis": iteration.get("proposal_rationale"),
                "addressed_development_feedback_ids": iteration.get(
                    "addressed_failure_ids", []
                ),
                "attempts_with_diffs": iteration.get("mutation_attempts", []),
                "scientific_comparison": deltas,
            }
        )
    for stage, evaluation in evaluations.items():
        trajectory.append(
            {
                "supervision": ARM_LABELS[arm],
                "checkpoint": stage,
                "candidate_decision": next(
                    (
                        row["decision"]
                        for row in aggregate
                        if f"mutation-{row['round']:02}" == stage
                    ),
                    None,
                ),
                **public_score(evaluation),
            }
        )
    final = (history or {}).get("selected_evaluation")
    replay = comparison(before, after)
    last_accepted = next(
        (row for row in reversed(aggregate) if row["decision"] == "accepted"), None
    )
    initially_improved = (
        last_accepted["versus_parent"]["scientific_improvements"]
        if last_accepted
        else []
    )
    repeated_endpoints = sorted(
        set(initially_improved) & set(replay["scientific_improvements"])
    )
    return (
        {
            "status": (ledger.get("refinements", {}).get(arm) or {}).get(
                "state", "pending"
            ),
            "baseline": public_score(baseline),
            "iterations": aggregate,
            "selected": public_score(final),
            "confirmation": {
                "status": confirmation["status"] if confirmation else "unavailable",
                "parent": public_score(before),
                "selected": public_score(after),
                "parent_vs_selected": replay,
                "reproduced_scientific_endpoints": repeated_endpoints,
            },
        },
        {
            "frozen_parent": frozen,
            "history_available": history is not None,
            "iterations": private,
            "confirmation_reason": confirmation.get("reason") if confirmation else None,
        },
        trajectory,
    )


def measured(rows, field):
    values = [row[field] for row in rows if row.get(field) is not None]
    return {
        "reported_sum": sum(values) if values else None,
        "with_value": len(values),
        "total": len(rows),
    }


def resource_usage(archive, cells, budget):
    private = archive / "restricted"
    sources = [
        ("scientific_runtime", sorted((private / "cells").rglob("*.request.json"))),
        (
            "scientific_review",
            sorted((private / "evaluator-only").rglob("*.request.json")),
        ),
        (
            "mutation_proposal",
            sorted((private / "search").glob("*/proposals/*.request.json")),
        ),
    ]
    token_fields = (
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "reasoning_calls",
    )
    entries = []
    for default, paths in sources:
        for request in paths:
            response_path = request.with_name(
                request.name.removesuffix(".request.json") + ".result.json"
            )
            response = optional(response_path)
            result = (response or {}).get("result", response) or {}
            usage = result.get("usage") or {}
            prefix = request.name.split("-")[0]
            group = (
                {
                    "reconstruct": "source_first_reconstruction",
                    "judge": "scientific_correspondence",
                    "diagnose": "qualitative_diagnosis",
                }.get(prefix, default)
                if default == "scientific_review"
                else default
            )
            stage = re.fullmatch(
                r"scientific-mutation-([1-9][0-9]*)-a([12])\.request\.json",
                request.name,
            )
            entries.append(
                {
                    "request": request.relative_to(archive).as_posix(),
                    "result": response_path.relative_to(archive).as_posix()
                    if response
                    else None,
                    "stage": group,
                    "round": int(stage.group(1)) if stage else None,
                    "repair": stage.group(2) == "2" if stage else None,
                    "provider_status": result.get("status"),
                    "model_wall_seconds": (response or {}).get("elapsed_seconds"),
                    **{field: usage.get(field) for field in token_fields},
                }
            )
    dispatches = [
        read(path) for path in sorted((private / "cells").rglob("dispatch.json"))
    ]
    return resource_summary(entries, dispatches, cells, budget), entries


def resource_summary(entries, dispatches, cells, budget):
    numeric_fields = (
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "reasoning_calls",
        "model_wall_seconds",
    )

    def summarize(rows):
        return {
            "requests_archived": len(rows),
            "responses_archived": sum(row["result"] is not None for row in rows),
            "requests_without_archived_response": sum(
                row["result"] is None for row in rows
            ),
            **{name: measured(rows, name) for name in numeric_fields},
        }

    stages = {
        group: summarize([row for row in entries if row["stage"] == group])
        for group in sorted({str(row["stage"]) for row in entries})
    }
    result = {
        "frozen_authorization": budget,
        "model": summarize(entries),
        "model_by_stage": stages,
        "production_dispatch_receipts": len(dispatches),
        "production_elapsed_seconds_summed": measured(dispatches, "elapsed_seconds"),
        "production_reported_reasoning_calls": measured(
            cells, "runtime_reasoning_calls"
        ),
        "public_acquisition_requests": None,
        "monetary_cost": None,
        "human_intervention_minutes": None,
        "definitions": [
            "A persisted request establishes a recorded attempt. A missing provider response leaves usage unmeasured.",
            "Input plus output counts only provider-reported values; cached input is already included in input.",
            "Wall durations are summed across receipts. Overlapping calls can make this larger than elapsed clock time.",
            "External tool use was disallowed by the fixed-evidence protocol. Provider billing and independent human review are unmeasured.",
        ],
    }
    usage = result["model"]
    tokens = [usage[name]["reported_sum"] for name in ("input_tokens", "output_tokens")]
    result["known_input_plus_output_tokens"] = (
        sum(value for value in tokens if value is not None)
        if any(value is not None for value in tokens)
        else None
    )
    return result


def summarize_attempts(arms, entries, cells):
    rounds = [row for arm in arms.values() for row in arm["iterations"]]
    attempts = [attempt for row in rounds for attempt in row["attempts"]]
    raw = [entry for entry in entries if entry["stage"] == "mutation_proposal"]
    return {
        "rounds_recorded": len(rounds),
        "initial_request_receipts": sum(row["repair"] is False for row in raw),
        "technical_repair_request_receipts": sum(row["repair"] is True for row in raw),
        "request_receipts_not_yet_classified_by_attempt_checkpoint": max(
            0, len(raw) - len(attempts)
        ),
        "initial_attempts_by_disposition": dict(
            Counter(row["status"] for row in attempts if not row["repair"])
        ),
        "technical_repairs_by_disposition": dict(
            Counter(row["status"] for row in attempts if row["repair"])
        ),
        "structured_proposals": sum(
            row["provider_returned_proposal"] for row in attempts
        ),
        "typed_and_authority_preserving_applications": sum(
            row["applied"] for row in attempts
        ),
        "preflight_attempts_with_archived_compilation": sum(
            row["preflight_archived"] for row in attempts
        ),
        "compiled_on_all_frozen_development_cases": sum(
            row["compiled_all_development_tasks"] for row in attempts
        ),
        "candidate_slots_with_actual_scientific_capture": len(
            {
                (row["phase"], row["arm"])
                for row in cells
                if row["phase"].startswith("mutation-") and row["captured"]
            }
        ),
        "candidate_slots_with_archived_end_to_end_evaluation": sum(
            row["candidate_result"]["available"] for row in rounds
        ),
        "candidate_slots_with_fully_matched_scientific_review": sum(
            row["versus_parent"]["fully_matched"] for row in rounds
        ),
        "selection_decisions": dict(Counter(row["decision"] for row in rounds)),
        "operations_for_typed_applications": dict(
            Counter(
                row["operation_kind"]
                for row in attempts
                if row["operation_kind"]
                in {
                    "add_extraction_guidance",
                    "add_provisional_knowledge",
                    "revise_provisional_knowledge",
                    "revise_provisional_task_argument",
                    "require_literal_source_quote",
                }
            )
        ),
        "changed_scientific_components": dict(
            Counter(group for row in attempts for group in row["scientific_components"])
        ),
    }


def prior_audit(path):
    if path is None:
        return {"published_results_commit": "d838c09", "audit_available": False}
    audit = read(path)
    revisions = Counter(item["revision"]["outcome"] for item in audit["refinements"])
    defect_types = sorted(
        {item["layer"] for item in audit.get("established_projection_defects", [])}
    )
    return {
        "published_results_commit": "d838c09",
        "audit_available": True,
        "audit_sha256": sha(path),
        "refinements_audited": audit["counts"]["refinements"],
        "revision_outcomes": dict(sorted(revisions.items())),
        "candidate_evaluations": audit["counts"][
            "revision_candidates_empirically_evaluated"
        ],
        "established_engineering_defect_layers": defect_types,
    }


def summarize_science(outcome):
    arms = outcome["supervision"]
    trials = [row for arm in arms.values() for row in arm["iterations"]]
    qualified = [trial for trial in trials if trial["versus_parent"]["fully_matched"]]
    recovery = outcome.get("admission_recovery")
    confirmations = (
        [row["confirmation"] for row in recovery["trials"]]
        if recovery
        else [arm["confirmation"] for arm in arms.values()]
    )
    repeated = [
        trial for trial in confirmations if trial["parent_vs_selected"]["fully_matched"]
    ]
    roles = outcome["proposals"]["changed_scientific_components"]
    return {
        "fully_matched_trials": len(qualified),
        "task_attainment_improvements": sum(
            row["versus_parent"]["delta"].get("scientifically_attained_tasks", 0) > 0
            for row in qualified
        ),
        "fewer_unnecessary_abstentions": sum(
            row["versus_parent"]["delta"].get("unnecessary_abstentions", 0) < 0
            for row in qualified
        ),
        "more_verified_derivations": sum(
            row["versus_parent"]["delta"].get("verified_derivations", 0) > 0
            for row in qualified
        ),
        "more_scientifically_complete_records": sum(
            row["versus_parent"]["delta"].get("scientifically_complete_records", 0) > 0
            for row in qualified
        ),
        "more_useful_partials": sum(
            row["versus_parent"]["delta"].get("useful_partial_observations", 0) > 0
            for row in qualified
        ),
        "improvements_accompanied_by_regression": sum(
            bool(
                row["versus_parent"]["scientific_improvements"]
                and row["versus_parent"]["scientific_regressions"]
            )
            for row in qualified
        ),
        "confirmation_runs_with_full_matched_review": len(repeated),
        "confirmations_selected_again": sum(
            trial["status"] == "accepted" for trial in repeated
        ),
        "confirmed_scientific_improvement": sum(
            trial["status"] == "accepted"
            and bool(trial["reproduced_scientific_endpoints"])
            and not trial["parent_vs_selected"]["scientific_regressions"]
            for trial in repeated
        ),
        "changed_components": sorted(roles),
        "blind_or_human_adjudication_complete": False,
    }


def assessment(outcome):
    prior = outcome["experiment_003_audit"]
    proposals = outcome["proposals"]
    findings = outcome["scientific_findings"]
    decisions = proposals["selection_decisions"]
    matched = findings["fully_matched_trials"]
    complete = outcome["execution_state"] == "execution_finished"
    no_requests = prior.get("revision_outcomes", {}).get(
        "no_eligible_development_feedback"
    )
    audit_reasons = (
        "The former revision gate required an established configuration cause with adequate trace support. "
        f"The sealed forensic receipts report {no_requests} configurations with no eligible development feedback. "
        "A correct independent judgment or a plausible cause alone could not open the learner."
        if no_requests is not None
        else "The publication-safe forensic audit was unavailable to the reporter."
    )
    forensic_failures = (
        "One model submitted a full package containing meaningful edits and incidental changes to frozen "
        "initialization and preflight extensions. Authority preservation rejected it before compilation. The other "
        "model subprocess hit its per-call wall-time ceiling and returned no structured candidate. Neither attempt "
        "reached a candidate scientific execution."
        if prior.get("audit_available")
        else "Unavailable without the verified Experiment 003 trace audit."
    )
    counts_status = (
        "Counts are provisional while additional work may run."
        if not complete
        else "Counts cover the terminal ledger."
    )
    typed = proposals["typed_and_authority_preserving_applications"]
    accepted = decisions.get("accepted", 0)
    applicability = (
        "on this fixed development roster, under provisional independent AI review"
    )
    no_science = "The archive contains no fully reviewed parent–candidate comparisons."
    recovery = outcome.get("admission_recovery")
    scope = (
        f" The original pass preserved {proposals['first_pass_typed_applications']} typed applications. "
        f"The correction revalidated {proposals['unchanged_archived_repairs_revalidated']} unchanged archived repairs "
        "without new proposal calls."
        if recovery
        else ""
    )
    selection_note = ""
    if recovery:
        selected = {
            arm.replace("_", " "): record["selection"]["selected_round"]
            for arm, record in outcome["supervision"].items()
            if record["selection"]["selected_round"] is not None
        }
        if selected:
            selection_note = (
                " In the matched cross-recovery comparison, the selected rounds were "
                + ", ".join(f"{number} for {arm}" for arm, number in selected.items())
                + "."
            )
        else:
            selection_note = " The matched cross-recovery comparison has no retained recovered configuration."
    questions = [
        (
            "Why did four Experiment 003 configurations produce no scientific revision requests?",
            audit_reasons,
        ),
        ("Why did the two Experiment 003 revision attempts fail?", forensic_failures),
        (
            "Can the revised learner generate typed, scientifically meaningful mutations?",
            f"Actual proposals produced {typed} typed, authority-preserving scientific configuration applications. "
            "Their effectiveness is measured by execution and independent comparison."
            if typed
            else "No actual model proposal has yet been recorded as a typed, authority-preserving scientific configuration application.",
        ),
        (
            "Can the mutations preserve immutable scientific authority by construction?",
            (
                "The typed surface permits edits only to designated operational or provisional fields. Formula definitions, "
                "approved resources, evidence boundaries, task authority and permissions are outside the edit surface. "
                "The deterministic applier also runs the existing safeguard checks. Deterministic contract coverage and actual "
                "application counts are separate evidence."
            ),
        ),
        (
            "How many proposed mutations were valid?",
            (
                f"{typed} of {proposals['structured_proposals']} recorded structured proposals produced an authority-preserving typed application. "
                f"These counts include initial attempts and bounded repairs. {counts_status}{scope}"
            ),
        ),
        (
            "How many mutations compiled?",
            (
                f"{proposals['compiled_on_all_frozen_development_cases']} passed compilation on every frozen development case. "
                f"{proposals['preflight_attempts_with_archived_compilation']} preflight attempts have archived compilation receipts."
            ),
        ),
        (
            "How many reached empirical scientific evaluation?",
            (
                f"{proposals['candidate_slots_with_actual_scientific_capture']} candidate slots have actual execution captures. "
                f"{proposals['candidate_slots_with_archived_end_to_end_evaluation']} have archived scientific evaluation vectors. "
                f"{matched} had a complete matched review."
            ),
        ),
        (
            "Which configuration components changed?",
            f"Applied proposals changed {', '.join(findings['changed_components']).replace('_', ' ')}. "
            "The restricted trajectory records exact field diffs, proposal provenance and selected status."
            if findings["changed_components"]
            else "No applied scientific component changes are archived.",
        ),
        (
            "Which hypotheses were supported or rejected by development results?",
            (
                f"Selection retained {accepted} proposals, rejected {decisions.get('rejected', 0)}, preserved "
                f"{decisions.get('alternative', 0)} as alternatives. Failed proposal rounds remaining after recovery = {decisions.get('failed', 0)}. "
                "Arms and rounds give the matched endpoint deltas. Exact rationales and feedback links remain in restricted custody; "
                f"an accepted proposal may improve scientific results or preserve results with lower resource use.{selection_note}"
            ),
        ),
        (
            "Did any mutation improve task attainment?",
            f"{findings['task_attainment_improvements']} of {matched} fully reviewed comparisons improved task attainment {applicability}."
            if matched
            else no_science,
        ),
        (
            "Did any mutation reduce unnecessary abstentions?",
            f"{findings['fewer_unnecessary_abstentions']} of {matched} fully reviewed comparisons reduced unnecessary abstention {applicability}."
            if matched
            else no_science,
        ),
        (
            "Did any mutation improve derivation or record assembly?",
            f"Among {matched} fully reviewed comparisons, {findings['more_verified_derivations']} increased verified derivations, "
            f"{findings['more_scientifically_complete_records']} increased complete records, and "
            f"{findings['more_useful_partials']} increased scientifically useful partials."
            if matched
            else no_science,
        ),
        (
            "Were improvements accompanied by regressions?",
            f"{findings['improvements_accompanied_by_regression']} of {matched} comparisons combined a scientific improvement with regression "
            "on a separate reported endpoint. An unresolved tradeoff does not displace the incumbent."
            if matched
            else no_science,
        ),
        (
            "Were observed improvements reproducible in confirmation replays?",
            f"{findings['confirmation_runs_with_full_matched_review']} replay pairs were fully reviewed. "
            f"{findings['confirmations_selected_again']} selected the revised configuration again and "
            f"{findings['confirmed_scientific_improvement']} repeated a measurable scientific improvement without observed regression."
            if findings["confirmation_runs_with_full_matched_review"]
            else "No fully reviewed confirmation replay is available. Confirmation is required only for a retained mutation.",
        ),
        (
            "What distinguishes engineering corrections from learned configuration improvement?",
            (
                "Projection, binding-state, and reviewer-adapter corrections precede the pilot baseline. The learned comparison "
                "holds the runtime, fixed evidence, reviewer and budgets constant and changes only a typed configuration. "
                "The admission correction restored access to an already recorded proposal. It adds no scientific "
                "change by itself. Any comparison with the earlier runtime is an engineering comparison."
            ),
        ),
        (
            "What remains unknown about the value of historical demonstrations?",
            (
                "This development pilot starts from one archived configuration per supervision condition. It cannot isolate the "
                "demonstration effect, separate it from initial candidate variation, or test generalization."
            ),
        ),
        (
            "Is the learning mechanism ready for another factorial generalization study?",
            "The replay supports a separately frozen prospective replication; independent human review and multiple "
            "initializations remain necessary to evaluate generalization statistically."
            if findings["confirmed_scientific_improvement"]
            else "This pilot does not yet establish a reproducible scientific gain. A new factorial generalization study "
            "would require prospective evidence and a new independent holdout.",
        ),
    ]
    return "# Experiment 004 final scientific assessment\n\n" + "\n".join(
        f"{index}. **{question}** {answer}\n"
        for index, (question, answer) in enumerate(questions, 1)
    )


def phase_summary(cell_index):
    phase_counts = defaultdict(list)
    for row in cell_index:
        phase_counts[row["phase"]].append(row)
    return {
        phase: {
            "scheduled": len(rows),
            "operational_states": dict(Counter(row["state"] for row in rows)),
            "actual_execution_captures": sum(row["captured"] for row in rows),
            "sealed_complete_reviews": sum(row["review_completed"] for row in rows),
            "scientific_task_attainment": dict(
                Counter(row["task_attainment"] or "unavailable" for row in rows)
            ),
            "submitted_claims": measured(rows, "claim_count"),
            "submitted_abstentions": measured(rows, "abstention_count"),
        }
        for phase, rows in sorted(phase_counts.items())
    }


def build(archive, audit_path):
    manifest, ledger, cells = load_run(archive)
    cell_index = read_cell_rows(archive, manifest, cells)
    budget = manifest.get("resources", {})
    resource_summary, resource_index = resource_usage(archive, cell_index, budget)
    arms, private, trajectories = {}, {}, []
    for arm in sorted(manifest.get("parents", {})):
        public_arm, private[arm], points = read_arm(
            archive, manifest, ledger, cell_index, arm
        )
        arms[ARM_LABELS[arm]] = public_arm
        trajectories.extend(points)

    terminal = ledger.get("state") == "execution_finished"
    if terminal and any(row["state"] not in TERMINAL for row in cell_index):
        raise ValueError("The terminal ledger includes unfinished frozen cells.")
    outcome = {
        "experiment": "Experiment 004 scientific configuration mutation",
        "execution_state": ledger.get(
            "state", "frozen_without_ledger" if manifest else "not_frozen"
        ),
        "frozen_protocol_sha256": ledger.get("freeze_sha256"),
        "implementation_commit": manifest.get("hikari_commit"),
        "model": manifest.get("model"),
        "ledger_updated_at": ledger.get("updated_at"),
        "study_design": {
            "development_only": True,
            "held_out_generalization_test": False,
            "confirmation": "Paired immediate parent and selected configuration replay on the same four development tasks.",
            "unrun_slots": "A terminal not_executed slot stays in the scheduled denominator. No result is imputed.",
        },
        "experiment_003_audit": prior_audit(audit_path),
        "supervision": arms,
        "proposals": summarize_attempts(arms, resource_index, cell_index),
        "primary_cells_by_phase": phase_summary(cell_index),
        "independent_human_adjudication": ledger.get(
            "independent_human_adjudication", "pending"
        ),
        "operational_resources": resource_summary,
    }
    outcome["scientific_findings"] = summarize_science(outcome)
    return outcome, private, cell_index, resource_index, trajectories


def snapshot(archive, audit_path):
    ledger_path = archive / "experiment-completion-ledger.json"
    for _ in range(4):
        before = sha(ledger_path) if ledger_path.is_file() else None
        try:
            result = build(archive, audit_path)
        except ValueError:
            if before == (sha(ledger_path) if ledger_path.is_file() else None):
                raise
            continue
        if before == (sha(ledger_path) if ledger_path.is_file() else None):
            return result
    raise ValueError(
        "The active ledger changed during four successive report snapshots."
    )


def verify_recovery(first, recovery):
    first_manifest, first_ledger, first_cells = load_run(first)
    new_manifest, _, new_cells = load_run(recovery)
    protocol = read(recovery / "protocol/admission-recovery.json")
    if (
        first_ledger["state"] != "execution_finished"
        or protocol["first_freeze_sha256"] != first_ledger["freeze_sha256"]
        or protocol["first_terminal_ledger_sha256"]
        != sha(first / "experiment-completion-ledger.json")
    ):
        raise ValueError("The recovery does not match the terminal first-pass ledger.")
    if any(
        row["phase"] != "dev-baseline" and row["state"] != "not_executed"
        for row in first_cells.values()
    ):
        raise ValueError("The admission correction must precede candidate execution.")
    for field in (
        "cells",
        "parents",
        "model",
        "resources",
        "original_experiment_freeze",
        "review_context_digest",
        "selection",
    ):
        if first_manifest[field] != new_manifest[field]:
            raise ValueError(f"Recovery changed the frozen study field {field}.")
    for path in (
        "protocol/common-authority.json",
        "protocol/formula-authority.json",
        "protocol/reviewer-context.json",
        "restricted/development-cases.json",
        *(parent["path"] for parent in first_manifest["parents"].values()),
    ):
        if first_manifest["file_digests"][path] != new_manifest["file_digests"][path]:
            raise ValueError("Recovery changed the frozen scientific inputs.")
    if protocol["model_proposals_authorized"] != 0:
        raise ValueError(
            "No additional model proposals are authorized by admission recovery."
        )
    for path, expected in protocol["reused_receipts"].items():
        if (
            sha(inside(first, path)) != expected
            or sha(inside(recovery, path)) != expected
        ):
            raise ValueError(
                "A reused receipt differs from its pinned first-pass bytes."
            )
    for key, previous in first_cells.items():
        if (
            previous["phase"] == "dev-baseline"
            and new_cells[key]["state"] in TERMINAL
            and new_cells[key] != previous
        ):
            raise ValueError(
                "The recovered baseline differs from its terminal first-pass receipt."
            )

    trials = []
    for arm, trial in protocol["trials"].items():
        for path, expected in trial["files"].items():
            if sha(inside(first, path)) != expected:
                raise ValueError(
                    "An original archived proposal differs from the recovery freeze."
                )
        record = read(inside(first, trial["history"]))
        if record["iteration"] != trial["iteration"]:
            raise ValueError(
                "Recovered proposal was linked to the wrong first-pass round."
            )
        source_root = Path(trial["history"]).parent / "proposals"
        for attempt in record["mutation_attempts"]:
            request_path = source_root / f"{attempt['request_id']}.request.json"
            response_path = request_path.with_name(
                request_path.name.replace(".request.json", ".result.json")
            )
            if (
                not {request_path.as_posix(), response_path.as_posix()}
                <= trial["files"].keys()
            ):
                raise ValueError(
                    "The request and response used in the recovery must be pinned."
                )
            model = read(inside(first, response_path))
            if (
                model["status"] != "succeeded"
                or model["backend_name"] != "codex-cli"
                or model["usage"] is None
                or model["structured_output"] != attempt["proposal"]
            ):
                raise ValueError(
                    "A recovery attempt does not match its actual model result."
                )
        repair = next(
            attempt for attempt in record["mutation_attempts"] if attempt["repair"]
        )
        trials.append(
            {
                "arm": arm,
                "round": trial["iteration"],
                "original_repair": repair,
                "original_decision": record["decision"],
                "history": trial["history"],
            }
        )
    return trials, len(protocol["reused_receipts"])


def combine_usage(first, first_entries, recovered):
    # Production and model evidence is copied into each recovery, while confirmation replays
    # are newly executed. Only the contractually carried folders alias the first-pass work.
    entries = [{**row, "archive": "first_pass"} for row in first_entries]
    known = {row["request"]: row for row in first_entries}
    dispatches = [
        read(path)
        for path in sorted((first / "restricted/cells").rglob("dispatch.json"))
    ]
    copy_prefixes = (
        "restricted/cells/dev-baseline/",
        "restricted/evaluator-only/development/reconstructions/",
        "restricted/evaluator-only/development/judgments/dev-baseline/",
    )
    deduplicated = Counter()
    for label, archive, rows in recovered:
        for row in rows:
            request = row["request"]
            if row["stage"] == "mutation_proposal":
                raise ValueError(
                    "The admission recovery contains an unauthorized new model proposal."
                )
            if request.startswith(copy_prefixes):
                original = known.get(request)
                if original is None or row != original:
                    raise ValueError(
                        "A carried model call differs from the first-pass usage receipt."
                    )
                for relative in (request, row["result"]):
                    if relative and sha(inside(first, relative)) != sha(
                        inside(archive, relative)
                    ):
                        raise ValueError("A carried model receipt changed.")
                deduplicated[row["stage"]] += 1
            else:
                entries.append({**row, "archive": label})
        for path in sorted((archive / "restricted/cells").rglob("dispatch.json")):
            relative = path.relative_to(archive).as_posix()
            if relative.startswith(copy_prefixes):
                if sha(inside(first, relative)) != sha(path):
                    raise ValueError("A carried scientific dispatch receipt changed.")
                deduplicated["baseline_dispatches"] += 1
            else:
                dispatches.append(read(path))
    return entries, dispatches, dict(sorted(deduplicated.items()))


def recovered_trial(archive, data, trial, private_cells):
    from hikari.adaptation.scientific_mutation import scientific_configuration_digest
    from hikari.projects.loader import package_digest
    from hikari.projects.models import ProjectPackage

    arm, number = trial["arm"], trial["round"]
    stage = f"mutation-{number:02}"
    label = ARM_LABELS[arm]
    arm_root = archive / "restricted/search" / arm
    evaluation_file = arm_root / stage / "evaluation.json"
    preflight = optional(arm_root / stage / "preflight-2.json")
    baseline = optional(arm_root / "dev-baseline/evaluation.json")
    evaluation = optional(evaluation_file)
    history = optional(arm_root / "history.json")
    archived = next(
        (
            row
            for row in (history or {}).get("iterations", [])
            if row["iteration"] == number
        ),
        None,
    )
    role = data["supervision"][label]
    original = trial["original_repair"]
    private = {
        "first_pass_round": number,
        "first_pass_iteration_path": trial["history"],
        "original_typed_repair": original,
        "recovered_history": archived,
    }
    if archived:
        attempts = archived["mutation_attempts"]
        if len(attempts) != 1 or not attempts[0]["repair"]:
            raise ValueError(
                "Recovered history does not preserve the single actual repair."
            )
        recovered = attempts[0]
        if (
            recovered["request_id"] != original["request_id"]
            or recovered["proposal"] != original["proposal"]
        ):
            raise ValueError(
                "The recovery used a different proposal than the archived actual model response."
            )
        if history["reasoning_calls_used"] != 0:
            raise ValueError(
                "Admission revalidation cannot consume a new proposal call."
            )
    phase_cells = [
        row for row in private_cells if row["arm"] == arm and row["phase"] == stage
    ]
    preflight_passed = bool(
        preflight
        and preflight["compilations"].keys() == {row["task_id"] for row in phase_cells}
        and all(
            row["report"]["executable"] for row in preflight["compilations"].values()
        )
    )
    if archived and not preflight_passed:
        raise ValueError(
            "The revalidated candidate has no successful original-roster compilation receipt."
        )
    parts = [row for row in role["iterations"] if row["round"] == number]
    attempts = parts[0]["attempts"] if parts else []
    if preflight_passed:
        package = ProjectPackage.model_validate(preflight["candidate"])
        digest = scientific_configuration_digest(package)
        private["scientific_configuration_digest"] = digest
        if archived:
            receipt = archived["mutation_attempts"][0]["receipt"]
            if (
                archived["candidate_digest"] != package_digest(package)
                or receipt["scientific_configuration_digest"] != digest
                or archived["candidate_evaluation"] != evaluation
                or archived["parent_evaluation"] != baseline
            ):
                raise ValueError(
                    "Recovered mutation, preflight and scientific receipts do not describe the same candidate."
                )
        if not attempts:
            before = read(arm_root / "dev-baseline/package.json")
            after = preflight["candidate"]
            attempts = [
                {
                    "attempt": 2,
                    "repair": True,
                    "status": "compiled",
                    "provider_returned_proposal": False,
                    "applied": True,
                    "preflight_archived": True,
                    "compiled_all_development_tasks": True,
                    "operation_kind": original["proposal"]["operation"]["kind"],
                    "scientific_components": sorted(
                        {
                            role
                            for field, role in COMPONENTS.items()
                            if before.get(field) != after.get(field)
                        }
                    ),
                }
            ]
    record = {
        "round": number,
        "decision": archived["decision"] if archived else "pending",
        "first_pass_decision": trial["original_decision"],
        "admission": "revalidated"
        if archived
        else ("compiled_pending_evaluation" if preflight_passed else "pending"),
        "candidate_result": public_score(evaluation),
        "versus_parent": comparison(baseline, evaluation),
        "compiled_all_development_tasks": preflight_passed,
        "empirical_capture": any(row["captured"] for row in phase_cells),
        "attempts": attempts,
        "confirmation": role["confirmation"],
    }
    return (
        record,
        private,
        baseline,
        evaluation,
        (history or {}).get("scientific_contract"),
        phase_cells,
    )


def adjudicate_recoveries(first_role, rows):
    """Use the actual frozen scientific comparator for matched siblings of the same parent."""
    from hikari.adaptation.scientific_refinement import (
        ScientificOutcomeVector,
        ScientificRefinementContract,
    )

    selected, winner, pending = None, None, False
    decisions = []
    for row, baseline, candidate, contract_data in sorted(
        rows, key=lambda item: item[0]["round"]
    ):
        if row["decision"] == "pending":
            pending = True
            decisions.append({"round": row["round"], "decision": "pending"})
            continue
        if selected is None:
            selected = baseline
        if not comparison(selected, candidate)["fully_matched"]:
            decisions.append(
                {"round": row["round"], "decision": "unavailable_in_matched_comparison"}
            )
            continue
        contract = ScientificRefinementContract.model_validate(contract_data)
        before = ScientificOutcomeVector.model_validate(outcomes(selected))
        after = ScientificOutcomeVector.model_validate(outcomes(candidate))
        state, reason = contract.assess(before, after)
        decisions.append({"round": row["round"], "decision": state, "reason": reason})
        if state == "accepted":
            selected, winner = candidate, row["round"]
    status = (
        "provisional_pending_recovery"
        if pending
        else ("assessed" if rows else "no_recovered_trial")
    )
    return {
        "status": status,
        "selected_round": winner,
        "selection_basis": "Original proposal order, shared frozen parent and complete matched scientific review.",
        "decisions": decisions,
        "selected": public_score(selected) if selected else first_role["baseline"],
    }


def combined_snapshot(first, recoveries, audit_path):
    original, original_private, first_cells, first_usage, first_curves = snapshot(
        first, audit_path
    )
    copies, trial_results, private_trials, resource_parts = [], [], [], []
    trial_slots, confirmations = {}, defaultdict(list)
    baseline_copies_checked = {}
    scientific_digests = set()
    selection = defaultdict(list)
    for archive in recoveries:
        archived_trials, reused = verify_recovery(first, archive)
        recovered, restricted, cells, usage, _ = snapshot(archive, audit_path)
        label = "recovery_" + "_".join(str(trial["round"]) for trial in archived_trials)
        copies.append(
            {
                "label": label,
                "execution_state": recovered["execution_state"],
                "frozen_protocol_sha256": recovered["frozen_protocol_sha256"],
                "implementation_commit": recovered["implementation_commit"],
                "reused_receipt_fingerprints_verified": reused,
                "primary_cells_by_phase": recovered["primary_cells_by_phase"],
            }
        )
        resource_parts.append((label, archive, usage))
        for trial in archived_trials:
            arm, number = trial["arm"], trial["round"]
            row, private, baseline, candidate, contract, phase_cells = recovered_trial(
                archive, recovered, trial, cells
            )
            if (arm, number) in trial_slots:
                raise ValueError(
                    "Two recovery archives claim the same original proposal round."
                )
            fingerprint = private.get("scientific_configuration_digest")
            if fingerprint:
                if fingerprint in scientific_digests:
                    raise ValueError(
                        "Recovery would count the same scientific configuration twice."
                    )
                scientific_digests.add(fingerprint)
            trial_slots[(arm, number)] = phase_cells
            supervision = ARM_LABELS[arm]
            if (
                baseline
                and public_score(baseline)
                != original["supervision"][supervision]["baseline"]
            ):
                raise ValueError(
                    "Reused baseline scientific outcomes changed in recovery."
                )
            baseline_copies_checked[supervision] = baseline_copies_checked.get(
                supervision, 0
            ) + bool(baseline)
            for phase in ("confirm-parent", "confirm-selected"):
                expected = [
                    item
                    for item in cells
                    if item["arm"] == arm and item["phase"] == phase
                ]
                confirmations[phase].extend(
                    {**item, "archive": label} for item in expected
                )
            trial_results.append({"supervision": supervision, "archive": label, **row})
            private_trials.append(
                {
                    "archive": label,
                    "path": str(archive),
                    **private,
                    "restricted_trajectory": restricted[arm],
                }
            )
            selection[supervision].append((row, baseline, candidate, contract))
    trial_results.sort(key=lambda row: (row["round"], row["supervision"]))
    combined_cells = []
    for row in first_cells:
        if row["phase"].startswith("mutation-"):
            round_number = int(row["phase"].split("-")[-1])
            replacement = next(
                (
                    item
                    for item in trial_slots.get((row["arm"], round_number), ())
                    if item["task_id"] == row["task_id"]
                ),
                None,
            )
            combined_cells.append(replacement or row)
        elif row["phase"] == "dev-baseline":
            combined_cells.append(row)
    for phase in ("confirm-parent", "confirm-selected"):
        first_phase = [row for row in first_cells if row["phase"] == phase]
        scheduled = len(first_phase)
        if len(confirmations[phase]) > scheduled:
            raise ValueError(
                "Recovery confirmation replays exceed the frozen slot budget."
            )
        # Downstream outputs compare each real replay to its own parent. The unmatched balance
        # is the original unspent capacity, whose arms are not re-assigned here.
        combined_cells.extend(confirmations[phase])
        combined_cells.extend(
            {**item, "archive": "original_unspent_capacity"}
            for item in first_phase[: scheduled - len(confirmations[phase])]
        )
    if len(combined_cells) != len(first_cells):
        raise ValueError("Combined primary dispatch slots exceed the original design.")
    entries, dispatches, deduplicated = combine_usage(
        first, first_usage, resource_parts
    )
    budget = original["operational_resources"]["frozen_authorization"]
    if (
        len(dispatches) > budget["maximum_total_scientific_dispatches"]
        or len(entries) > budget["maximum_total_reasoning_dispatches"]
    ):
        raise ValueError(
            "Combined archived dispatch counts exceed the original design."
        )

    arms, curves = {}, list(first_curves)
    for supervision, prior in original["supervision"].items():
        candidates = selection.get(supervision, [])
        selected = adjudicate_recoveries(prior, candidates)
        selected_round = selected["selected_round"]
        by_round = {row["round"]: row for row, _, _, _ in candidates}
        combined_rounds = [
            {**step, **by_round.get(step["round"], {})} for step in prior["iterations"]
        ]
        chosen = by_round.get(selected_round)
        arms[supervision] = {
            **prior,
            "iterations": combined_rounds,
            "selected": selected["selected"],
            "selection": selected,
            "confirmation": chosen["confirmation"] if chosen else prior["confirmation"],
        }
        for row, _, _, _ in candidates:
            for name, score in (
                ("candidate", row["candidate_result"]),
                ("confirm-parent", row["confirmation"]["parent"]),
                ("confirm-selected", row["confirmation"]["selected"]),
            ):
                curves.append(
                    {
                        "supervision": supervision,
                        "checkpoint": f"recovery-round-{row['round']:02}-{name}",
                        "candidate_decision": row["decision"],
                        **score,
                    }
                )

    statuses = [copy["execution_state"] for copy in copies]
    merged_state = (
        "execution_finished"
        if all(state == "execution_finished" for state in statuses)
        else (
            "running"
            if any(state in {"running", "frozen_without_ledger"} for state in statuses)
            else "deferred"
        )
    )
    proposals = dict(original["proposals"])
    revalidated = sum(
        row["admission"] in {"revalidated", "compiled_pending_evaluation"}
        for row in trial_results
    )
    compiled = sum(row["compiled_all_development_tasks"] for row in trial_results)
    proposals.update(
        {
            "first_pass_typed_applications": proposals[
                "typed_and_authority_preserving_applications"
            ],
            "unchanged_archived_repairs_revalidated": revalidated,
            "recovery_model_proposals": 0,
            "typed_and_authority_preserving_applications": proposals[
                "typed_and_authority_preserving_applications"
            ]
            + revalidated,
            "compiled_on_all_frozen_development_cases": proposals[
                "compiled_on_all_frozen_development_cases"
            ]
            + compiled,
            "preflight_attempts_with_archived_compilation": proposals[
                "preflight_attempts_with_archived_compilation"
            ]
            + compiled,
            "candidate_slots_with_actual_scientific_capture": sum(
                row["empirical_capture"] for row in trial_results
            ),
            "candidate_slots_with_archived_end_to_end_evaluation": sum(
                row["candidate_result"]["available"] for row in trial_results
            ),
            "candidate_slots_with_fully_matched_scientific_review": sum(
                row["versus_parent"]["fully_matched"] for row in trial_results
            ),
            "selection_decisions": dict(
                Counter(
                    row["decision"]
                    for arm in arms.values()
                    for row in arm["iterations"]
                )
            ),
            "changed_scientific_components": dict(
                Counter(
                    group
                    for row in trial_results
                    for attempt in row["attempts"]
                    for group in attempt["scientific_components"]
                )
            ),
            "operations_for_typed_applications": dict(
                Counter(
                    attempt["operation_kind"]
                    for row in trial_results
                    for attempt in row["attempts"]
                    if attempt["applied"]
                )
            ),
        }
    )
    resources = resource_summary(entries, dispatches, combined_cells, budget)
    resources["copied_usage_or_dispatch_receipts_excluded"] = deduplicated
    result = {
        **original,
        "execution_state": merged_state,
        "supervision": arms,
        "operational_resources": resources,
        "proposals": proposals,
        "primary_cells_by_phase": phase_summary(combined_cells),
        "admission_recovery": {
            "change": "Restore the unique omitted feedback reference for the same originally proposed operation and target.",
            "first_pass_aggregate": {
                "execution_state": original["execution_state"],
                "frozen_protocol_sha256": original["frozen_protocol_sha256"],
                "implementation_commit": original["implementation_commit"],
                "proposals": original["proposals"],
                "primary_cells_by_phase": original["primary_cells_by_phase"],
            },
            "recovery_archives": copies,
            "trials": trial_results,
            "baseline_copies_checked_by_supervision": baseline_copies_checked,
            "interpretation": (
                "Recovery revalidated actual archived proposals before observing their outcomes. "
                "No new mutation reasoning was performed. Confirmation replays are new dispatches. "
                "Original proposal failures and terminal statuses remain in the first-pass archive."
            ),
        },
    }
    result["scientific_findings"] = summarize_science(result)
    combined_private = {
        "first_pass": original_private,
        "admission_trials": private_trials,
    }
    return result, combined_private, combined_cells, entries, curves


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument(
        "--forensic-audit",
        type=Path,
        help="Publication-safe Experiment 003 trace audit.",
    )
    parser.add_argument(
        "--recovery",
        type=Path,
        action="append",
        default=[],
        help="Combine unchanged archived proposals revalidated in this archive; repeat as needed.",
    )
    args = parser.parse_args()
    archive = args.archive.resolve(strict=True)
    audit_path = args.forensic_audit
    if audit_path is None:
        candidates = (
            Path(__file__).with_name("experiment-003-trace-audit.json"),
            archive / "publication-materials/experiment-003-trace-audit.json",
        )
        audit_path = next((path for path in candidates if path.is_file()), None)
    if args.recovery:
        recovering = [item.resolve(strict=True) for item in args.recovery]
        if archive in recovering or len(recovering) != len(set(recovering)):
            raise ValueError("Combined reporting requires distinct preserved archives.")
        outcome, trajectory, cells, receipts, curve = combined_snapshot(
            archive, recovering, audit_path
        )
        publication = archive / "combined-admission-report/publication"
        restricted = archive / "restricted/combined-admission-analysis"
    else:
        outcome, trajectory, cells, receipts, curve = snapshot(archive, audit_path)
        publication = archive / "publication"
        restricted = archive / "restricted/pilot-analysis"
    write_json(publication / "experiment-004-outcome.json", outcome)
    write(publication / "final-assessment.md", assessment(outcome))
    write_json(
        publication / "operational-metrics.json", outcome["operational_resources"]
    )
    write_json(restricted / "trajectory-and-diff-index.json", trajectory)
    write_json(restricted / "cell-receipt-index.json", cells)
    write_json(restricted / "reasoning-receipt-index.json", receipts)
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(
        stream,
        ("supervision", "checkpoint", "candidate_decision", "available", *COUNTERS),
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(curve)
    write(publication / "development-learning-curve.csv", stream.getvalue())
    print(
        f"{outcome['execution_state']}: {publication} (private receipt indexes in {restricted})"
    )


if __name__ == "__main__":
    main()

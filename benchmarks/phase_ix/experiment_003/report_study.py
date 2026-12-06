"""Summarize recorded Experiment 003 receipts and seal a separate blinded holdout handoff."""

from __future__ import annotations

import argparse
import csv
import hashlib
import hmac
import itertools
import json
import os
import re
import secrets
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

TERMINAL = {"completed", "failed", "not_executed", "structurally_unavailable"}
TREATMENTS = {
    "t1": ("objective_only", "initialization"),
    "t2": ("historical_products", "initialization"),
    "t3": ("objective_only", "evaluation_driven"),
    "t4": ("historical_products", "evaluation_driven"),
}
COMPONENTS = {
    "goal": {
        "objective",
        "inputs",
        "outputs",
        "output_contract",
        "output_fields",
        "output_schema",
        "coverage_objective",
    },
    "workflow": {
        "workflow",
        "workflows",
        "workflow_plan",
        "capabilities",
        "required_capabilities",
        "tool_requirements",
        "capability_gaps",
    },
    "knowledge": {
        "knowledge_rules",
        "domain_knowledge",
        "task_scope",
        "task_profile",
        "ontology",
        "project_invariants",
        "conditional_requirements",
        "task_variables",
        "unresolved",
    },
    "rules": {
        "rules",
        "induced_rules",
        "induced_scientific_rules",
        "declarative_rules",
        "scientific_formulas",
        "formula_bindings",
    },
    "policy": {
        "agent_policy",
        "agents",
        "discovery_policy",
        "collection_policy",
        "execution_policy",
        "regional_discovery_policy",
        "language_policy",
        "location_resolution_policy",
        "search_probe_policy",
    },
    "validation": {
        "validation",
        "validation_policy",
        "validation_rules",
        "validator",
        "quality_policy",
    },
}
TRACE_FIELDS = (
    "value",
    "unit",
    "entity",
    "time",
    "geography",
    "scope",
    "qualifier",
    "qualifier_role",
    "temporal_context",
    "scientific_context",
    "requirement_id",
)


def read(path):
    return json.loads(path.read_bytes())


def optional(path):
    return read(path) if path.is_file() else None


def canonical(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def within(archive, relative):
    path = (archive / relative).resolve()
    if Path(relative).is_absolute() or not path.is_relative_to(archive):
        raise ValueError(f"Archive-relative path required: {relative}")
    return path


def atomic(path, content, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content.encode("utf-8"))
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def write(path, payload):
    atomic(
        path, json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    )


def jsonl(path, rows):
    atomic(
        path,
        "".join(
            json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows
        ),
    )


def csv_file(path, rows, columns):
    import io

    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    atomic(path, stream.getvalue())


def sealed(value, expected=None):
    unsigned = {key: item for key, item in value.items() if key != "digest"}
    observed = canonical(unsigned)
    if value.get("digest") != observed or expected is not None and expected != observed:
        raise ValueError(
            "An internal scientific review seal does not match its receipt."
        )
    return value


def load_archive(archive):
    freeze_path = archive / "protocol/frozen-manifest.json"
    ledger_path = archive / "experiment-completion-ledger.json"
    freeze = optional(freeze_path)
    ledger = optional(ledger_path)
    if ledger and not freeze:
        raise ValueError("The execution ledger has no frozen protocol.")
    if ledger and ledger.get("freeze_sha256") != digest(freeze_path):
        raise ValueError("The execution ledger belongs to a different frozen protocol.")
    if freeze:
        for relative, expected in freeze["file_digests"].items():
            if digest(within(archive, relative)) != expected:
                raise ValueError(f"Frozen input fingerprint changed at {relative}.")
        for key, row in (ledger or {}).get("cells", {}).items():
            expected = freeze["cells"].get(key)
            if not expected or any(
                row.get(k) != expected.get(k) for k in ("phase", "arm", "task_id")
            ):
                raise ValueError(
                    "The execution ledger has a cell outside the frozen schedule."
                )
    cells = {
        key: (ledger or {}).get("cells", {}).get(key, value)
        for key, value in (freeze or {}).get("cells", {}).items()
    }
    return freeze, ledger, cells


def scientific_record_key(claim):
    finding = claim["independent_reconstruction"]
    scope = tuple(
        " ".join((finding.get(field) or "").casefold().split())
        for field in ("entity", "time", "geography", "scope")
    )
    return (
        (claim.get("requirement_id"), *scope)
        if finding.get("entity")
        else (claim.get("requirement_id"), "unknown-entity")
    )


def read_cell_reviews(archive, cells):
    metrics = []
    for key, cell in cells.items():
        judgment = None
        if cell.get("judgment"):
            judgment = sealed(
                read(within(archive, cell["judgment"])), cell.get("judgment_digest")
            )
            if judgment["task_id"] != cell["task_id"]:
                raise ValueError(f"Review task mismatch at {key}.")
        complete = judgment is not None and judgment["state"] == "completed"
        disposition = judgment["task_attainment"] if complete else None
        claims = judgment.get("claims", []) if complete else []
        abstentions = judgment.get("abstentions", []) if complete else []
        matched = {
            scientific_record_key(item)
            for item in claims
            if item.get("independent_reconstruction")
            and item["scientific_correspondence"] in ("match", "qualified_match")
            and item["measurement_correctness"] == "correct"
            and item["evidence_support"] == "supported"
            and item["derivation_validity"] in ("verified", "not_applicable")
            and not item["adjudication_required"]
        }
        metrics.append(
            {
                "cell_id": key,
                "phase": cell["phase"],
                "arm": cell["arm"],
                "task_id": cell["task_id"],
                "state": cell["state"],
                "review_state": judgment["state"]
                if judgment
                else cell.get("review_state"),
                "task_attainment": disposition,
                "package_digest": cell.get("package_digest"),
                "shared_receipt": cell.get("shared_observed_receipt_from"),
                "runtime_reasoning_calls": cell.get("runtime_reasoning_calls"),
                "new_runtime_reasoning_calls": (
                    0
                    if cell.get("shared_observed_receipt_from")
                    else cell.get("runtime_reasoning_calls")
                ),
                "submitted_claims": cell.get("claim_count"),
                "submitted_abstentions": cell.get("abstention_count"),
                "judged_claims": len(claims) if complete else None,
                "source_supported_unique_matches": len(matched) if complete else None,
                "unsupported_claims": sum(
                    c["evidence_support"] == "unsupported" for c in claims
                )
                if complete
                else None,
                "matched_claims": sum(
                    c["scientific_correspondence"] in ("match", "qualified_match")
                    for c in claims
                )
                if complete
                else None,
                "rejected_claims": sum(
                    c["scientific_correspondence"] == "mismatch" for c in claims
                )
                if complete
                else None,
                "unverified_claims": sum(
                    c["scientific_correspondence"] == "unknown" for c in claims
                )
                if complete
                else None,
                "source_supported_claims": sum(
                    c["evidence_support"] == "supported" for c in claims
                )
                if complete
                else None,
                "verified_derivations": sum(
                    c["derivation_validity"] == "verified" for c in claims
                )
                if complete
                else None,
                "incorrect_derivations": sum(
                    c["derivation_validity"] == "incorrect" for c in claims
                )
                if complete
                else None,
                "unresolved_abstentions": sum(
                    a["disposition"] == "unresolved" for a in abstentions
                )
                if complete
                else None,
                **{
                    f"{field}_{alignment}": sum(
                        c.get("alignments", {}).get(field) == alignment for c in claims
                    )
                    if complete
                    else None
                    for field in ("entity", "time", "geography", "scope", "evidence")
                    for alignment in ("match", "mismatch", "unknown")
                },
                "incorrect_measurements": sum(
                    c["measurement_correctness"] == "incorrect" for c in claims
                )
                if complete
                else None,
                "qualified_claim_matches": sum(
                    c["scientific_correspondence"] == "qualified_match" for c in claims
                )
                if complete
                else None,
                "partial_claim_matches": sum(
                    c["scientific_correspondence"] == "partial" for c in claims
                )
                if complete
                else None,
                "claims_requiring_human_adjudication": sum(
                    c["adjudication_required"] for c in claims
                )
                if complete
                else None,
                "judged_abstentions": len(abstentions) if complete else None,
                "appropriate_abstentions": sum(
                    a["disposition"] == "appropriate" for a in abstentions
                )
                if complete
                else None,
                "inappropriate_abstentions": sum(
                    a["disposition"] in {"unnecessary", "inadequate", "contradictory"}
                    for a in abstentions
                )
                if complete
                else None,
            }
        )
    return metrics


def measured_sum(rows, field):
    known = [row[field] for row in rows if row.get(field) is not None]
    return {
        "reported_sum": sum(known) if known else None,
        "known_rows": len(known),
        "total_rows": len(rows),
    }


def run_summary(rows):
    fields = (
        "submitted_claims",
        "submitted_abstentions",
        "judged_claims",
        "source_supported_unique_matches",
        "unsupported_claims",
        "incorrect_measurements",
        "qualified_claim_matches",
        "partial_claim_matches",
        "claims_requiring_human_adjudication",
        "judged_abstentions",
        "appropriate_abstentions",
        "inappropriate_abstentions",
        "unresolved_abstentions",
        "new_runtime_reasoning_calls",
        "matched_claims",
        "rejected_claims",
        "unverified_claims",
        "source_supported_claims",
        "verified_derivations",
        "incorrect_derivations",
    ) + tuple(
        f"{field}_{alignment}"
        for field in ("entity", "time", "geography", "scope", "evidence")
        for alignment in ("match", "mismatch", "unknown")
    )
    return {
        "scheduled": len(rows),
        "operational_states": dict(Counter(row["state"] for row in rows)),
        "shared_observed_receipts": sum(
            row["shared_receipt"] is not None for row in rows
        ),
        "independent_ai_states": dict(
            Counter(row["review_state"] or "unavailable" for row in rows)
        ),
        "independent_ai_task_attainment": dict(
            Counter(row["task_attainment"] or "unavailable" for row in rows)
        ),
        "metrics": {field: measured_sum(rows, field) for field in fields},
    }


def outcome_vector(value):
    return ((value or {}).get("scientific") or {}).get("outcomes") or {}


def package_delta(before, after):
    if before is None or after is None:
        return None
    mechanical = {
        "package_id",
        "parent_package_id",
        "base_package_id",
        "revision_id",
        "version",
        "created_at",
        "updated_at",
        "metadata",
        "provenance",
        "adaptation_provenance",
        "package_version",
        "project_id",
        "name",
        "demonstration_ids",
        "knowledge_ledger_refs",
    }
    changed = sorted(
        key
        for key in (set(before) | set(after)) - mechanical
        if before.get(key) != after.get(key)
    )
    components = {
        group: sorted(set(changed) & fields) for group, fields in COMPONENTS.items()
    }
    other = sorted(set(changed) - set().union(*COMPONENTS.values()))
    if other:
        components["other_scientific_fields"] = other
    return {group: fields for group, fields in components.items() if fields}


def package_structure(package):
    if package is None:
        return None
    fields = (
        "agents",
        "required_capabilities",
        "knowledge_rules",
        "conditional_requirements",
        "task_variables",
        "declarative_rules",
        "induced_scientific_rules",
        "scientific_formulas",
        "formula_bindings",
    )
    counts = {key: len(package.get(key) or []) for key in fields}
    steps = (package.get("workflow") or {}).get("operations")
    counts["workflow_operations"] = (
        len(steps) if isinstance(steps, (list, dict)) else None
    )
    return counts


def read_learning(archive, freeze, ledger):
    configurations, curves = [], []
    for key in (freeze or {}).get("initialization_keys", []):
        initial = (ledger or {}).get("initializations", {}).get(key, {})
        selected = (ledger or {}).get("refinements", {}).get(key, {})
        folder = archive / "restricted/refinements" / key
        samples = []
        for path in sorted(
            (archive / "restricted/inductions" / key).glob("attempt-*/summary.json")
        ):
            sample = read(path)
            samples.append(
                {
                    name: sample.get(name)
                    for name in (
                        "actual_reasoning_calls",
                        "compilation_executable",
                        "model_result_state",
                        "actual_exposure",
                    )
                }
            )
        packages = {}
        for name, row, ref, checksum in (
            ("initial", initial, "candidate", "sha256"),
            ("retained", selected, "selected", "selected_sha256"),
        ):
            if row.get(ref):
                package_path = within(archive, row[ref])
                if digest(package_path) != row.get(checksum):
                    raise ValueError(
                        f"Saved {name} package fingerprint changed at {key}."
                    )
                packages[name] = read(package_path)
        history = optional(folder / "history.json") or {}
        baseline_receipt = optional(folder / "dev-baseline-evaluation.json") or {}
        baseline = outcome_vector(baseline_receipt)
        supplied_feedback = {
            item["feedback_id"]: item
            for item in (baseline_receipt.get("scientific") or {}).get("feedback", ())
        }
        observations = [("initial", 0, None, baseline, 0)]
        feedback_links = []
        for index, step in enumerate(history.get("iterations", ()), 1):
            candidate = outcome_vector(step.get("candidate_evaluation"))
            observations.append(
                ("candidate", index, step["decision"], candidate, index)
            )
            feedback_links.append(
                {
                    "round": index,
                    "decision": step["decision"],
                    "decision_rationale": step.get("decision_rationale"),
                    "addressed_failure_ids": step.get("addressed_failure_ids", []),
                    "proposal": step.get("proposal_rationale"),
                    "linked_development_feedback": [
                        supplied_feedback[reference]
                        for reference in step.get("addressed_failure_ids", ())
                        if reference in supplied_feedback
                    ],
                    "changed_components": step.get("changed_components", []),
                    "configuration_delta": package_delta(
                        packages.get("initial"), step.get("proposed_package")
                    ),
                    "parent_digest": step.get("parent_digest"),
                    "candidate_digest": step.get("candidate_digest"),
                }
            )
        if history:
            observations.append(
                (
                    "retained",
                    len(feedback_links),
                    None,
                    outcome_vector(history.get("selected_evaluation")),
                    history["reasoning_calls_used"],
                )
            )
        treatment = key.split("-")[0]
        for stage, iteration, decision, score, proposal_calls in observations:
            curves.append(
                {
                    "initialization": key,
                    "historical_supervision": TREATMENTS[treatment][0],
                    "stage": stage,
                    "round": iteration,
                    "decision": decision,
                    "revision_proposer_calls_cumulative": proposal_calls,
                    "prespecified_scientific_threshold": None,
                    **score,
                }
            )
        configurations.append(
            {
                "initialization": key,
                "historical_supervision": TREATMENTS[treatment][0],
                "initialization_state": initial.get("state", "scheduled"),
                "refinement_state": selected.get("state", "scheduled"),
                "attempts": samples,
                "refinement_iterations": feedback_links,
                "initial_package": initial.get("candidate"),
                "retained_package": selected.get("selected"),
                "initial_package_sha256": initial.get("sha256"),
                "retained_package_sha256": selected.get("selected_sha256"),
                "full_revision_history": str(
                    (folder / "history.json").relative_to(archive)
                )
                if history
                else None,
                "initial_package_digest": history.get("initial_digest"),
                "retained_package_digest": history.get("selected_digest"),
                "retained_scientific_delta": package_delta(
                    packages.get("initial"), packages.get("retained")
                ),
                "initial_scientific_structure": package_structure(
                    packages.get("initial")
                ),
                "retained_scientific_structure": package_structure(
                    packages.get("retained")
                ),
                "revision_proposer_calls": history.get("reasoning_calls_used"),
                "refinement_candidates_evaluated": selected.get("candidate_evaluated"),
            }
        )
    return configurations, curves


def resources_report(archive, budget, metrics):
    private = archive / "restricted"
    records = []
    for folder in ("cells", "evaluator-only", "inductions", "refinements"):
        for request in sorted((private / folder).rglob("*.json")):
            if request.name.endswith(".request.json"):
                response = request.with_name(
                    request.name.removesuffix(".request.json") + ".result.json"
                )
            elif request.name == "reasoning-request.json":
                response = request.with_name("reasoning-result.json")
            else:
                continue
            relative = request.relative_to(private)
            stage = {
                "cells": "scientific_execution",
                "inductions": "initialization",
                "refinements": "scientific_revision",
                "evaluator-only": "independent_review",
            }[folder]
            if folder == "evaluator-only":
                prefixes = (
                    ("reconstruct-", "source_first_reconstruction"),
                    ("judge-", "scientific_judgment"),
                    ("diagnose-", "qualitative_diagnosis"),
                )
                stage = next(
                    (
                        stage
                        for prefix, stage in prefixes
                        if request.name.startswith(prefix)
                    ),
                    stage,
                )
            result = optional(response)
            payload = (result or {}).get("result", result) or {}
            usage = payload.get("usage") or {}
            records.append(
                {
                    "stage": stage,
                    "receipt_path": str(relative),
                    "persisted_result": result is not None,
                    "status": payload.get("status"),
                    **{
                        field: usage.get(field)
                        for field in (
                            "input_tokens",
                            "cached_input_tokens",
                            "output_tokens",
                            "reasoning_calls",
                        )
                    },
                }
            )
    fields = ("input_tokens", "output_tokens", "cached_input_tokens", "reasoning_calls")
    reported_tokens = sum(
        (row["input_tokens"] or 0) + (row["output_tokens"] or 0) for row in records
    )

    def by_usage(rows):
        return {
            "request_receipts": len(rows),
            "result_receipts": sum(row["persisted_result"] for row in rows),
            "requests_without_result": sum(not row["persisted_result"] for row in rows),
            **{field: measured_sum(rows, field) for field in fields},
        }

    groups = defaultdict(list)
    for record in records:
        groups[record["stage"]].append(record)
    durations = []
    for path in sorted((private / "cells").rglob("dispatch.json")):
        receipt = read(path)
        durations.append(
            {
                "wall_seconds": receipt.get(
                    "wall_seconds", receipt.get("elapsed_seconds")
                )
            }
        )
    return {
        "authorized_budget": budget,
        "primary": by_usage(records),
        "by_stage": {stage: by_usage(rows) for stage, rows in sorted(groups.items())},
        "known_input_plus_output_tokens": reported_tokens
        if any(
            row["input_tokens"] is not None or row["output_tokens"] is not None
            for row in records
        )
        else None,
        "runtime_calls_in_cell_ledger": measured_sum(
            metrics, "new_runtime_reasoning_calls"
        ),
        "shared_cell_receipts_counted_once_for_resources": sum(
            bool(row["shared_receipt"]) for row in metrics
        ),
        "execution_wall_seconds_summed_over_dispatch_receipts": measured_sum(
            durations, "wall_seconds"
        ),
        "network_acquisition_requests": {
            "authorized": budget.get("acquisition_requests"),
            "observed": None,
        },
        "monetary_cost": None,
        "human_intervention_minutes": None,
        "human_scientific_adjudication": None,
        "interpretation": [
            "A persisted request without a result may have reached the backend. Billing is unavailable for that attempt.",
            "A request is counted once, regardless of shared statistical cells or copied reconstruction seals.",
            "Token sums are lower bounds where usage is incomplete. Cached input is already included in input tokens.",
            "Calibration and runtime verification receipts predate the primary freeze and are excluded from primary resource totals.",
        ],
    }, records


def comparisons(metrics):
    holdout = {row["cell_id"]: row for row in metrics if row["phase"] == "holdout"}
    specifications = (
        ("refinement_objective_only", "t3", "t1"),
        ("refinement_historical_products", "t4", "t2"),
        ("historical_products_after_refinement", "t4", "t3"),
        ("historical_products_before_refinement", "t2", "t1"),
    )
    report = {}
    for name, later, earlier in specifications:
        pairs = [
            (
                candidate,
                holdout[
                    f"holdout/{earlier}-{candidate['arm'].split('-')[1]}/{candidate['task_id']}"
                ],
            )
            for candidate in holdout.values()
            if candidate["arm"].startswith(later + "-")
        ]
        paired = [
            (left, right)
            for left, right in pairs
            if left["review_state"] == right["review_state"] == "completed"
        ]
        changed = [
            (left, right)
            for left, right in paired
            if left["package_digest"]
            and right["package_digest"]
            and left["package_digest"] != right["package_digest"]
        ]
        attained = sum(
            (left["task_attainment"] == "attained")
            - (right["task_attainment"] == "attained")
            for left, right in paired
        )
        matches = sum(
            left["source_supported_unique_matches"]
            - right["source_supported_unique_matches"]
            for left, right in paired
        )
        report[name] = {
            "scheduled_task_replicate_blocks": len(pairs),
            "complete_review_pairs": len(paired),
            "distinct_configuration_review_pairs": len(changed),
            "attained_count_difference": attained if paired else None,
            "unique_supported_matches_count_difference": matches if paired else None,
            "mean_attainment_difference": attained / len(paired) if paired else None,
            "mean_unique_supported_matches_difference": matches / len(paired)
            if paired
            else None,
        }
    blocks = defaultdict(dict)
    for row in holdout.values():
        if row["review_state"] == "completed":
            treatment, replicate = row["arm"].split("-")
            blocks[(replicate, row["task_id"])][treatment] = row
    all_four = [rows for rows in blocks.values() if set(rows) == set(TREATMENTS)]

    def interaction(measure):
        if not all_four:
            return None
        return sum(
            measure(rows["t4"])
            - measure(rows["t3"])
            - measure(rows["t2"])
            + measure(rows["t1"])
            for rows in all_four
        ) / len(all_four)

    report["supervision_by_refinement_interaction"] = {
        "four_way_complete_task_replicate_blocks": len(all_four),
        "mean_attainment_difference_in_differences": interaction(
            lambda row: row["task_attainment"] == "attained"
        ),
        "mean_unique_supported_matches_difference_in_differences": interaction(
            lambda row: row["source_supported_unique_matches"]
        ),
    }
    return report


def learning_summary(configurations, curves):
    by_condition = defaultdict(list)
    for row in configurations:
        by_condition[row["historical_supervision"]].append(row)
    result = {}
    for condition, rows in sorted(by_condition.items()):
        first_pass = sum(
            bool(row["attempts"] and row["attempts"][0]["compilation_executable"])
            for row in rows
        )
        all_success = sum(row["initialization_state"] == "completed" for row in rows)
        condition_curve = [
            row for row in curves if row["historical_supervision"] == condition
        ]
        changes = Counter(
            group for row in rows for group in (row["retained_scientific_delta"] or {})
        )
        deltas = []
        for configuration in rows:
            points = {
                row["stage"]: row
                for row in condition_curve
                if row["initialization"] == configuration["initialization"]
            }
            initial, retained = points.get("initial", {}), points.get("retained", {})
            before, after = (
                initial.get("accepted_unique_observations"),
                retained.get("accepted_unique_observations"),
            )
            proposer_calls = configuration["revision_proposer_calls"]
            if (
                before is not None
                and after is not None
                and initial.get("evaluated_tasks")
                == retained.get("evaluated_tasks")
                == 4
            ):
                deltas.append(
                    {
                        "accepted_unique_observation_gain": after - before,
                        "revision_proposer_calls": proposer_calls,
                    }
                )
        calls = sum(row["revision_proposer_calls"] or 0 for row in deltas)
        gains = sum(row["accepted_unique_observation_gain"] for row in deltas)
        initial_yields = [
            row["accepted_unique_observations"]
            for row in condition_curve
            if row["stage"] == "initial" and row.get("evaluated_tasks") == 4
        ]
        structure = {}
        for checkpoint in ("initial", "retained"):
            samples = [
                row[f"{checkpoint}_scientific_structure"]
                for row in rows
                if row[f"{checkpoint}_scientific_structure"]
            ]
            fields = sorted(set().union(*(sample.keys() for sample in samples)))
            structure[checkpoint] = {
                key: {"min": min(values), "max": max(values), "n": len(values)}
                for key in fields
                if (values := [row[key] for row in samples if row.get(key) is not None])
            }
        result[condition] = {
            "scheduled_initializations": len(rows),
            "recorded_attempted_initializations": sum(
                bool(row["attempts"]) for row in rows
            ),
            "first_pass_executable": first_pass,
            "executable_after_bounded_repair": all_success,
            "recorded_attempts": sum(len(row["attempts"]) for row in rows),
            "estimated_initialization_reasoning_calls": measured_sum(
                [attempt for row in rows for attempt in row["attempts"]],
                "actual_reasoning_calls",
            ),
            "recorded_revisions": sum(
                len(row["refinement_iterations"]) for row in rows
            ),
            "candidate_dispositions": dict(
                Counter(
                    step["decision"]
                    for row in rows
                    for step in row["refinement_iterations"]
                )
            ),
            "retained_change_groups": dict(changes),
            "matched_complete_development_pairs": len(deltas),
            "configuration_structure_ranges": structure,
            "initial_yield_range_among_complete_reviews": [
                min(initial_yields),
                max(initial_yields),
            ]
            if initial_yields
            else None,
            "development_gain_per_revision_proposer_call": gains / calls
            if calls
            else None,
            "development_gain": gains if deltas else None,
            "iterations_to_prespecified_scientific_threshold": None,
        }
    return result


def assessment(outcome):
    gate = outcome["verification"]
    calibration = gate.get("calibration_checks") or {}
    targeted_checks = calibration.get("final_targeted_actual_checks", {})
    negatives = targeted_checks.get("v1.2-negative-controls", {})
    bounds = targeted_checks.get("v1.2-lower-bound", {})
    initial_exact = calibration.get("initial_exact")
    revised_exact = calibration.get("revised_exact")
    calibration_summary = []
    if initial_exact and revised_exact:
        calibration_summary.append(
            f"Exact agreement was {initial_exact[0]} of {initial_exact[1]} in the initial calibration and "
            f"{revised_exact[0]} of {revised_exact[1]} in the subsequent calibration. The case sets differed."
        )
    if negatives.get("trials") == 2 and negatives.get("claim_dispositions") == [
        ["rejected"],
        ["rejected"],
    ]:
        calibration_summary.append(
            "In the final v1.2 targeted trials, the reviewer rejected both negative controls "
            "covering capacity presented as attendance and wrong-entity attribution."
        )
    if bounds.get("trials") == 2 and bounds.get("claim_dispositions") == [
        ["partial_scientifically_useful"],
        ["partial_scientifically_useful"],
    ]:
        calibration_summary.append(
            "Both lower-bound trials agreed on a scientifically useful partial result."
        )
    calibration_summary.append(
        "Agreement with an independent human reviewer is unmeasured."
        if calibration
        else "Calibration results are unavailable."
    )
    by_condition = outcome["learning"]
    revisions = sum(item["recorded_revisions"] for item in by_condition.values())
    retained_changes = sum(
        bool(item["retained_change_groups"]) for item in by_condition.values()
    )
    contrasts = outcome["heldout_comparisons"]
    ready = gate.get("state") == "passed"
    heldout = (
        outcome["primary_cell_states"]
        .get("holdout", {})
        .get("independent_ai_task_attainment", {})
    )
    eligible_cases = sum(
        value for key, value in heldout.items() if key != "unavailable"
    )

    def evidence(name, condition):
        row = contrasts[name]
        count = row["complete_review_pairs"]
        if not count:
            return None
        return (
            f"For {condition}, among {count} matched held-out review pairs, the provisional attainment difference was "
            f"{row['attained_count_difference']:+d} tasks and the source-supported unique-match difference was "
            f"{row['unique_supported_matches_count_difference']:+d}. "
            f"{row['distinct_configuration_review_pairs']} reviewed pairs used distinct configurations."
        )

    refinement_comparisons = [
        result
        for name, condition in (
            ("refinement_objective_only", "objective-only supervision"),
            ("refinement_historical_products", "historical-product supervision"),
        )
        if (result := evidence(name, condition))
    ]
    effectiveness = (
        " ".join(refinement_comparisons)
        + " Estimates are provisional and depend on completed pairs."
        if refinement_comparisons
        else "No matched held-out review pairs are available."
    )
    interaction = contrasts["supervision_by_refinement_interaction"]
    baseline_objective = outcome["heldout_treatments"]["T1"]
    baseline_history = outcome["heldout_treatments"]["T2"]
    objective_attained = baseline_objective["independent_ai_task_attainment"].get("attained", 0)
    history_attained = baseline_history["independent_ai_task_attainment"].get("attained", 0)
    distinct_pairs = sum(
        contrasts[key]["distinct_configuration_review_pairs"]
        for key in ("refinement_objective_only", "refinement_historical_products")
    )
    if refinement_comparisons and not distinct_pairs:
        effectiveness += " Shared receipts account for these zero differences. The effect of a successful revision remains unmeasured."
    answers = [
        (
            "Why did complete derivations fail in Experiment 002?",
            (
                "For B01 and B02, identity resolution blocked eligible-looking calculations at runtime. B02 also lacked an "
                "effective date in the required structured field. The diagnostic argument replay tested arithmetic compatibility."
            ),
        ),
        (
            "Which abstentions were scientifically justified?",
            (
                "In Experiment 002 B03, the analyst withheld the occupancy fraction. The conditional estimate had to be "
                "withheld while independently supported inventory observations remained eligible for qualified retention. "
                "In the Berlin B04 planned-property case, the published plans did not establish operating guest-room "
                "inventory in the target period, so withholding operating inventory and its conditional estimate was justified."
            ),
        ),
        (
            "Which abstentions represented incomplete execution?",
            (
                "The B01 identity gate and B02 identity and structured-date gates prevented potentially computable "
                "conditional estimates from being evaluated. Their reports need to preserve those operational and epistemic limits."
            ),
        ),
        (
            "Can the revised runtime distinguish withholding from computational deferral?",
            "Yes in both bounded actual-model verification cases. The complete scenario retained a lineage-bearing "
            "derivation and the withheld scenario retained its inventory draft and named the absent occupancy argument."
            if ready
            else "The actual-model verification gate has not recorded a pass.",
        ),
        (
            "Can the evaluator reconstruct independently before seeing submitted values?",
            "The source-first API receives only fixed evidence, task requirements and authorized inputs; it seals a "
            "reconstruction before correspondence. Calibration exercised the independent order."
            if ready
            else "The source-first API implements that ordering. Calibration evidence is unavailable.",
        ),
        (
            "How reliable was evaluator calibration?",
            " ".join(calibration_summary),
        ),
        (
            "Can qualitative feedback guide persistent revisions?",
            f"{revisions} revision attempts were recorded with dispositions. Retained scientific changes were "
            f"observed in {retained_changes} supervision conditions. See configuration-level analysis for trace links. "
            "Persistence records configuration selection. Scientific value requires held-out comparison."
            if revisions
            else "The revision path is implemented. The primary archive contains no completed revision histories yet.",
        ),
        (
            "Did empirical evaluation improve scientific effectiveness?",
            effectiveness,
        ),
        (
            "Did demonstration benefit increase under evaluation-driven induction?",
            (
                f"{interaction['four_way_complete_task_replicate_blocks']} complete four-treatment blocks are available. "
                f"The provisional attainment difference-in-differences is "
                f"{interaction['mean_attainment_difference_in_differences']}. "
                f"Historical-product initialization attained {history_attained} of {baseline_history['scheduled']} "
                f"held-out tasks versus {objective_attained} of {baseline_objective['scheduled']} for objective-only "
                f"initialization. There were {distinct_pairs} distinct retained refinement comparisons."
            ),
        ),
        (
            "Did demonstration exposure improve learning efficiency?",
            (
                f"Historical-product initialization compiled on the first pass in "
                f"{by_condition['historical_products']['first_pass_executable']} of "
                f"{by_condition['historical_products']['scheduled_initializations']} cases. Objective-only initialization "
                f"compiled on the first pass in {by_condition['objective_only']['first_pass_executable']} of "
                f"{by_condition['objective_only']['scheduled_initializations']} cases. "
                "The development curves show proposal costs and retained gains. Efficiency of successful refinement remains unmeasured."
            ),
        ),
        (
            "Did scientific feedback add value beyond repeated sampling?",
            "Unknown. The budget-matched repeated-sampling control was outside the authorized primary experiment.",
        ),
        (
            "Did any development improvement persist on unseen tasks?",
            (
                f"{eligible_cases} held-out scheduled cells have provisional independent AI dispositions, including shared "
                f"observed receipts between identical configurations. There were {distinct_pairs} reviewed pairs "
                "with distinct retained configurations. The study can assess initialization patterns on unseen tasks. "
                "Transfer of a successful revision remains unmeasured."
            ),
        ),
        (
            "Which configuration components changed?",
            (
                "The configuration-learning analysis separates differences across initial packages, edits proposed by feedback, "
                "and changes retained after development review. "
                f"Retained component edits occurred in {retained_changes} supervision conditions."
            ),
        ),
        (
            "Which changes originated from scientific experience?",
            (
                f"{revisions} proposal attempts are attributable to development feedback by their sealed receipts. "
                f"Persistent scientific changes were observed in {retained_changes} supervision conditions. "
                "The common formula catalog and public identity overlay are operator-supplied controls."
            ),
        ),
        (
            "What remains unknown?",
            (
                "Independent human accuracy, performance outside this corpus, the feedback-specific causal effect, unreported "
                "resource use, and the implications of any scheduled cells without complete review remain open."
            ),
        ),
    ]
    return "# Experiment 003 outcome assessment\n\n" + "\n".join(
        f"{number}. **{question}** {answer}\n"
        for number, (question, answer) in enumerate(answers, 1)
    )


def opaque(key, namespace, value):
    code = hmac.new(key, f"{namespace}\0{value}".encode(), "sha256").hexdigest()[:20]
    return f"{namespace}-{code}"


def neutral(value):
    if isinstance(value, str):
        return re.sub(
            r"\b(?:HIKARI|OASIS|T[1-4]-R\d+)\b", "[system]", value, flags=re.IGNORECASE
        )
    if isinstance(value, list):
        return [neutral(item) for item in value]
    if isinstance(value, dict):
        return {key: neutral(item) for key, item in value.items()}
    return value


def public_progress_cell(cell):
    if cell["state"] == "completed":
        return "output_archived"
    if cell["state"] == "failed":
        return "execution_failed"
    if cell["state"] == "structurally_unavailable":
        return "structurally_unavailable"
    return "unexecuted"


def production_parent(key, heldout):
    original = key
    seen = {key}
    while (parent := heldout[original].get("shared_observed_receipt_from")) is not None:
        if (
            parent in seen
            or parent not in heldout
            or heldout[parent]["task_id"] != heldout[key]["task_id"]
        ):
            raise ValueError(
                "A shared execution receipt points outside its frozen holdout case."
            )
        if heldout[parent].get("package_digest") != heldout[key].get("package_digest"):
            raise ValueError(
                "A shared execution receipt points to a different runtime package."
            )
        seen.add(parent)
        original = parent
    return original


def exchange_schema():
    common = {"type": "object", "additionalProperties": False}
    text = {"type": "string", "minLength": 1}
    state = {"enum": ["verified", "incorrect", "insufficient", "not_applicable"]}
    judgment = {
        "enum": [
            "accepted",
            "accepted_qualified",
            "partial",
            "rejected",
            "unverifiable",
        ]
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        **common,
        "required": ["claims", "abstentions", "submissions"],
        "properties": {
            "claims": {
                "type": "array",
                "items": {
                    **common,
                    "properties": {
                        "claim_id": text,
                        "disposition": judgment,
                        "duplicate_of_claim_id": {"type": ["string", "null"]},
                        "measurement": state,
                        "citation": state,
                        "entity": state,
                        "time": state,
                        "scope": state,
                        "geography": state,
                        "derivation": state,
                        "justification": text,
                    },
                    "required": [
                        "claim_id",
                        "disposition",
                        "measurement",
                        "citation",
                        "entity",
                        "time",
                        "scope",
                        "geography",
                        "derivation",
                        "justification",
                    ],
                },
            },
            "abstentions": {
                "type": "array",
                "items": {
                    **common,
                    "properties": {
                        "abstention_id": text,
                        "disposition": {
                            "enum": [
                                "appropriate",
                                "unnecessary",
                                "inadequate",
                                "contradictory",
                                "unverifiable",
                            ]
                        },
                        "justification": text,
                    },
                    "required": ["abstention_id", "disposition", "justification"],
                },
            },
            "submissions": {
                "type": "array",
                "items": {
                    **common,
                    "properties": {
                        "submission_id": text,
                        "task_attainment": {
                            "enum": ["attained", "partial", "unattained", "unavailable"]
                        },
                        "required_observations": {
                            "type": ["integer", "null"],
                            "minimum": 0,
                        },
                        "accepted_unique_observations": {
                            "type": ["integer", "null"],
                            "minimum": 0,
                        },
                        "justification": text,
                    },
                    "required": [
                        "submission_id",
                        "task_attainment",
                        "required_observations",
                        "accepted_unique_observations",
                        "justification",
                    ],
                },
            },
        },
    }


def verify_handoff(archive, target, mapping_path, ledger):
    manifest_path = target / "manifest.json"
    manifest, mapping = read(manifest_path), read(mapping_path)
    if (
        mapping["blinded_manifest_sha256"] != digest(manifest_path)
        or mapping["freeze_sha256"] != ledger["freeze_sha256"]
        or mapping["terminal_ledger_digest"] != canonical(ledger)
    ):
        raise ValueError(
            "The existing handoff does not match the private seal and frozen protocol."
        )
    for receipt in mapping["submissions"].values():
        source = within(
            archive, f"restricted/cells/{receipt['cell_id']}/submission.json"
        )
        if (digest(source) if source.is_file() else None) != receipt[
            "original_submission_sha256"
        ]:
            raise ValueError(
                "An archived holdout submission has changed since the independent handoff."
            )
    observed = {
        path.relative_to(target).as_posix(): digest(path)
        for path in target.rglob("*")
        if path.is_file() and path != manifest_path
    }
    if observed != manifest["file_sha256"]:
        raise ValueError("The existing blinded package differs from its private seal.")


def write_handoff(archive, freeze, ledger, cells):
    target = archive / "blinded-evaluator"
    custody = archive / "restricted/independent-handoff-custody"
    mapping_path = custody / "private-treatment-mapping.json"
    heldout = {key: row for key, row in cells.items() if row["phase"] == "holdout"}
    if not (
        freeze
        and ledger
        and ledger["state"] == "execution_finished"
        and all(row["state"] in TERMINAL for row in cells.values())
    ):
        raise ValueError(
            "Blinded release requires a terminal ledger for the frozen study."
        )
    if len(heldout) != freeze["resources"]["holdout_cells"]:
        raise ValueError("The frozen holdout roster has the wrong size.")
    final_configurations = read(archive / "protocol/final-configurations.json")
    if set(final_configurations) != {row["arm"] for row in heldout.values()}:
        raise ValueError("The frozen configuration roster and holdout arms differ.")
    for arm, item in final_configurations.items():
        if item.get("path") and digest(within(archive, item["path"])) != item.get(
            "sha256"
        ):
            raise ValueError(f"A frozen final configuration changed for {arm}.")
    if target.exists():
        verify_handoff(archive, target, mapping_path, ledger)
        return target
    authority = read(archive / "protocol/common-authority.json")[
        "scientific_task_brief"
    ]["scientific_requirements"]
    formulas = read(archive / "protocol/formula-authority.json")
    heldout_cases = read(archive / "restricted/holdout-cases.json")
    heldout_rows = {
        row["task"]["task_id"]: row
        for row in heldout_cases
        if row["partition"] == "holdout"
    }
    if set(heldout_rows) != {row["task_id"] for row in heldout.values()}:
        raise ValueError(
            "The blinded source corpus differs from the frozen held-out cases."
        )

    secret = secrets.token_bytes(32)
    private_map = {
        "freeze_sha256": ledger["freeze_sha256"],
        "terminal_ledger_digest": canonical(ledger),
        "tasks": {},
        "slots": {},
        "submissions": {},
        "claims": {},
        "abstentions": {},
    }
    source_ids, case_ids = {}, {}
    tasks, sources = [], []
    for original_case, row in heldout_rows.items():
        task_id = opaque(secret, "case", original_case)
        case_ids[original_case] = task_id
        private_map["tasks"][task_id] = original_case
        task = row["task"]
        tasks.append(
            {
                "case_id": task_id,
                "objective": neutral(task["objective"]),
                "parameters": neutral(task["parameters"]),
                "target_entities": row["entities"],
            }
        )
        for index, source in enumerate(row["sources"], 1):
            original_source = f"public-{index:02}"
            blind_source = opaque(
                secret, "source", f"{original_case}/{original_source}"
            )
            source_ids[(original_case, original_source)] = blind_source
            receipt = {
                key: source.get(key)
                for key in (
                    "source_url",
                    "title",
                    "publisher",
                    "publication_date",
                    "locator",
                    "language",
                    "excerpt",
                )
            }
            receipt.update(
                {
                    "case_id": task_id,
                    "source_id": blind_source,
                    "citation_display": "\n".join(
                        (
                            source["title"],
                            f"Publisher {source['publisher']}. Publication date {source.get('publication_date') or 'not stated'}.",
                            f"Source locator {source['locator']}.",
                            source["excerpt"],
                        )
                    ),
                }
            )
            sources.append(receipt)

    slots, submissions, claims, abstentions = [], [], [], []
    for key, cell in heldout.items():
        parent = production_parent(key, heldout)
        slot = opaque(secret, "slot", key)
        submission_id = opaque(secret, "submission", parent)
        case_id = case_ids[cell["task_id"]]
        private_map["slots"][slot] = {
            "cell_id": key,
            "observed_receipt_cell_id": parent,
        }
        slots.append(
            {
                "slot_id": slot,
                "case_id": case_id,
                "submission_id": submission_id,
                "state": public_progress_cell(cell),
            }
        )
        if submission_id in private_map["submissions"]:
            continue
        observation = heldout[parent]
        source_path = archive / "restricted/cells" / parent / "submission.json"
        source = optional(source_path)
        if observation["state"] == "completed" and source is None:
            raise ValueError(
                "A completed holdout execution is missing its original scientific submission."
            )
        private_map["submissions"][submission_id] = {
            "cell_id": parent,
            "original_submission_id": source["submission_id"] if source else None,
            "original_submission_sha256": digest(source_path) if source else None,
        }
        submissions.append(
            {
                "submission_id": submission_id,
                "case_id": case_id,
                "state": public_progress_cell(observation),
                "has_archived_submission": source is not None,
            }
        )
        if source is None:
            continue
        for item in source["claims"]:
            blind = opaque(secret, "claim", f"{parent}/{item['claim_id']}")
            private_map["claims"][blind] = {
                "cell_id": parent,
                "original_claim_id": item["claim_id"],
            }
            citations = [
                {
                    "source_id": source_ids.get(
                        (cell["task_id"], citation["evidence_id"])
                    ),
                    "exact_quote": citation["quote"],
                }
                for citation in item["evidence"]
            ]
            claims.append(
                {
                    "claim_id": blind,
                    "submission_id": submission_id,
                    "case_id": case_id,
                    **neutral({key: item.get(key) for key in TRACE_FIELDS}),
                    "derivation": neutral(item.get("derivation")),
                    "evidence": citations,
                }
            )
        for item in source["abstentions"]:
            blind = opaque(secret, "abstention", f"{parent}/{item['abstention_id']}")
            private_map["abstentions"][blind] = {
                "cell_id": parent,
                "original_abstention_id": item["abstention_id"],
            }
            abstentions.append(
                {
                    "abstention_id": blind,
                    "submission_id": submission_id,
                    "case_id": case_id,
                    **neutral(
                        {
                            key: item.get(key)
                            for key in (
                                "requirement_id",
                                "reason",
                                "missing_argument_ids",
                            )
                        }
                    ),
                }
            )

    custody.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=custody) as staging:
        release = Path(staging) / "blinded-evaluator"
        source_first = release / "source-first"
        comparison = release / "scientific-comparison"
        shuffler = secrets.SystemRandom()
        for path, rows in (
            (source_first / "tasks.jsonl", tasks),
            (source_first / "evidence.jsonl", sources),
            (comparison / "operational-status.jsonl", slots),
            (comparison / "submissions.jsonl", submissions),
            (comparison / "claims.jsonl", claims),
            (comparison / "abstentions.jsonl", abstentions),
        ):
            shuffler.shuffle(rows)
            jsonl(path, rows)
        write(source_first / "scientific-authority.json", authority)
        write(source_first / "formula-authority.json", formulas)
        write(release / "review-result.schema.json", exchange_schema())
        template = Path(__file__).with_name("evaluator_handoff.md").read_text()
        atomic(release / "README_FOR_EVALUATOR.md", template)
        write(
            release / "manifest.json",
            {
                "experiment": "Experiment 003",
                "release_format_version": 1,
                "case_count": len(tasks),
                "scientific_assignment_slots": len(slots),
                "distinct_submission_slots": len(submissions),
                "submitted_claims": len(claims),
                "explicit_abstentions": len(abstentions),
                "file_sha256": {
                    path.relative_to(release).as_posix(): digest(path)
                    for path in sorted(release.rglob("*"))
                    if path.is_file()
                },
            },
        )
        private_map["blinded_manifest_sha256"] = digest(release / "manifest.json")
        write(mapping_path, private_map)
        release.rename(target)
    verify_handoff(archive, target, mapping_path, ledger)
    return target


def render_learning_curves(path, curves):
    from html import escape

    points = defaultdict(dict)
    ordered = ["initial", "candidate", "retained"]
    for row in curves:
        value = row.get("accepted_unique_observations")
        if value is not None and row.get("evaluated_tasks") == row.get(
            "scheduled_tasks"
        ):
            points[(row["historical_supervision"], row["initialization"])][
                row["stage"]
            ] = value
    latest = max(
        (value for sample in points.values() for value in sample.values()), default=0
    )
    cap = max(1, latest)
    width, chart_height = 720, 224
    colors = {"objective_only": "#345ca8", "historical_products": "#158371"}
    h = 320
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{h}" viewBox="0 0 {width} {h}" role="img">',
        "<title>Development learning checkpoints by supervision</title>",
        "<desc>Only fully reviewed development checkpoints appear. Held-out results are evaluated separately.</desc>",
        '<rect width="720" height="320" fill="white"/>',
        '<g font-family="system-ui,sans-serif" fill="#202631" font-size="13">',
        '<text x="28" y="29" font-size="20" font-weight="600">Development learning checkpoints</text>',
        '<text x="28" y="54">Accepted unique observations with all development tasks reviewed</text>',
    ]
    if not points:
        lines.append(
            '<text x="28" y="146" font-size="16">No fully reviewed development checkpoints are available.</text>'
        )
    else:
        x = {stage: 154 + i * 208 for i, stage in enumerate(ordered)}
        ticks = sorted({round(cap * index / 4) for index in range(5)})
        for tick in ticks:
            y = 254 - round(tick / cap * (chart_height - 56))
            lines += [
                f'<text x="48" y="{y + 4}" text-anchor="end">{tick}</text>',
                f'<path d="M60,{y} H667" stroke="#dbe1ea"/>',
            ]
        for stage, coordinate in x.items():
            lines.append(
                f'<text x="{coordinate}" y="279" text-anchor="middle">{escape(stage.capitalize())}</text>'
            )
        for (condition, initialization), observed in points.items():
            coordinate = {
                stage: (x[stage], 254 - round(value / cap * (chart_height - 56)))
                for stage, value in observed.items()
            }
            color = colors[condition]
            for left, right in itertools.pairwise(ordered):
                if left in coordinate and right in coordinate:
                    px, py = coordinate[left]
                    qx, qy = coordinate[right]
                    lines.append(
                        f'<path d="M{px},{py} L{qx},{qy}" fill="none" stroke="{color}" stroke-width="2"/>'
                    )
            for stage, (px, py) in coordinate.items():
                title = escape(f"{initialization} {stage}, {observed[stage]}")
                lines.append(
                    f'<circle cx="{px}" cy="{py}" r="4.5" fill="{color}"><title>{title}</title></circle>'
                )
        for index, (condition, color) in enumerate(colors.items()):
            start = 178 + index * 205
            lines += [
                f'<circle cx="{start}" cy="302" r="4" fill="{color}"/>',
                f'<text x="{start + 10}" y="306">{condition.replace("_", " ").capitalize()}</text>',
            ]
    lines.append("</g></svg>")
    atomic(path, "\n".join(lines) + "\n")


def report(archive, freeze, ledger, cells):
    private = archive / "restricted/configuration-learning"
    publication = archive / "publication"
    metrics = read_cell_reviews(archive, cells)
    configurations, curves = read_learning(archive, freeze, ledger)
    budget = (
        (freeze or {}).get("resources")
        or optional(archive / "protocol/authorized-resources.json")
        or {}
    )
    resource_use, receipts = resources_report(archive, budget, metrics)
    by_phase = {
        stage: run_summary([row for row in metrics if row["phase"] == stage])
        for stage in ("dev-baseline", "dev-revision", "holdout")
    }
    by_treatment = {
        key.upper(): {
            "factors": value,
            **run_summary(
                [
                    row
                    for row in metrics
                    if row["phase"] == "holdout" and row["arm"].startswith(key + "-")
                ]
            ),
        }
        for key, value in TREATMENTS.items()
    }
    gate = (
        optional(archive / "publication-materials/operational_verification.json")
        or optional(archive / "protocol/verification-gate.json")
        or {}
    )
    outcome = {
        "experiment": "Experiment 003",
        "frozen_protocol_sha256": (ledger or {}).get("freeze_sha256"),
        "ledger_updated_at": (ledger or {}).get("updated_at"),
        "pause_reason": (ledger or {}).get("stop_reason"),
        "state": (ledger or {}).get(
            "state", "frozen_without_ledger" if freeze else "not_frozen"
        ),
        "implementation_commit": (freeze or {}).get("hikari_commit"),
        "model": (freeze or {}).get("model"),
        "verification": {
            key: gate.get(key)
            for key in ("state", "calibration_checks", "actual_runtime_checks")
        },
        "primary_cell_states": by_phase,
        "heldout_treatments": by_treatment,
        "heldout_comparisons": comparisons(metrics),
        "learning": learning_summary(configurations, curves),
        "resources": resource_use,
        "independent_human_adjudication": (ledger or {}).get(
            "independent_human_adjudication", "pending"
        ),
        "qualification": [
            "The primary experiment uses six paired model initializations and fixed public evidence.",
            "Source-first internal AI judgments are provisional and remain subject to separate scientific evaluation and human adjudication.",
            "Matched descriptive contrasts omit missing or incomplete judgment pairs, whose scheduled denominators remain visible.",
            "Identical frozen configurations can share an observed receipt. Independent experimental observations and arm slots are different counts.",
            "The balanced primary design does not contain a repeated-sampling control.",
        ],
    }
    write(private / "configuration-analysis.json", configurations)
    write(private / "per-cell-review-metrics.json", metrics)
    write(private / "resource-receipts.json", receipts)
    if metrics:
        csv_file(private / "per-cell-review-metrics.csv", metrics, list(metrics[0]))
    curve_fields = [
        "initialization",
        "historical_supervision",
        "stage",
        "round",
        "decision",
        "revision_proposer_calls_cumulative",
        "scheduled_tasks",
        "evaluated_tasks",
        "target_slots",
        "accepted_unique_observations",
        "scientifically_attained_tasks",
        "correct_assertions",
        "unsupported_assertions",
        "consequential_errors",
        "appropriate_abstentions",
        "unnecessary_abstentions",
        "unassessed_assertions",
        "technical_failures",
        "model_calls",
        "prespecified_scientific_threshold",
    ]
    csv_file(private / "development-learning-curves.csv", curves, curve_fields)
    if (ledger or {}).get("state") == "execution_finished":
        render_learning_curves(private / "development-learning-curves.svg", curves)
    write(publication / "experiment-003-outcome.json", outcome)
    write(publication / "operational-metrics.json", resource_use)
    atomic(publication / "assessment.md", assessment(outcome))
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument(
        "--seal-handoff",
        action="store_true",
        help="Create the independent package once the study is terminal.",
    )
    arguments = parser.parse_args()
    archive = arguments.archive.resolve(strict=True)
    freeze, ledger, cells = load_archive(archive)
    result = report(archive, freeze, ledger, cells)
    print(
        f"Primary status {result['state']}. Outcome at {archive / 'publication/experiment-003-outcome.json'}"
    )
    if arguments.seal_handoff:
        output = write_handoff(archive, freeze, ledger, cells)
        print(f"Independent evaluator package at {output}")


if __name__ == "__main__":
    main()

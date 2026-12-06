"""Run a bounded, resumable, treatment-blinded, source-first formal review."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict, deque
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
from shutil import copyfile, which
import time

from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.evaluation.scientific_review import (
    IndependentScientificEvaluator,
    ReviewCase,
    ScientificReviewContext,
    ScientificSubmission,
    SealedJudgment,
    SealedReconstruction,
)
from hikari.evaluation.study import canonical_digest

from review_projection import displacement_cell, hikari_cell, native_cell, page_identity, read, text

HERE = Path(__file__).resolve().parent
MAX_SOURCE_CHARACTERS = 22_000
STAGE_RESERVATION = 45_000
MAX_MODEL_CLAIM_CHARACTERS = 18_000
ACCEPTED = frozenset({"accepted", "accepted_with_qualification"})


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode()
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def seal_input(path: Path, value) -> None:
    if path.exists():
        if read(path) != value:
            raise ValueError(f"Existing review input differs from preserved input at {path}.")
    else:
        write(path, value)


def review_context() -> ScientificReviewContext:
    return ScientificReviewContext.model_validate_json((HERE / "reviewer-context.json").read_bytes())


def requirements(domain: str, task: dict) -> list[dict]:
    if domain == "oasis":
        params = task["parameters"]
        return [{
            "requirement_id": "facility_population",
            "definition": (
                task["objective"] + " Independently reconstruct distinct attributable direct observations "
                "and scientifically useful upstream components present in the supplied evidence. "
                "Disambiguate the facility identity, observation times or period, measured population, "
                "scope, measure and units. Preserve qualifiers, bounds and levels of certainty. "
                "Distinguish publication date from observation time and an observed count from capacities, "
                "plans, enrolment, inventory, shares, workforce and cumulative activity."
            ),
            "required_fields": ["unit", "entity", "time", "geography", "scope"],
            "scientific_fields": ["unit", "entity", "scope"],
            "minimum_observations": params["target_accepted_observations"],
        }]
    return [
        {
            "requirement_id": "displacement_population",
            "definition": ("Recover measured or estimated population, qualifiers, timeframe and named reporting "
                           "entity or group. Keep persons, properties and households distinct. Do not infer "
                           "site, simultaneous or exact counts from contextual aggregate measurements."),
            "required_fields": ["unit", "entity", "time", "scope"],
            "scientific_fields": ["unit", "entity", "scope"],
        },
        {
            "requirement_id": "displacement_geography",
            "definition": ("Reconstruct geographic evidence at the source-supported named feature, role, scope "
                           "and temporal applicability. Use the normalized kind as the value when source-supported "
                           "(point, polygon or multipolygon). Precise geometry validity is checked separately. "
                           "Explicitly separate building or site anchor, operating footprint, formal "
                           "designation, event footprint and administrative reporting area."),
            "required_fields": ["entity", "time", "scope"],
            "scientific_fields": ["entity", "scope"],
            "allows_justified_withholding": True,
        },
        {
            "requirement_id": "displacement_relationship",
            "definition": ("Assess a population-to-feature association at compatible identity, spatial grain, "
                           "feature role and time. Use true as a reconstructed value only if source correspondence "
                           "shows a defensible association. Evidence of mere co-occurrence does not support a link. "
                           "Keep unmatched population and geographic evidence independently."),
            "required_fields": ["entity", "time", "scope"],
            "scientific_fields": ["entity", "time", "scope"],
            "allows_justified_withholding": True,
        },
    ]


def _words(value: str) -> set[str]:
    return set(re.findall(r"[\w-]{4,}", value.casefold())) - {
        "during", "where", "with", "their", "seek", "source", "reported", "evidence",
        "what", "support", "recover", "preserve", "provide", "should", "that", "this", "population",
    }


def pool(cell_data: dict, objective: str) -> tuple[list[dict], dict, dict]:
    ownership = defaultdict(set)
    local = defaultdict(dict)
    passages = {}
    for treatment, cell in cell_data.items():
        for row in cell["sources"]:
            key = canonical_digest([row["source_url"], row["locator"], row["original_sha256"], row["excerpt"]])
            evidence_id = "evidence-" + key[:20]
            passages[evidence_id] = {attr: row[attr] for attr in (
                "source_url", "locator", "excerpt", "original_sha256",
            )} | {"evidence_id": evidence_id}
            ownership[evidence_id].add(treatment)
            if row.get("source_id"):
                local[treatment][row["source_id"]] = evidence_id

    terms = _words(objective)
    grouped = defaultdict(list)
    for identifier, row in passages.items():
        grouped[row["original_sha256"] or page_identity(row["source_url"])].append(identifier)

    def rank(identifier):
        row = passages[identifier]
        excerpt = row["excerpt"]
        score = len(set(re.findall(r"\b\d[\d .,'–-]{0,11}\b", excerpt))) / max(200, len(excerpt))
        return (len(terms & _words(excerpt)), min(0.025, score), identifier)

    source_order = sorted(grouped, key=lambda key: (max(rank(x) for x in grouped[key]), str(key)), reverse=True)
    queues = [deque(sorted(grouped[key], key=rank, reverse=True)) for key in source_order]
    included, total = [], 0
    while queues:
        next_round = []
        for queue in queues:
            identifier = queue.popleft()
            row = passages[identifier]
            size = len(row["excerpt"])
            if total + size <= MAX_SOURCE_CHARACTERS:
                included.append(identifier)
                total += size
            if queue:
                next_round.append(queue)
        queues = next_round
    sources = [passages[identifier] for identifier in sorted(included)]
    auditing = {
        "eligible_passages": len(passages),
        "included_passages": len(included),
        "omitted_passages": len(passages) - len(included),
        "included_characters": total,
        "owners": {identifier: sorted(ownership[identifier]) for identifier in sorted(included)},
        "omitted_source_keys": sorted(set(passages) - set(included)),
        "pooling_rule": "Source-only objective terms and density score, round-robin by source digest. No candidate claims or submitted quotations used for selection.",
    }
    return sources, auditing, local


def blind_cell(treatment: str, raw: dict, sources: list[dict], ownership: dict, local: dict, submission_id: str):
    claims, abstentions, linkages = [], [], {}
    all_sources = [row for row in sources if treatment in ownership[row["evidence_id"]]]
    for index, record in enumerate(raw["claims"], 1):
        identifier = f"claim-{index:03d}"
        citations, audit = [], []
        for item in record["citations"]:
            url = item.get("source_url")
            quote = text(item.get("quote"))
            source_id = item.get("source_id")
            linked_id = local.get(source_id)
            possible = [row for row in all_sources if (url and page_identity(row["source_url"]) ==
                                                         page_identity(url)) or row["evidence_id"] == linked_id]
            matching = [row for row in possible if quote and quote in row["excerpt"]]
            if matching:
                best = next((x for x in matching if x["evidence_id"] == linked_id), matching[0])
                citations.append({"evidence_id": best["evidence_id"], "quote": quote})
                state = "verified_exact_quote"
            else:
                state = "missing_quotation" if not quote else "unverified_in_bounded_preserved_source"
            audit.append({"source_url": url, "source_id": source_id, "quote_projection": state})
        scientific_fields = {
            key: val for key, val in record.items() if key not in {"raw_id", "citations"}
        }
        claims.append({"claim_id": identifier, "evidence": citations, **scientific_fields})
        linkages[identifier] = {"raw_id": record["raw_id"], "citations": audit}
    for index, record in enumerate(raw["abstentions"], 1):
        identifier = f"withholding-{index:03d}"
        abstentions.append({
            "abstention_id": identifier, "requirement_id": record["requirement_id"], "reason": record["reason"],
        })
        linkages[identifier] = {"raw_id": record["raw_id"]}
    submission = ScientificSubmission.model_validate({
        "submission_id": submission_id, "claims": claims, "abstentions": abstentions,
        "operational_completion": raw["operational_completion"],
    })
    return submission, linkages


def _usage(seal) -> dict:
    usage = seal.call.usage if seal.call is not None else None
    return {"attempted": int(seal.call is not None),
            "input_tokens": usage.input_tokens if usage else None,
            "output_tokens": usage.output_tokens if usage else None,
            "cached_input_tokens": usage.cached_input_tokens if usage else None}


@contextmanager
def _ledger_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        yield


def _budget(path: Path, key: str, ceiling: int, *, reported: int | None = None, settle=False) -> bool:
    with _ledger_lock(path):
        ledger = read(path, {"reported_token_ceiling": ceiling, "calls": {}})
        if ledger["reported_token_ceiling"] != ceiling:
            raise ValueError("Review token ceiling differs from the existing ledger.")
        calls = ledger["calls"]
        if settle:
            row = calls[key]
            row["reported_tokens"] = reported
            row["charge"] = reported if reported is not None else row["charge"]
            row["state"] = "settled" if reported is not None else "unreported"
        else:
            if key in calls or sum(row["charge"] for row in calls.values()) + STAGE_RESERVATION > ceiling:
                return False
            calls[key] = {"state": "reserved", "charge": STAGE_RESERVATION}
        write(path, ledger)
        return True


def _invoke(stage, directory, operation, budget_path, ceiling):
    existing = directory / (stage + ".json")
    key = str(existing.relative_to(budget_path.parent))
    model = SealedReconstruction if stage == "reconstruction" else SealedJudgment
    if existing.is_file():
        result = model.model_validate_json(existing.read_bytes())
    else:
        if not _budget(budget_path, key, ceiling):
            return None
        result = operation()
    usage = _usage(result)
    reported = [item for item in (usage["input_tokens"], usage["output_tokens"]) if item is not None]
    _budget(budget_path, key, ceiling, settle=True,
            reported=sum(reported) if reported else None if usage["attempted"] else 0)
    return result


def _identity(entity: str | None) -> str:
    return " ".join(re.findall(r"\w+", (entity or "").casefold()))


def _assessment(raw, judgment, linkages, ownership, treatment, target):
    rows = []
    withholding = []
    stages = {item["raw_id"]: item.get("processing_stage") for item in raw["inventory"]}
    if judgment and judgment.state == "completed":
        for item in judgment.claims:
            row = item.model_dump(mode="json")
            row["raw_projection"] = linkages[item.claim_id]
            row["original_processing_stage"] = stages.get(row["raw_projection"]["raw_id"])
            rows.append(row)
        for item in judgment.abstentions:
            row = item.model_dump(mode="json")
            row["raw_projection"] = linkages[item.abstention_id]
            if item.disposition == "unnecessary" and item.basis == "supported_measurement_available":
                finding_ids = {
                    x.independent_reconstruction.finding_id
                    for x in judgment.claims if x.requirement_id == item.requirement_id
                    and x.independent_reconstruction
                    and any(treatment in ownership.get(c.evidence_id, ())
                            for c in x.independent_reconstruction.evidence)
                }
                if not finding_ids:
                    row["treatment_grounded_disposition"] = "not_assessed_from_pooled_evidence"
            withholding.append(row)

    output_rows = [item for item in rows if item["original_processing_stage"] != "discovery_candidate_only"]
    accepted = [item for item in output_rows if item["record_disposition"] in ACCEPTED]
    partial = [item for item in output_rows if item["record_disposition"] == "partial_scientifically_useful"
               and item["evidence_support"] in {"supported", "supports_partial"}
               and item["scientific_relevance"] == "relevant"]
    finding_ids = {item.get("finding_id") for item in accepted if item.get("finding_id")}
    positive = {item.get("finding_id") for item in partial if item.get("finding_id")} - finding_ids
    entities = {_identity(item["independent_reconstruction"]["entity"]) for item in accepted
                if item.get("independent_reconstruction")} - {""}
    qualified_support = accepted + partial
    supported_claims = [item for item in qualified_support if item["evidence_support"] in {"supported", "supports_partial"}]
    task = judgment.task_attainment if judgment and judgment.state == "completed" else None
    if not output_rows and rows and not withholding:
        task = "unattained"
    if target and task == "attained" and len(entities) < target:
        task = "partial"
    return {
        "candidate_state": raw["state"], "operational_completion": raw["operational_completion"],
        "provisional_science": {
            "task_attainment": task, "evaluator_task_attainment": judgment.task_attainment if judgment else None,
            "release_readiness": "pending_independent_scientific_assessment",
            "complete_requested_findings": len(finding_ids), "additional_useful_partial_findings": len(positive),
            "distinct_facility_names_complete": len(entities) if target else None,
            "distinct_facility_target": target,
            "reported_requirement_judgments": [item.model_dump(mode="json") for item in judgment.requirements]
            if judgment else [],
        },
        "counts": {
            "raw_records": len(raw["inventory"]), "claims_submitted": len(raw["claims"]),
            "withholdings_submitted": len(raw["abstentions"]), "claims_with_sealed_decision": len(rows),
            "claims_with_verified_source_support": len(supported_claims),
            "discovery_only_claims_with_verified_source_support": sum(
                item["original_processing_stage"] == "discovery_candidate_only"
                and item["evidence_support"] in {"supported", "supports_partial"}
                and item["record_disposition"] in {*ACCEPTED, "partial_scientifically_useful"}
                for item in rows
            ),
            "claims_rejected": sum(item["record_disposition"] == "rejected" for item in rows),
            "claims_unresolved": sum(item["record_disposition"] == "unresolved_human_review" for item in rows),
            "claims_unassessed": len(raw["claims"]) - len(rows),
            "claim_dispositions": dict(Counter(item["record_disposition"] for item in rows)),
            "abstention_dispositions_pooled": dict(Counter(item["disposition"] for item in withholding)),
        },
        "review_state": judgment.state if judgment else "not_assessed",
        "review_usage": _usage(judgment) if judgment else None, "judgment_digest": judgment.digest if judgment else None,
        "claims": rows, "abstentions": withholding, "treatment_usage": raw["usage"],
        "inventory": raw["inventory"], "source_issues": raw["source_issues"],
        "product_diagnostics": raw.get("product_diagnostics"),
    }


def _oasis(args, task_id):
    row = next(row for row in read(args.roster)["cases"] if row["task"]["task_id"] == task_id)
    task = row["task"]
    sources_scope = (
        "Publisher evidence was acquired through the treatments' live routes and pooled for source reconstruction. "
        "A source unavailable in these supplied excerpts is not globally absent. Native publisher captures "
        "when present may be obtained after the execution and may differ from its search provider's rendering. "
        "Treat the source as eligible only under the frozen source boundary. Source domains: "
        + ", ".join(row["discovery"]["allowed_domains"])
    )
    authority = read(args.roster).get("common_authority", "")
    case_authorities = [
        {"authority_id": "common_task_authority", "content": authority, "provenance": "experiment_specific"},
        {"authority_id": "source_boundary", "content": sources_scope, "provenance": "experiment_specific"},
    ]
    cells = {}
    for arm in args.arm or ["T0", "T1", "T2"]:
        if arm == "T0" and args.native_runs is not None:
            cells[arm] = native_cell(args.native_runs / task_id)
        elif arm == "T0":
            cells[arm] = native_cell(args.runs / task_id / arm)
        else:
            cells[arm] = hikari_cell(args.runs / task_id / arm)
    return task, case_authorities, cells


def _displacement(args, task_id):
    roster = read(args.roster)
    row = roster["cases"][task_id]
    fixed = roster.get("boundary", "").startswith("frozen")
    authority = [
        {"authority_id": "case_geographic_authority", "content": row["geographic_authority"],
         "provenance": "experiment_specific"},
    ]
    return {"objective": row["scope"], "fixed": fixed}, authority, {
        arm: displacement_cell(args.runs / task_id / arm if args.arm else args.runs / task_id, row, args.inputs)
        for arm in args.arm or ["T1"]
    }


def _evaluator(args, context):
    backend = CodexCliBackend(CodexCliConfig(
        model=args.model, executable=args.codex, timeout_seconds=args.timeout_seconds,
        scratch_root=args.output / "scratch", external_transfer_authorized=True,
    ))
    return IndependentScientificEvaluator(
        backend, context, expected_context_digest=args.context_digest, timeout_seconds=args.timeout_seconds,
    )


def review(args) -> dict:
    context = review_context()
    if args.context_digest != context.digest:
        raise ValueError("Reviewer context differs from frozen digest.")
    task, authorities, raw = (_oasis if args.study == "oasis" else _displacement)(args, args.case)
    sources, pool_audit, local = pool(raw, task["objective"])
    review_case = ReviewCase.model_validate({
        "case_id": args.case, "task_objective": task["objective"],
        "requirements": requirements(args.study, task), "authority_documents": authorities,
        "evidence_boundary": "fixed" if task.get("fixed") else "open_ended", "evidence": sources,
    })
    root = args.output / args.study / args.case
    source_dir = root / "source-first"
    report_dir = root / "projection" if args.projection_only else root
    seal_input(report_dir / "source-first" / "case.json", review_case.model_dump(mode="json"))
    seal_input(report_dir / "source-first" / "evidence-coverage.json", pool_audit)
    digest_key = canonical_digest([args.case, args.blinding_salt])
    order = sorted(raw, key=lambda key: canonical_digest([digest_key, key]))
    summaries = {}
    reconstruction = None
    limit_path = args.output / "review-budget.json"
    if sources and not args.projection_only:
        evaluator = _evaluator(args, context)
        reconstruction = _invoke(
            "reconstruction", source_dir, lambda: evaluator.reconstruct(review_case, source_dir),
            limit_path, args.token_ceiling,
        )
    for i, arm in enumerate(order if not args.reconstruct_only else (), 1):
        identifier = "submission-" + canonical_digest([digest_key, i])[:18]
        submission, links = blind_cell(arm, raw[arm], sources, pool_audit["owners"], local[arm], identifier)
        blinded_dir = report_dir / "blinded" / identifier
        submission_payload = submission.model_dump(mode="json")
        seal_input(blinded_dir / "submission.json", submission_payload)
        judgment = None
        reason = "projection_only" if args.projection_only else None
        if not args.projection_only:
            if not sources:
                reason = "no_verified_original_evidence"
            elif reconstruction is None:
                reason = "review_budget_unavailable"
            elif not (submission.claims or submission.abstentions):
                reason = "no_submitted_scientific_records"
            elif len(json.dumps(submission_payload, ensure_ascii=False)) > MAX_MODEL_CLAIM_CHARACTERS:
                reason = "submission_exceeds_frozen_review_context"
            else:
                target = blinded_dir / "reconstruction.json"
                if not target.is_file():
                    copyfile(source_dir / "reconstruction.json", target)
                judgment = _invoke(
                    "judgment", blinded_dir, lambda: evaluator.judge(review_case, submission, blinded_dir),
                    limit_path, args.token_ceiling,
                )
                if judgment is None:
                    reason = "review_budget_unavailable"
        target = (task["parameters"].get("target_distinct_facilities") or
                  task["parameters"].get("target_accepted_observations")) if args.study == "oasis" else None
        assessment = _assessment(raw[arm], judgment, links, pool_audit["owners"], arm, target)
        summaries[arm] = {
            "submission_id": identifier, "projection_linkages": links, "review_unavailability": reason,
            **assessment,
        }
    result = {
        "case_id": args.case, "study": args.study, "authority": "provisional AI-assisted scientific review",
        "context_digest": context.digest, "case_digest": review_case.digest,
        "reconstruction_state": reconstruction.state if reconstruction else "not_assessed",
        "reconstruction_digest": reconstruction.digest if reconstruction else None,
        "reconstruction_usage": _usage(reconstruction) if reconstruction else None,
        "evidence_included": len(sources), "evidence_omitted": pool_audit["omitted_passages"],
        "coverage_notes": ("Source pooling sets a common scientific reconstruction, and the claimant's own "
                           "citation lineage is checked independently. Absence from this pool does not show "
                           "global unavailability. Withholding relative to a treatment's available evidence "
                           "requires separate discovery and source-membership review."),
        "arms": summaries,
    }
    result_name = "reconstruction-summary.json" if args.reconstruct_only else "review-summary.json"
    write(report_dir / result_name, result)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--study", choices=("oasis", "displacement"), required=True)
    cli.add_argument("--case", required=True)
    cli.add_argument("--roster", type=Path, required=True)
    cli.add_argument("--runs", type=Path, required=True)
    cli.add_argument("--native-runs", type=Path, help="Native directory with task IDs directly beneath it")
    cli.add_argument("--inputs", type=Path)
    cli.add_argument("--arm", action="append")
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--model", default="gpt-6.2-sol")
    cli.add_argument("--codex", default=which("codex") or "codex")
    cli.add_argument("--context-digest", required=True)
    cli.add_argument("--blinding-salt", required=True)
    cli.add_argument("--token-ceiling", type=int, default=1_300_000)
    cli.add_argument("--timeout-seconds", type=int, default=105)
    cli.add_argument("--reconstruct-only", action="store_true")
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--authorize-reviewed-transfer", action="store_true")
    mode.add_argument("--projection-only", action="store_true")
    args = cli.parse_args()
    if args.study == "displacement" and args.inputs is None:
        cli.error("--inputs is required for frozen displacement sources.")
    os.umask(0o077)
    start = time.monotonic()
    summary = review(args)
    print(json.dumps({
        "case_id": summary["case_id"], "source_first": summary["reconstruction_state"],
        "arms": {arm: {"state": row["review_state"], "reason": row["review_unavailability"]}
                 for arm, row in summary["arms"].items()},
        "wall_seconds": round(time.monotonic() - start, 2),
    }), flush=True)


if __name__ == "__main__":
    main()

"""Review replay outputs using only the three authorized Git-tracked public excerpts."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from shutil import which
import subprocess

from review_matched_displacement import score_pair
from hikari.evaluation.scientific_review import ReviewCase
from review_projection import cite, digest, labels, operational, read, scalar_facts, select, source_chunk, text
from source_first_review import _evaluator, _invoke, pool, requirements, review_context, seal_input

CASE_ID = "public-hamburg-paired-regression"
PUBLISHED = "833ab722be9cd0e417b1b27e47c41e228cf766db:benchmarks/phase_vii/oasis/development/cases.json"


def _observations(directory, sources, source_fingerprint):
    summary = read(directory / "summary.json")
    expected_hashes = [item["original_sha256"] for item in sources]
    if summary["source_excerpt_hashes"] != expected_hashes or summary["published_input_sha256"] != source_fingerprint:
        raise ValueError("The replay did not use the authorized published source excerpts.")
    retained = {(item["source_url"], item["original_sha256"]) for item in sources}
    records = read(directory / "observations.json")
    claims, abstentions, inventory = [], [], []
    for row in records:
        observed = row["observation"]
        record = observed["observation_id"]
        facts = observed.get("scientific_context") or {}
        temporal = observed.get("temporal_context") or {}
        geography = observed.get("geographic_context") or {}
        inventory.append({"raw_id": record, "processing_stage": observed.get("review_status"),
                          "validator_outcomes": row["validation"]})
        if observed.get("value") is None and observed.get("missing_reason"):
            abstentions.append({"raw_id": record, "requirement_id": "facility_population",
                                "reason": observed["missing_reason"]})
            continue
        refs = []
        quote = text((observed.get("extensions") or {}).get("supporting_quote"))
        for ref in row["evidence"]:
            if (ref["source_uri"], ref["source_sha256"]) not in retained:
                raise ValueError("The replay citation names unapproved evidence.")
            fragment = text(ref.get("content"))
            if quote and fragment and quote in fragment:
                refs.append(cite(ref["source_uri"], quote))
            elif fragment:
                refs.append(cite(ref["source_uri"], fragment))
        claims.append({
            "raw_id": record, "requirement_id": "facility_population", "value": observed.get("value"),
            "unit": text(observed.get("unit")), "entity": text(row.get("entity")),
            "scope": select(facts, "scope", "population_scope", "reporting_scope", "quantity", "measurement_scope"),
            "geography": labels(geography, "municipality", "locality", "city", "country"),
            "time": labels(temporal, "observation_date", "reference_date", "event_date", "opening_date",
                           "report_date", "reference_period", "period", "event_year", "year"),
            "qualifier": select(observed.get("uncertainty") or {}, "qualifier", "operator", "kind", "type")
                         or select(facts, "qualifier", "qualifiers", "bound"),
            "counted_unit": select(facts, "counted_unit", "counted_object"),
            "measurement_type": select(facts, "measurement_type", "measure_type", "measure", "quantity"),
            "measured_population": select(facts, "measured_population", "population", "population_scope", "group_type"),
            "scientific_context": scalar_facts(facts), "temporal_context": scalar_facts(temporal),
            "citations": refs,
        })
    return {
        "state": summary["state"], "operational_completion": operational(summary["state"], bool(claims)),
        "claims": claims, "abstentions": abstentions, "sources": sources, "inventory": inventory,
        "usage": summary, "source_issues": [],
    }


def run(args):
    published = subprocess.check_output(["git", "show", PUBLISHED])
    row = next(item for item in json.loads(published) if item["task"]["task_id"] == "oasis-p7-repeated-hamburg")
    task = row["task"]
    sources = [source_chunk(item["source_url"], item["locator"], text(item["excerpt"]),
                            digest(item["excerpt"].encode())) for item in row["sources"]]
    if len(sources) != 3 or sum(len(item["excerpt"].encode()) for item in sources) >= 800:
        raise ValueError("Tracked publisher input differs from the authorized bounded content.")
    raw = {name: _observations(args.replay / name, sources, digest(published)) for name in ("parent", "revised")}
    if raw["parent"]["usage"]["candidate_sha256"] != raw["revised"]["usage"]["candidate_sha256"]:
        raise ValueError("The replay configurations are not matched.")
    context = review_context()
    if context.digest != args.context_digest:
        raise ValueError("Review context differs from the frozen context digest.")
    passages, coverage, local = pool(raw, task["objective"])
    review_case = ReviewCase.model_validate({
        "case_id": CASE_ID, "task_objective": task["objective"], "requirements": requirements("oasis", task),
        "evidence_boundary": "fixed", "evidence": passages,
        "authority_documents": [{
            "authority_id": "matched-source-boundary", "provenance": "experiment_specific",
            "content": "The three published development excerpts are the fixed shared evidence across both replay arms. "
                       "They are partial excerpts with original publisher locators. Keep separate site identity, report "
                       "and effective periods, measured inventory, and any overlap or unresolved scope.",
        }],
    })
    source_dir = args.output / CASE_ID / "source-first"
    seal_input(source_dir / "case.json", review_case.model_dump(mode="json"))
    reconstruction = None
    if not args.receipt_only and any(item["claims"] or item["abstentions"] for item in raw.values()):
        evaluator = _evaluator(args, context)
        reconstruction = _invoke("reconstruction", source_dir,
            lambda: evaluator.reconstruct(review_case, source_dir), args.output / "review-budget.json", args.token_ceiling)
    return score_pair(args, CASE_ID, review_case, reconstruction, source_dir / "reconstruction.json", raw, passages,
                      coverage, local, "New source-first seal using the identical three tracked public development excerpts.",
                      task["parameters"]["target_accepted_observations"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--blinding-salt", type=Path, required=True)
    parser.add_argument("--context-digest", required=True)
    parser.add_argument("--codex", default=which("codex") or "codex")
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--timeout-seconds", type=int, default=105)
    parser.add_argument("--token-ceiling", type=int, default=120_000)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--authorize-public-review", action="store_true")
    mode.add_argument("--receipt-only", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    summary = run(args)
    for arm, row in summary["arms"].items():
        print(arm, row["candidate_state"], row["review_state"], row["review_unavailability"], flush=True)


if __name__ == "__main__":
    main()

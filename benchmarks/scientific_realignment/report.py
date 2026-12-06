"""Summarize realignment verification receipts without publishing research prompts."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path


def read(path):
    return json.loads(path.read_bytes())


def summarized_case(directory, control):
    result = read(directory / "result.json")
    claims = result["claims"]
    case = {
        "review_state": result["review_status"],
        "task_attainment": result["task_attainment"],
        "evidence_support": dict(Counter(claim["evidence_support"] for claim in claims)),
        "measurement_correctness": dict(Counter(claim["measurement_correctness"] for claim in claims)),
        "record_disposition": dict(Counter(claim["record_disposition"] for claim in claims)),
        "verified_derivations": sum(claim["derivation_validity"] == "verified" for claim in claims),
        "abstention_disposition": dict(Counter(item["disposition"] for item in result["abstentions"])),
    }
    if control:
        case["defective_product_accepted"] = any(
            claim["record_disposition"] in {"accepted", "accepted_with_qualification"}
            and not claim["required_fields_missing"] and not claim["required_fields_unverified"]
            for claim in claims
        )
        return case
    case["production_state"] = result["runtime_state"]
    case["production_calls"] = result["production_calls"]
    case["production_failure_count"] = len(result["production_failures"])
    case["source_observations_without_typed_time"] = sum(
        claim["evidence_support"] in {"supported", "supports_partial"}
        and not claim["submitted_claim"]["time"] for claim in claims
    )
    case["profile"] = result["profile"]
    return case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    archive = args.archive
    review_ledger = archive / "execution-ledger-review.json"
    ledger = read(review_ledger if review_ledger.is_file() else archive / "execution-ledger.json")
    roster = read(archive / "roster.json")
    observed = {}
    for key, status in ledger.items():
        if status == "completed":
            observed[key] = summarized_case(archive / key, key not in roster)
        else:
            observed[key] = {"verification_state": "unavailable", "failure_class": status.split(":")[0]}
    usage = Counter()
    paths = sorted(archive.rglob("*.result.json"))
    tokens_reported = 0
    for path in paths:
        raw = read(path)
        message = raw.get("result", raw)
        model_usage = message.get("usage") or {}
        tokens_reported += isinstance(model_usage.get("input_tokens"), int) and isinstance(
            model_usage.get("output_tokens"), int
        )
        for metric, value in model_usage.items():
            if isinstance(value, int):
                usage[metric] += value
    inputs = ("roster.json", "package-evidence.json", "package-formula.json", "authority-evidence.json",
              "authority-formula.json", "formula-authority.json", "reviewer-context.json")
    summary = {
        "protocol": read(archive / "verification-protocol.json"),
        "cases": observed,
        "input_digests": {name: sha256((archive / name).read_bytes()).hexdigest() for name in inputs},
        "usage": {"result_receipts": len(paths), "reported_token_receipts": tokens_reported, **usage},
        "human_adjudication": "pending",
    }
    if review_ledger.is_file():
        summary["review_resume"] = read(archive / "review-resume-protocol.json")
        summary["first_pass_status_counts"] = dict(Counter(
            value.split(":")[0] for value in read(archive / "execution-ledger.json").values()
        ))
    confirmation = archive / "authorized-formula-confirmation" / "result.json"
    if confirmation.is_file():
        summary["method_confirmation"] = summarized_case(confirmation.parent, control=False)
        summary["method_confirmation_protocol"] = read(archive / "method-confirmation-protocol.json")
    args.output.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()

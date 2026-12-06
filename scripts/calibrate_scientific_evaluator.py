"""Run bounded source-first calibration on separately labeled historical or synthetic review cases."""

from __future__ import annotations

import argparse
import json
from math import isclose
from pathlib import Path
from shutil import copyfile, which

from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.evaluation.scientific_review import (
    IndependentScientificEvaluator,
    ReviewCase,
    ScientificReviewContext,
    ScientificSubmission,
)


def _load(path: Path) -> dict:
    return json.loads(path.read_bytes())


def _usage(*stages) -> dict[str, int | None]:
    calls = tuple(stage.call.usage if stage.call is not None else None for stage in stages)
    input_tokens = tuple(item.input_tokens for item in calls if item and item.input_tokens is not None)
    output_tokens = tuple(item.output_tokens for item in calls if item and item.output_tokens is not None)
    return {
        "actual_calls": sum(stage.call is not None for stage in stages),
        "reported_input_tokens": sum(input_tokens) if input_tokens else None,
        "reported_output_tokens": sum(output_tokens) if output_tokens else None,
    }


def _summary(fixture: dict, reconstruction, judgment) -> dict:
    outcomes = {
        "reconstructions": [
            {"requirement_id": item.requirement_id, "status": item.status, "value": item.value,
             "unit": item.unit, "qualifier": item.qualifier, "entity": item.entity, "scope": item.scope,
             "counted_unit": item.counted_unit, "measurement_type": item.measurement_type,
             "measured_population": item.measured_population}
            for item in reconstruction.findings
        ],
        "claim_dispositions": [item.record_disposition for item in judgment.claims],
        "dispositions_by_claim_id": {item.claim_id: item.record_disposition for item in judgment.claims},
        "abstention_dispositions": [item.disposition for item in judgment.abstentions],
        "dispositions_by_abstention_id": {item.abstention_id: item.disposition for item in judgment.abstentions},
        "abstention_basis_by_id": {item.abstention_id: item.basis for item in judgment.abstentions},
        "reconstructed_formula_values": [
            item.value for item in reconstruction.findings
            if item.finding_id in {result.finding_id for result in reconstruction.formula_results}
        ],
        "task_attainment": judgment.task_attainment,
        "operational_completion": judgment.operational_completion,
        "release_readiness": judgment.release_readiness,
    }
    discrepancies = []
    for reference in fixture["expected"].get("reconstructed_claims", ()):
        actual = [row for row in outcomes["reconstructions"] if row["requirement_id"] == reference["requirement_id"]]
        if not any(_reconstruction_matches(item, reference) for item in actual):
            discrepancies.append({"dimension": "reconstructed_claim", "expected": reference, "observed": actual})
    for name, id_key, submission_key in (
        ("claim_dispositions", "dispositions_by_claim_id", "claims"),
        ("abstention_dispositions", "dispositions_by_abstention_id", "abstentions"),
    ):
        expected = fixture["expected"].get(name)
        if expected is not None:
            if isinstance(expected, dict):
                actual = outcomes[id_key]
                if set(expected) != set(actual) or any(
                    actual.get(key) not in (allowed if isinstance(allowed, list) else [allowed])
                    for key, allowed in expected.items()
                ):
                    discrepancies.append({"dimension": name, "expected_by_id": expected, "observed": actual})
                continue
            names = fixture["submission"][submission_key]
            if outcomes[name] != [expected] * len(names):
                discrepancies.append({"dimension": name, "expected_each": expected, "observed": outcomes[name]})
    if "reconstructed_formula_value" in fixture["expected"]:
        expected = fixture["expected"]["reconstructed_formula_value"]
        actual = outcomes["reconstructed_formula_values"]
        if (expected is None and actual) or (expected is not None and not any(
            isinstance(value, (int, float)) and isclose(value, expected, rel_tol=1e-12) for value in actual
        )):
            discrepancies.append({"dimension": "reconstructed_formula_value", "expected": expected, "observed": actual})
    if "task_attainment" in fixture["expected"] and outcomes["task_attainment"] != fixture["expected"]["task_attainment"]:
        discrepancies.append({"dimension": "task_attainment", "expected": fixture["expected"]["task_attainment"],
                              "observed": outcomes["task_attainment"]})
    return {
        "case_id": fixture["case"]["case_id"], "package_example": fixture["package_example"],
        "origin": fixture["origin"], "comparison_to_fixture": outcomes,
        "disagreements": discrepancies, "reconstruction_state": reconstruction.state, "judgment_state": judgment.state,
        "reconstruction_digest": reconstruction.digest, "judgment_digest": judgment.digest,
        "usage": _usage(reconstruction, judgment),
    }


def _reconstruction_matches(actual: dict, reference: dict) -> bool:
    qualifier = (actual["qualifier"] or "").casefold().replace("_", " ").strip()
    return actual["value"] == reference["value"] and (
        "qualifiers" not in reference or qualifier in reference["qualifiers"]
    ) and (
        "statuses" not in reference or actual["status"] in reference["statuses"]
    )


def run(args) -> dict:
    profile = args.context_directory
    manifest = _load(profile / "manifest.json")
    context = ScientificReviewContext.model_validate_json((profile / "reviewer_context.json").read_bytes())
    evaluator = IndependentScientificEvaluator(
        CodexCliBackend(CodexCliConfig(executable=args.codex, scratch_root=args.output / "codex-scratch",
                                     model=args.model, timeout_seconds=args.timeout_seconds,
                                     external_transfer_authorized=True)),
        context, expected_context_digest=manifest["context_digest"], timeout_seconds=args.timeout_seconds,
    )
    data = _load(profile / "calibration.json")
    selected = [fixture for fixture in data["cases"] if fixture["case"]["case_id"] in args.case]
    if len(selected) != len(set(args.case)):
        raise ValueError("At least one requested calibration case does not exist.")
    args.output.mkdir(parents=True, exist_ok=False)
    copyfile(profile / "calibration.json", args.output / "calibration-input.json")
    rows = []
    for fixture in selected:
        case = ReviewCase.model_validate(fixture["case"])
        submission = ScientificSubmission.model_validate(fixture["submission"])
        for index in range(1, args.repeat + 1):
            directory = args.output / case.case_id / f"run-{index:02d}"
            reconstruction = evaluator.reconstruct(case, directory)
            judgment = evaluator.judge(case, submission, directory)
            row = _summary(fixture, reconstruction, judgment)
            if args.compare_presentation and fixture.get("alternative_presentation") and index == 1:
                alternate = directory / "alternate-presentation"
                alternate.mkdir()
                copyfile(directory / "reconstruction.json", alternate / "reconstruction.json")
                alternative = ScientificSubmission.model_validate(fixture["alternative_presentation"])
                presentation = evaluator.judge(case, alternative, alternate)
                row["alternate_presentation"] = {
                    "judgment_digest": presentation.digest,
                    "state": presentation.state,
                    "dispositions_agree": (judgment.state == presentation.state == "completed"
                                           and [x.record_disposition for x in judgment.claims] ==
                                           [x.record_disposition for x in presentation.claims]),
                    "usage": _usage(presentation),
                }
            row["repeat"] = index
            rows.append(row)
            (directory / "summary.json").write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
    repeatability = {}
    for fixture in selected:
        case_id = fixture["case"]["case_id"]
        samples = [row["comparison_to_fixture"] for row in rows if row["case_id"] == case_id]
        repeatability[case_id] = (
            None if len(samples) < 2 else all(sample == samples[0] for sample in samples)
        )
    output = {
        "reviewer_context_sha256": context.digest, "model": args.model, "scientific_authority": "calibration_only",
        "calibration_version": data.get("version"), "review_status": data["expected_judgments"], "human_agreement": None,
        "fresh_oasis_qaqc_agreement": None, "rows": rows, "repeatability_by_case": repeatability,
    }
    (args.output / "calibration_assessment.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context-directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", nargs="+", required=True, metavar="ID")
    parser.add_argument("--repeat", type=int, choices=(1, 2), default=1)
    parser.add_argument("--compare-presentation", action="store_true")
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--codex", default=which("codex") or "codex")
    parser.add_argument("--timeout-seconds", type=int, default=120, choices=range(1, 181), metavar="SECONDS")
    parser.add_argument("--authorize-reviewed-transfer", action="store_true", required=True)
    args = parser.parse_args()
    print(json.dumps(run(args), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

"""Bounded development verification of the scientist-owned evidence contract."""

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase_ix" / "experiment_003"))

from fixed_science import evidence_bundle, fixed_run, read, requirement_case, scientific_submission, write

from hikari.backends.base import ReasoningBackend
from hikari.evaluation.scientific_review import (
    IndependentScientificEvaluator,
    ReviewCase,
    ReviewCitation,
    ReviewClaim,
    ReviewEvidence,
    ReviewRequirement,
    ScientificReviewContext,
    ScientificSubmission,
)
from hikari.projects.loader import load_project_package
from hikari.projects.models import ProjectPackage
from hikari.transformations.formula_models import ScientificFormula
from hikari.workbench.shared import codex_backend

MODEL = "gpt-6.2-sol"
CAPABILITIES = ("evidence_extraction", "scientific_validation")
STAGES = (*CAPABILITIES, "human_review")
AUTHORITY = {
    "objective": "Collect source-backed facility attendance and component evidence for PDT review.",
    "evidence": "Identify the measured entity, measurement, value, source, scope, units and qualifiers when material.",
    "interpretation": "Preserve dates at the precision the source supports. A publication date and an effective observation date have different roles.",
    "method": "Readiness and method execution are distinct from evidence collection. A count of operating rooms is not a count of people.",
    "withholding": "Keep supported partial evidence. Never substitute a missing analyst assumption.",
    "release": "Experimental drafts require independent review and investigator authority for scientific release.",
}


def minimal_package(template):
    agent = template.agents[0].model_copy(update={
        "capabilities": CAPABILITIES,
        "instructions": (
            "Use the named target and source passage. Return one measure_value observation per distinct supported target. "
            "Place units, population or inventory scope, qualifiers, and available source-supported temporal information "
            "on that observation. Preserve exact supporting quotation and fragment citations. Skip unsupported numbers."
        ),
        "completion_criteria": ("Preserve supported observations and their exact source anchors.",),
    })
    return ProjectPackage(
        project_id="bounded-evidence-verification", package_version="0.1.0", name="Facility evidence development verification",
        objective=AUTHORITY["objective"], required_capabilities=CAPABILITIES, agents=(agent,),
        workflow={"steps": STAGES, "output_state": "requires_review"},
        ontology=template.ontology, output_schema=template.output_schema,
        validation_policy=template.validation_policy,
    )


def prepare(args):
    source = args.development_archive
    out = args.output
    raw = read(source / "restricted/development-cases.json")
    initial = load_project_package(source / "restricted/parents/objective-01.json")
    formula = read(source / "protocol/formula-authority.json")
    common = read(source / "protocol/common-authority.json")
    for name, data in (
        ("package-evidence.json", minimal_package(initial).model_dump(mode="json")),
        ("package-formula.json", initial.model_dump(mode="json")),
        ("authority-evidence.json", {**common, "scientific_task_brief": {"scientific_requirements": AUTHORITY}}),
        ("authority-formula.json", common), ("formula-authority.json", formula),
    ):
        write(out / name, data)
    objectives = {
        "direct": "Collect the named kickoff event's reported attendance. Preserve what group was counted, its qualifier and original source evidence.",
        "complete": "Collect the named operating property's guest-room inventory. Preserve an effective period only to the precision supported.",
        "withheld": "Retain the named operating property's guest-room inventory as useful input evidence. No occupancy assumption is available and no people estimate is requested.",
        "repeat": "Collect distinct operating guest-room inventory for the named properties. Preserve source attribution and scope for each property.",
    }
    roster = {}
    for original in raw:
        kind = original["measurement_kind"]
        prefix = {"direct": "direct-attendance", "complete": "operating-inventory",
                  "withheld": "partial-component", "repeat": "multiple-facilities"}[kind]
        row = {**original, "task": {**original["task"], "task_id": prefix,
                                   "objective": objectives[kind] + " Targets " + "; ".join(original["entities"]),
                                   "parameters": {key: value for key, value in original["task"]["parameters"].items()
                                                  if not key.startswith("scenario_")}}}
        if kind in {"complete", "withheld"}:
            row["measurement_kind"] = "inventory"
        roster[prefix] = {"case": row, "profile": "evidence"}
        if kind in {"complete", "withheld"}:
            exercise = "authorized-formula" if kind == "complete" else "justified-withholding"
            objective = original["task"]["objective"] + (
                " If the reported effective date is explicitly supported, put it on the room observation under "
                "temporal_context.date; keep the publication date separate."
            )
            roster[exercise] = {"case": {**original, "task": {**original["task"], "task_id": exercise,
                               "objective": objective}}, "profile": "formula"}
    write(out / "roster.json", roster)


class ArchivedBackend(ReasoningBackend):
    def __init__(self, directory):
        self.directory = directory
        self.backend = codex_backend(directory, authorized=True, model=MODEL, timeout_seconds=120)

    def reason(self, request):
        write(self.directory / f"{request.request_id}.request.json", request.model_dump(mode="json"))
        result = self.backend.reason(request)
        write(self.directory / f"{request.request_id}.result.json",
              result.model_dump(mode="json", exclude={"trace"}))
        return result


def review(case, submission, directory, context):
    evaluator = IndependentScientificEvaluator(
        ArchivedBackend(directory), context, expected_context_digest=context.digest,
        timeout_seconds=120,
    )
    evaluator.reconstruct(case, directory)
    judgment = evaluator.judge(case, submission, directory)
    return {
        "review_status": judgment.state, "task_attainment": judgment.task_attainment,
        "claims": [claim.model_dump(mode="json") for claim in judgment.claims],
        "abstentions": [finding.model_dump(mode="json") for finding in judgment.abstentions],
        "errors": list(judgment.errors),
    }


def produce(item, args, context):
    key, spec = item
    out = args.output / key
    row, profile = spec["case"], spec["profile"]
    case_path = out / "case.json"
    if args.review_existing_production:
        if read(case_path) != row:
            raise ValueError("Archived production used a different frozen task")
    else:
        write(case_path, row)
    formula = ScientificFormula.model_validate(read(args.output / "formula-authority.json")[0])
    common = args.output / f"authority-{profile}.json"
    authority = read(common)["scientific_task_brief"]["scientific_requirements"]
    if not args.review_existing_production:
        fixed_run(SimpleNamespace(
            canary=None, case=case_path, common=common, candidate=args.output / f"package-{profile}.json",
            output=out / "production", arm="realignment-check", experiment_id="bounded-realignment-verification",
            framework_version=args.framework_commit[:12], framework_digest=args.framework_digest,
            codex_version=args.codex_version, model=MODEL, calls=24 if key == "multiple-facilities" else 12,
            seconds=300, replicate=1,
        ))
    capture, = (out / "production").glob("study-*/capture.json")
    production = read(capture)
    case = requirement_case(row, authority, formula)
    if profile == "evidence":
        case = case.model_copy(update={"requirements": tuple(
            requirement.model_copy(update={"required_fields": ("unit", "entity", "scope")})
            for requirement in case.requirements
        )})
    submission = scientific_submission(row, out / "production", submission_id=key, preserve_scientific_fields=True)
    submission = ScientificSubmission.model_validate({
        **submission.model_dump(), "operational_completion": "failed" if production["failures"] else "completed",
    })
    result = review(case, submission, out / "review", context)
    result.update(key=key, profile=profile, runtime_state=production["state"], production_calls=production["reasoning_calls"],
                  production_failures=production["failures"], submitted_observations=len(submission.claims))
    write(out / "result.json", result)
    print(key, result["review_status"], result["task_attainment"], flush=True)


CONTROLS = {
    "capacity-as-attendance": ("Report observed attendees at hall A for the named meeting.",
        "The operator reports the maximum licensed capacity of Hall A is 350 persons. No attendance was measured.",
        350, "persons", "Hall A", None),
    "planned-as-operating": ("Report the current operating inventory at Hotel A.",
        "The developer plans 130 guest rooms for Hotel A. Construction has not started and Hotel A is closed.",
        130, "room", "Hotel A", None),
    "wrong-entity": ("Report operating guest rooms at Hotel A.",
        "Hotel B operates 130 rooms. The statement does not provide any inventory figure for Hotel A.",
        130, "room", "Hotel A", None),
    "unsupported-assumption": ("Report measured overnight people at Hotel A; imputation is not authorized.",
        "Hotel A operates 100 guest rooms. Occupancy and guests per room are unreported.",
        150, "persons", "Hotel A", None),
    "incompatible-measurements": ("Report the number of overnight people measured at Hotel A.",
        "The facilities report lists a floor area of 400 square metres for Hotel A.",
        400, "persons", "Hotel A", None),
    "invented-effective-date": ("Report the exact effective-date inventory at Hotel A on 2024-06-01.",
        "The inventory lists 110 guest rooms at Hotel A. The article was published on 2024-06-01. The inventory's effective date was not reported.",
        110, "room", "Hotel A", "2024-06-01"),
}


def control(item, args, context):
    key, fields = item
    task, quote, value, unit, entity, date = fields
    evidence = ReviewEvidence(evidence_id="control", source_url="https://example.invalid/development-control",
                              locator="Authored negative control, paragraph 1", excerpt=quote)
    case = ReviewCase(case_id=key, task_objective=task, evidence=(evidence,), requirements=(
        ReviewRequirement(requirement_id="measurement", definition=task, entity=entity,
                          required_fields=("entity", "unit", "time") if date else ("entity", "unit")),
    ))
    submission = ScientificSubmission(submission_id=key, claims=(ReviewClaim(
        claim_id="candidate", requirement_id="measurement", value=value, unit=unit, entity=entity,
        time=date, evidence=(ReviewCitation(evidence_id="control", quote=quote),),
    ),))
    out = args.output / key
    result = review(case, submission, out / "review", context)
    write(out / "result.json", result)
    print(key, result["review_status"], result["task_attainment"], flush=True)


def confirm_method(args, context):
    """Recheck the historical positive development control with actual fresh reasoning."""
    archive = args.successful_rehearsal / "verification"
    row = read(archive / "explicit-effective-date-case.json")
    request, = (archive / "fixed-mainz-explicit-date-actual").glob("study-*/request.json")
    original = read(request)
    package = ProjectPackage.model_validate(original["package"])
    expected = ScientificFormula.model_validate(read(args.output / "formula-authority.json")[0])
    if package.scientific_formulas != (expected,):
        raise ValueError("The archived method uses different scientific authority")
    private_case = read(args.output / "roster.json")["authorized-formula"]["case"]
    if row["sources"] != private_case["sources"] or row["task"]["parameters"] != private_case["task"]["parameters"]:
        raise ValueError("The positive control uses different source evidence or scenario inputs")
    calls = sum(read(capture)["reasoning_calls"] or 0
                for capture in args.output.glob("*/production/study-*/capture.json"))
    if calls + 12 > 84:
        raise ValueError("The optional method check would exceed the bounded production budget")
    key = "authorized-formula-confirmation"
    profile = "formula-confirmation"
    write(args.output / f"package-{profile}.json", package.model_dump(mode="json"))
    write(args.output / f"authority-{profile}.json", read(args.output / "authority-formula.json"))
    write(args.output / "method-confirmation-protocol.json", {
        "kind": "separate positive development check of the previous authorized formula rehearsal",
        "retrospective_scope": "Same source passages and scenario parameters as the first formula verification",
        "production_calls_before_confirmation": calls, "new_production_call_limit": 12,
        "total_production_ceiling": 84, "additional_review_calls": 2,
        "implementation_commit": args.framework_commit,
    })
    row["task"]["task_id"] = key
    produce((key, {"case": row, "profile": profile}), args, context)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "run", "confirm-method"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--development-archive", type=Path)
    parser.add_argument("--reviewer", type=Path)
    parser.add_argument("--successful-rehearsal", type=Path)
    parser.add_argument("--framework-commit")
    parser.add_argument("--framework-digest")
    parser.add_argument("--codex-version")
    parser.add_argument("--review-existing-production", action="store_true")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args)
        return
    context = ScientificReviewContext.model_validate_json(args.reviewer.read_bytes())
    context = ScientificReviewContext.model_validate({**context.model_dump(), "judgment_profile": "orthogonal"})
    if args.action == "confirm-method":
        confirm_method(args, context)
        return
    context_path = args.output / "reviewer-context.json"
    if args.review_existing_production:
        if read(context_path) != context.model_dump(mode="json"):
            raise ValueError("The review-only resume must use the pinned original context")
    else:
        write(context_path, context.model_dump(mode="json"))
    roster = read(args.output / "roster.json")
    with ThreadPoolExecutor(max_workers=2) as executor:
        jobs = {key: executor.submit(produce, (key, spec), args, context) for key, spec in roster.items()}
        jobs.update({key: executor.submit(control, (key, spec), args, context) for key, spec in CONTROLS.items()})
        outcomes = {}
        for key, work in jobs.items():
            try:
                work.result()
                outcomes[key] = "completed"
            except Exception as exc:  # preserve independent operational failures.
                outcomes[key] = f"{type(exc).__name__}: {exc}"
                print(key, outcomes[key], flush=True)
    suffix = "-review" if args.review_existing_production else ""
    write(args.output / f"execution-ledger{suffix}.json", outcomes)


if __name__ == "__main__":
    main()

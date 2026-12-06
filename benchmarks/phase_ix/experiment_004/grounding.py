"""Convert archived scientific diagnoses to scoped, value-free mutation hypotheses."""

from fixed_science import read
from run_study import atomic

from hikari.adaptation.scientific_hypotheses import (
    ScientificHypothesisTarget,
    archive_scientific_trace,
    verify_scientific_hypotheses,
)
from hikari.evaluation.scientific_review import SealedDiagnosis, SealedJudgment
from hikari.evaluation.study import canonical_digest
from hikari.projects.loader import package_digest


def _targets(judgment, diagnosis, package, task_row):
    """Offer a specific provisional extraction intervention where the sealed evidence permits one."""
    extractor = next((agent for agent in package.agents if "evidence_extraction" in agent.capabilities), None)
    if extractor is None:
        return ()
    results = []
    for feedback in diagnosis.feedback:
        claims = [cl for cl in judgment.claims if cl.requirement_id == feedback.requirement_id]
        missing = {field for cl in claims for field in cl.required_fields_missing}
        missing.update(field for cl in claims for field in cl.required_fields_unverified)
        typed_mismatch = {
            field for cl in claims for field in ("unit", "entity", "time", "scope", "qualifier")
            if getattr(cl.alignments, field) == "mismatch"
        }
        if (missing | typed_mismatch) & {"time"} or (
            task_row["measurement_kind"] == "complete"
            and feedback.requirement_id == "conditional_expected_persons"
            and not any(cl.derivation_validity == "verified" for cl in claims)
        ):
            expected = (
                "Preserve a source-attested effective observation date on its measured observation, using the field "
                "declared by the formula contract, and retain publication date separately."
            )
        elif missing or typed_mismatch:
            fields = ", ".join(sorted(missing | typed_mismatch))
            expected = f"Preserve the source-supported {fields} on the corresponding scientific observation."
        elif any(cl.evidence_support in {"unsupported", "unverifiable"} for cl in claims):
            expected = "Require an exact claimant-relevant source passage before extracting a scientific assertion."
        elif any(req.requirement_id == feedback.requirement_id and req.state in {"partial", "unattained"}
                 for req in judgment.requirements):
            expected = "Collect distinct authorized targets independently and retain evidence for each supported observation."
        else:
            continue
        results.append(ScientificHypothesisTarget(
            feedback_id=feedback.feedback_id, component="add_extraction_guidance",
            target_id=extractor.agent_id, expected_behavior=expected,
        ))
    return tuple(results)


def verified_hypotheses(study, arm, stage, package, receipt):
    archive = study.paths.archive
    parent_digest = package_digest(package)
    if parent_digest != receipt.package_digest:
        raise ValueError("Mutation hypotheses require the exact evaluated parent.")
    permitted = {}
    for row in study.dev:
        task = row["task"]["task_id"]
        cell = study.ledger["cells"][f"{stage}/{arm}/{task}"]
        if not cell.get("judgment") or cell.get("review_state") != "completed":
            continue
        judgment_path = archive / cell["judgment"]
        diagnosis_path = judgment_path.with_name("diagnosis.json")
        if not diagnosis_path.is_file() or not cell.get("capture"):
            continue
        capture_path = archive / cell["capture"]
        workflow_path = capture_path.with_name("workflow.json")
        if not workflow_path.is_file():
            continue
        judgment = SealedJudgment.model_validate_json(judgment_path.read_bytes())
        diagnosis = SealedDiagnosis.model_validate_json(diagnosis_path.read_bytes())
        if diagnosis.state != "completed":
            continue
        if receipt.judgment_digests.get(task) != judgment.digest:
            raise ValueError("The development receipt names a different scientific judgment.")
        request_file = judgment_path.with_name(f"{diagnosis.call.request_id}.request.json")
        request = read(request_file)
        if canonical_digest(request) != diagnosis.call.request_sha256:
            raise ValueError("The archived diagnostic request differs from the source-first seal.")
        archived_trace = {
            f"operation:{name}": operation
            for name, operation in read(workflow_path)["workflow"]["operations"].items()
        }
        capture = read(capture_path)
        archived_trace["runtime_status"] = {"state": capture["state"], "failures": capture["failures"]}
        if request["context"]["execution_trace"] != archived_trace:
            raise ValueError("Archived execution trace differs from the sealed diagnostic inputs.")
        trace = archive_scientific_trace(
            archive_root=archive, capture_path=capture_path, workflow_path=workflow_path, judgment=judgment,
            envelope_path=capture_path.parent.parent / "execution-envelope.json",
        )
        trace_path = judgment_path.with_name("mutation-trace.json")
        trace_data = trace.model_dump(mode="json")
        if trace_path.exists() and read(trace_path) != trace_data:
            raise ValueError("The archived trace has changed since its first hypothesis assessment.")
        atomic(trace_path, trace_data)
        assessment = verify_scientific_hypotheses(
            judgment=judgment_path, diagnosis=diagnosis_path, trace=trace, archive_root=archive,
            expected_trace_digest=trace.digest, expected_context_digest=study.context.digest,
            expected_package_digest=parent_digest, expected_task_id=task,
            targets=_targets(judgment, diagnosis, package, row),
        )
        atomic(judgment_path.with_name("hypothesis-eligibility.json"), assessment.model_dump(mode="json"))
        for item in assessment.eligible:
            operations = {}
            for target in item.authorized_targets:
                operations.setdefault(target.component, []).append(target.target_id)
            permitted[item.feedback_id] = {
                "status": item.status, "requirement": item.requirement_id,
                "operations": operations,
                "proposed_interventions": [
                    target.expected_behavior for target in item.authorized_targets
                ],
                "evidence_and_trace_grounded": True,
            }
    return permitted

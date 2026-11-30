"""Run inspected learned methods on one unseen synthetic source and a counterfactual."""

import argparse
import json
import math
from pathlib import Path

from hikari.adaptation.ledger import KnowledgeLedger
from hikari.application.services import EvidenceInput, FrozenEvidenceCorpus, ResearchApplication
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.initialization.guided import approve_workflow_candidate
from hikari.initialization.models import OnboardingMode
from hikari.initialization.service import InitializationOutcome, ProjectInitializationService
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import load_project_package, package_document
from hikari.transformations.models import RuleOperator


def save(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--actor", required=True)
    parser.add_argument("--rationale", required=True)
    parser.add_argument("--authorize-synthetic-codex", action="store_true", required=True)
    parser.add_argument("--model")
    args = parser.parse_args()
    args.workspace.mkdir(parents=True, exist_ok=False)
    candidate = load_project_package(args.candidate / "project-package.json")
    methods = {item.output_attribute_id: item for item in candidate.declarative_rules}
    fraction = methods["observed_fraction"]
    volume = methods["sample_volume_l"]
    if (
        fraction.operator is not RuleOperator.RATIO
        or fraction.input_attribute_ids != ("observed_count", "eligible_count")
        or volume.operator is not RuleOperator.UNIT_CONVERSION
        or volume.input_attribute_ids != ("sample_volume_ml",)
        or volume.output_unit not in {"liter", "litre", "L"}
    ):
        raise ValueError("The candidate did not propose the two methods covered by this probe.")
    outcome = InitializationOutcome(
        mode=OnboardingMode.DEMONSTRATION_DRIVEN, package=candidate,
        ledger=KnowledgeLedger.model_validate_json((args.candidate / "knowledge-ledger.json").read_text()),
    )
    registry = PackageLifecycleRegistry(Database(args.workspace / "lifecycle.sqlite3"))
    registry.register(candidate)
    service = ProjectInitializationService()
    for record in candidate.induced_scientific_rules:
        outcome = service.confirm_induced_rule(
            outcome, record.rule_id, actor=args.actor, rationale=args.rationale,
        )
        registry.register(outcome.package, parent_digest=outcome.parent_package_digest)
    packet = outcome.package
    approve_workflow_candidate(registry, packet, actor=args.actor, rationale=args.rationale)
    save(args.workspace / "approved-package.json", package_document(packet))
    save(args.workspace / "approved-ledger.json", outcome.ledger.model_dump(mode="json"))
    sources = (
        EvidenceInput(
            source_uri="https://synthetic.example/survey/sample-X", media_type="text/plain",
            content=(
                b"Fictional survey source for upland. Sample identifier S-X19. "
                b"Eligible count: 20. Observed count: 11. For both counts the reference population "
                b"is the eligible units of sample S-X19. The 11 observed units are a subset of those "
                b"same eligible units. Sample volume: 1650 milliliters."
            ),
            fragment_id_overrides={0: "fixture-sample-x"},
        ),
    )
    corpus = FrozenEvidenceCorpus.prepare(
        sources, preparer=args.actor, scope="One unseen upland fictional sample.",
        declaration="Fixed evidence satisfies discovery and acquisition for this development probe.",
    )
    task = ScientificTask(
        task_id="held-aside-synthetic-case", objective=packet.objective, parameters={"study_area": "upland"},
    )
    backend = CodexCliBackend(CodexCliConfig(
        scratch_root=args.workspace / "scratch", model=args.model,
        timeout_seconds=90, external_transfer_authorized=args.authorize_synthetic_codex,
    ))
    calls = []

    class TraceBackend:
        def reason(self, request):
            result = backend.reason(request)
            calls.append((request, result))
            response = result.model_dump(mode="json", exclude={"trace"})
            response["events"] = [item.event_type for item in result.trace]
            save(args.workspace / f"reasoning-{len(calls):02}.json", {
                "request": request.model_dump(mode="json"), "result": response,
            })
            return result

    app = ResearchApplication(args.workspace / "execution", extraction_backend=TraceBackend(), lifecycle_registry=registry)
    result = app.execute_fixed_evidence(
        packet, task, sources, corpus=corpus,
        run_id="induced-original", approval=ExecutionApproval.APPROVED,
    )
    save(args.workspace / "workflow.json", result.model_dump(mode="json"))
    observations = app.repository.list_observations(workflow_run_id="induced-original")
    values = {item.attribute_id: item.value for item in observations}
    expected = {
        "sample_id": "S-X19", "eligible_count": 20, "observed_count": 11,
        "sample_volume_ml": 1650, "observed_fraction": 0.55, "sample_volume_l": 1.65,
    }
    audit_rows = []
    for item in observations:
        derivation = app.repository.derivation_for_output(item.observation_id)
        checks = app.repository.validations_for(item.observation_id)
        audit_rows.append({
            "observation": item.model_dump(mode="json"),
            "validation": [check.model_dump(mode="json") for check in checks],
            "derivation": derivation.model_dump(mode="json") if derivation else None,
        })
    save(args.workspace / "observations.json", audit_rows)
    if values.keys() != expected.keys() or any(
        not math.isclose(values[field], value, rel_tol=1e-12, abs_tol=1e-12)
        if isinstance(value, float) and isinstance(values[field], (float, int))
        else values[field] != value for field, value in expected.items()
    ):
        raise ValueError(f"Observed values differ from the prespecified fixture: {values}")
    for item in observations:
        if item.attribute_id in methods and app.repository.derivation_for_output(item.observation_id) is None:
            raise ValueError("An induced field has no deterministic derivation lineage.")
        app.review.accept(item.observation_id, reviewer_id=args.actor, rationale=args.rationale)
    closed = app.resume("induced-original", human_input={"human-review": {"approved_for_review": True}})
    save(args.workspace / "workflow-after-review.json", closed.model_dump(mode="json"))
    counts = app.export(args.workspace / "export", workflow_run_id="induced-original").counts

    altered = packet.model_copy(update={
        "declarative_rules": tuple(
            rule.model_copy(update={"operator": RuleOperator.MULTIPLY}) if rule == fraction else rule
            for rule in packet.declarative_rules
        ),
        "induced_scientific_rules": tuple(
            item.model_copy(update={"confirmed_by": None, "confirmation_rationale": None})
            if item.rule_id == fraction.rule_id else item for item in packet.induced_scientific_rules
        ),
    })
    extraction = calls[0][1].structured_output
    mock = MockReasoningBackend(lambda request: extraction if request.request_id.startswith("extract-") else {
        "supported": False, "outcome": "unsupported", "reasons": ["Counterfactual is a software test."],
        "qualifiers_preserved": True, "misleading": False,
    })
    counterfactual = ResearchApplication(
        args.workspace / "counterfactual", extraction_backend=mock, allow_unregistered_experimental=True,
    )
    variant = counterfactual.execute_fixed_evidence(
        altered, task, sources, corpus=corpus, run_id="induced-counterfactual",
        approval=ExecutionApproval.EXPERIMENTAL,
    )
    revised_values = {
        item.attribute_id: item.value
        for item in counterfactual.repository.list_observations(workflow_run_id="induced-counterfactual")
    }
    save(args.workspace / "counterfactual-package.json", package_document(altered))
    save(args.workspace / "counterfactual-workflow.json", variant.model_dump(mode="json"))
    if revised_values.get("observed_fraction") != 220:
        raise ValueError("The deliberate operator change did not change the derived result as expected.")
    summary = {
        "approved_digest": result.workflow.workflow.package_digest, "original_values": values,
        "counterfactual_values": revised_values, "export_counts": counts, "actual_reasoning_calls": len(calls),
        "counterfactual_reasoning": "Replay the original extraction. Inject validation for causal inspection.",
        "review_scope": "Development operator reviewed fictional inputs. No independent adjudication.",
    }
    save(args.workspace / "summary.json", summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

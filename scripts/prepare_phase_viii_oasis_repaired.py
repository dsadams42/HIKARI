"""Reconcile the three specifically diagnosed gaps in the learned OASIS development draft."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from run_phase_vi_adaptation import write_summary
from run_phase_viii_repair import _compile

from hikari.adaptation.iterative import IterativePackageAdapter, ObjectiveRepairRequirements
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.core.capability_registry import default_capability_registry
from hikari.evaluation.study import write_study_artifact
from hikari.projects.loader import load_project_package, package_digest
from hikari.projects.models import ProjectPackage

GAP_DISPOSITIONS = {
    "qualified_count_representation": "Keep the quote and original qualifier in draft observation "
    "metadata. Withhold any exact or unqualified export of a qualified count until the investigator "
    "approves a representation.",
    "scenario_provenance_binding": "Keep the unchanged authoritative typed catalog, its learned binding, "
    "bounded analyst authorization, source compatibility checks, and pending scenario export review.",
    "unsupported-scientific-rule": "Preserve separate or partial evidence. Abstain on guest and employee "
    "addition without exact compatible disjoint addends. A publisher's combined total stays on the "
    "direct observation path.",
}


def prepare(
    parent: ProjectPackage, proposal: ProjectPackage, requirements: ObjectiveRepairRequirements,
) -> ProjectPackage:
    if {gap.capability_id for gap in proposal.capability_gaps} != GAP_DISPOSITIONS.keys():
        raise ValueError("The reviewed gap dispositions apply to this exact set of three gaps.")
    IterativePackageAdapter._validate_objective_repair(
        proposal, requirements, parent.model_dump(mode="json"), parent,
    )
    candidate = ProjectPackage.model_validate({
        **proposal.model_dump(),
        "package_version": "0.1.2-phase-viii-development-assisted",
        "capability_gaps": (),
        "extensions": {
            **proposal.extensions,
            "phase_viii_development_gap_dispositions": GAP_DISPOSITIONS,
            "phase_viii_learned_proposal_sha256": package_digest(proposal),
            "scientific_outputs_require_human_approval": True,
        },
    })
    if candidate.formula_bindings != proposal.formula_bindings or candidate.unresolved != proposal.unresolved:
        raise ValueError("The operator reassessment must preserve both the learned binding and unresolved decisions.")
    IterativePackageAdapter._validate_objective_repair(
        candidate, requirements, parent.model_dump(mode="json"), parent,
    )
    return candidate


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authoritative-parent", type=Path, required=True)
    parser.add_argument("--captured-model-response", type=Path, required=True)
    parser.add_argument("--requirements", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    parent = load_project_package(args.authoritative_parent)
    response = json.loads(args.captured_model_response.read_bytes())
    proposal = ProjectPackage.model_validate_json(response["structured_output"]["proposed_package_json"])
    candidate = prepare(parent, proposal, ObjectiveRepairRequirements.model_validate_json(args.requirements.read_bytes()))
    compiler = ProjectExecutionCompiler(default_capability_registry())
    cases = _compile(candidate, json.loads(args.cases.read_bytes()), compiler)
    args.output.mkdir(parents=True)
    write_study_artifact(args.output / "candidate.json", candidate)
    receipt = {
        "source": "operator_assisted_development_only",
        "parent_sha256": package_digest(parent),
        "model_proposal_sha256": package_digest(proposal),
        "candidate_sha256": package_digest(candidate),
        "cases": cases,
        "gap_dispositions": GAP_DISPOSITIONS,
        "formula_selectors_changed_by_operator": False,
        "scientific_review": "pending",
    }
    write_summary(args.output / "compilation-receipt.json", receipt)
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()

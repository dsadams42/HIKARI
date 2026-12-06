import json
from pathlib import Path

import pytest
from test_counterexample_induction import suite
from test_reviewed_induction import FIXTURES, reviewed_case

from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import ReasoningResult, ReasoningStatus, ValidationReport
from hikari.initialization import guided
from hikari.initialization.active_elicitation import derive_active_elicitation
from hikari.initialization.candidate_comparison import unclassified_scientific_differences
from hikari.initialization.candidate_search import _unstable_behaviors, run_candidate_search
from hikari.initialization.counterexamples import DevelopmentSuite
from hikari.initialization.hypothesis_generation import TaskCharacterization, conditioned_hypotheses
from hikari.initialization.workflow_feasibility import (
    require_candidate_workflow_review,
    review_candidate_workflow,
)
from hikari.persistence.database import Database
from hikari.projects.lifecycle import (
    InvalidPackageTransition,
    PackageLifecycleRegistry,
    PackageState,
)
from hikari.projects.loader import load_project_package, package_digest
from hikari.projects.models import ProjectPackage
from hikari.validation.models import ConstraintStatus, QuoteRequirement, ScientificValidationPolicy, ValueConstraint


def install_search(monkeypatch, proposals, *, handlers=None, rewrite=None, runtime_override=None):
    """Run the new strategy through the real guided fixture with controlled model replies."""
    seen = []
    package_builds = []

    class FixtureBackend(ReasoningBackend):
        def __init__(self, backend):
            self.backend = backend
            self.hypotheses = []

        def reason(self, request):
            seen.append(request)
            induction = request.context.get("reviewed_induction")
            if induction is None:
                reply = self.backend.reason(request)
                if runtime_override is not None and request.request_id.startswith("extract-"):
                    return runtime_override(len(self.hypotheses) - 1, reply)
                return reply
            hypothesis = induction["candidate_hypothesis"]["id"]
            if hypothesis not in self.hypotheses:
                self.hypotheses.append(hypothesis)
            index = self.hypotheses.index(hypothesis)
            policy = proposals[index]
            if handlers is not None:
                handlers(index)
            if policy == "failure":
                return ReasoningResult(
                    status=ReasoningStatus.FAILED, errors=("Injected design failure.",),
                    validation=ValidationReport(valid=False, errors=("Injected design failure.",)),
                )
            reply = self.backend.reason(request)
            payload = reply.structured_output
            if payload is not None and policy is not None:
                payload = {**payload, "collection_policy": {"max_rounds": policy, "max_requests": 8}}
            return reply.model_copy(update={"structured_output": payload})

    def reviewed(*, research_provider, design_replay, research_scope, research_refresh_of, **kwargs):
        original_build = kwargs["build"]

        def build(backend, version):
            outcome = original_build(backend, version)
            package_builds.append(outcome.package.package_version)
            return rewrite(version, outcome) if rewrite is not None else outcome

        return run_candidate_search(
            **{**kwargs, "build": build, "backend": FixtureBackend(kwargs["backend"])},
            population_size=len(proposals),
        )

    monkeypatch.setattr(guided, "run_design_review", reviewed)
    return seen, package_builds


def run_search(tmp_path, *, corpus=None, revise=False, cases=None, confirm_fields=False):
    return reviewed_case(
        tmp_path, revise=revise, premature_clearance=True, methods_require_collection=False,
        development_suite=(cases or suite(), corpus or FIXTURES / "station-replay.json"), confirm_fields=confirm_fields,
    )


def archive(tmp_path):
    return json.loads((tmp_path / "candidate" / "candidate-archive.json").read_text(encoding="utf-8"))


def test_guided_build_dispatches_candidate_competition_through_the_normal_entry_point(tmp_path):
    package, calls, review = reviewed_case(
        tmp_path, premature_clearance=True, methods_require_collection=False, candidate_population=2,
        development_suite=(suite(), FIXTURES / "station-replay.json"),
    )
    result = archive(tmp_path)

    assert calls.count("research") == 1
    assert calls.count("design") == 4
    assert len(result["families"]) == 2
    assert package.extensions["candidate_development_inputs"] == result["development_inputs"]
    modified = package.model_copy(update={"extensions": {
        **package.extensions, "candidate_development_inputs": {
            **result["development_inputs"], "corpus_sha256": "a" * 64,
        },
    }})
    with pytest.raises(ValueError, match="stale"):
        require_candidate_workflow_review(modified, review_candidate_workflow(package)["digest"])
    assert result["selected_package_digest"] == package_digest(package)
    assert review["status"] == "ready_for_scientist"
    assert require_candidate_workflow_review(package, review_candidate_workflow(package)["digest"])


def test_conditioned_search_records_supported_hypotheses_and_compiled_configurations(tmp_path):
    reviewed_case(
        tmp_path, premature_clearance=True, methods_require_collection=False, candidate_population=2,
        hypothesis_strategy="task_conditioned",
        development_suite=(suite(), FIXTURES / "station-replay.json"),
    )
    result = archive(tmp_path)
    assert result["hypothesis_strategy"] == "task_conditioned"
    assert result["task_characterization"]["evidence_route"] == "replay"
    first, second = [family["hypothesis"] for family in result["families"]]
    assert (first["id"], second["id"]) == ("single-pass-discovery", "field-targeted-discovery")
    assert "information_acquisition" in second["capabilities"]
    assert first["components"] != second["components"]
    assert all(family["attempts"][-1]["configuration_digest"] for family in result["families"])


def test_fixed_input_competition_exercises_local_runtime_without_queries(tmp_path):
    cases = suite().model_dump(mode="json")
    cases["cases"] = cases["cases"][:1]
    cases["cases"][0]["task"] = {"fixed_source_uris": ["https://station.example/temperature"]}
    cases["cases"][0]["accepted_stop_reasons"] = ["single_pass"]
    _, _, review = reviewed_case(
        tmp_path, revise=False, premature_clearance=True, methods_require_collection=False,
        evidence_route="local", candidate_population=2, hypothesis_strategy="task_conditioned",
        development_suite=(DevelopmentSuite.model_validate_json(json.dumps(cases)), FIXTURES / "station-replay.json"),
    )
    result = archive(tmp_path)
    assert result["environment"] == "frozen_fixed_input_development_replay"
    assert result["families"][0]["hypothesis"]["id"] == "direct-local-analysis"
    assert review["status"] == "ready_for_scientist"
    assert result["families"][0]["attempts"][0]["development"]["cases"][0]["provider_requests"] == 0


def test_selected_contrast_changes_the_two_hypothesis_population_for_a_local_derivation():
    task = TaskCharacterization(
        evidence_route="local", reviewed_capabilities=("evidence_extraction", "deterministic_transformation"),
        conditional_requirement_ids=("compatible-interval",), open_scientific_issue_ids=(),
        complete_rows=False, example_ids=("demonstration-1",), output_formats=("csv",), supervision_modalities=(),
    )
    control = conditioned_hypotheses(task)
    conditioned = conditioned_hypotheses(task.model_copy(update={"supervision_modalities": ("contrast",)}))
    assert [item.id for item in control[:2]] == ["explicit-derivation", "scope-guarded-derivation"]
    assert [item.id for item in conditioned[:2]] == ["explicit-derivation", "verified-derivation"]
    assert conditioned[1].capabilities == ("deterministic_transformation",)
    assert "episode:demonstration-1" in conditioned[1].motivators
    assert "supervision:contrast" in conditioned[1].motivators


def test_graded_duplicate_verdicts_include_repeat_frequencies():
    completed = {"status": "completed", "correct_coverage": 1, "appropriate_abstention": None,
                 "incorrect_abstention": 0, "integrity_failures": []}
    failed = {**completed, "status": "technical_failure", "correct_coverage": None, "incorrect_abstention": None}
    entries = [{"development": {
        "cases": [{"passed": False, "failures": [{"code": "execution_unavailable"}]}],
        "scientific_evaluation": {"cases": [{"replicates": repeats}]},
    }} for repeats in ([completed, completed, failed], [failed, completed, failed])]
    assert _unstable_behaviors({"same": entries}, graded=False) == []
    assert _unstable_behaviors({"same": entries}, graded=True) == ["same"]


def test_unclassified_material_differences_flag_only_viable_candidates():
    comparison = {"pairwise": [{
        "candidate_ids": ["first", "second"],
        "components": {
            "G": [{"field": "workflow", "classification": "unclassified"}],
            "R": [{"field": "induced_scientific_rules", "classification": "unclassified"}],
            "V": [{"field": "validation_policy", "classification": "scientific"}],
        },
    }]}
    assert unclassified_scientific_differences(comparison, {"first", "second"}) == [
        {"candidate_ids": ["first", "second"], "component": "R", "field": "induced_scientific_rules"}
    ]
    assert unclassified_scientific_differences(comparison, {"first"}) == []


def test_competition_executes_candidates_under_one_rubric_and_returns_the_reviewed_winner(tmp_path, monkeypatch):
    mutable_corpus = tmp_path / "source.json"
    mutable_corpus.write_bytes((FIXTURES / "station-replay.json").read_bytes())
    seen, versions = install_search(
        monkeypatch, (None, 3),
        handlers=lambda index: mutable_corpus.write_bytes(b"changed after snapshot") if index == 0 else None,
    )
    package, _, review = run_search(tmp_path, corpus=mutable_corpus)
    result = archive(tmp_path)
    finalists = [family["attempts"][-1] for family in result["families"]]

    assert len(set(versions)) == 2
    # A cited temperature-only case does not require a complete multi-field row.
    assert [draft["development"]["passed_cases"] for draft in finalists] == [2, 3]
    assert [draft["decision"] for draft in finalists] == ["ineligible", "selected"]
    assert result["selected_package_digest"] == package_digest(package)
    assert review == package.extensions["induction_design_review"]
    assert require_candidate_workflow_review(package, review_candidate_workflow(package)["digest"])
    assert result["status"] == "selected"
    comparison = result["configuration_comparison"]
    assert [record["candidate_id"] for record in comparison["representatives"]] == [
        draft["candidate_id"] for draft in finalists
    ]
    for draft, record in zip(finalists, comparison["representatives"], strict=True):
        assert set(record["components"]) == set("G K R P V".split())
        assert set(draft["component_digests"]) == set(record["components"])
        assert draft["configuration_digest"] == record["configuration_digest"]
        assert record["components"]["G"]["operations"]
        assert record["components"]["K"]["knowledge_rules"]
        assert record["components"]["V"]["validation_policy"]
    differences, = comparison["pairwise"]
    assert {change["field"]: change["classification"] for change in differences["components"]["P"]}[
        "collection_policy"
    ] == "operational"
    assert differences["scientific_differences"] == []
    assert sum(request.request_id.startswith("methods-") for request in seen) == 1
    assert (tmp_path / "candidate" / finalists[1]["package_artifact"]).is_file()
    for draft in finalists:
        ledger = json.loads((tmp_path / "candidate" / draft["ledger_artifact"]).read_text(encoding="utf-8"))
        assert ledger["project_id"] == "stations"
        assert all(draft["package_version"] in item["project_package_versions"] for item in ledger["assertions"])
    assert (tmp_path / "candidate" / result["families"][1]["trace_artifact"]).is_file()

    outgoing = "\n".join(
        request.model_dump_json() for request in seen
        if request.request_id.startswith(("formulation-", "methods-", "critique-"))
    )
    assert "https://station.example/conductance" not in outgoing
    assert "temperature 12 C" not in outgoing
    assert '"value":65' not in outgoing

    lifecycle = PackageLifecycleRegistry(Database(tmp_path / "lifecycle.sqlite3"))
    assert lifecycle.register(package).state is PackageState.CANDIDATE
    with pytest.raises(InvalidPackageTransition):
        lifecycle.freeze_for_evaluation(package_digest(package), actor="Scientist", rationale="Confirm evaluation.")


def test_duplicate_configuration_is_archived_without_claiming_an_alternative(tmp_path, monkeypatch):
    def rename(version, outcome):
        return outcome.model_copy(update={"package": outcome.package.model_copy(update={"name": f"Draft {version}"})})

    install_search(monkeypatch, (3, 3), rewrite=rename)
    package, _, _ = run_search(tmp_path)
    result = archive(tmp_path)
    first, second = [family["attempts"][0] for family in result["families"]]

    assert first["package_digest"] != second["package_digest"]
    assert first["behavior_digest"] == second["behavior_digest"]
    assert first["configuration_digest"] == second["configuration_digest"]
    assert len(result["configuration_comparison"]["representatives"]) == 1
    assert second["decision"] == "duplicate"
    assert second["duplicate_of"] == first["candidate_id"]
    assert result["selected_package_digest"] == package_digest(package)
    assert result["active_elicitation"] == {"status": "no_comparable_alternatives", "questions": []}


def test_failed_design_is_archived_and_does_not_prevent_selection(tmp_path, monkeypatch):
    install_search(monkeypatch, ("failure", 3))
    package, _, _ = run_search(tmp_path)
    result = archive(tmp_path)

    failed = result["families"][0]["attempts"][0]
    assert failed["decision"] == "design_failed"
    assert failed["diagnostic"]
    assert result["selected_package_digest"] == package_digest(package)


def test_different_budget_policies_with_equal_observed_results_surface_ambiguity(tmp_path, monkeypatch):
    cases = suite()
    cases = cases.model_copy(update={"cases": cases.cases[:2]})
    install_search(monkeypatch, (3, 4))
    with pytest.raises(ValueError, match="ambiguity"):
        run_search(tmp_path, cases=cases)
    result = archive(tmp_path)
    first, second = [family["attempts"][0] for family in result["families"]]

    assert [draft["decision"] for draft in (first, second)] == ["retained", "retained"]
    assert first["behavior_digest"] != second["behavior_digest"]
    assert result["status"] == "scientific_ambiguity"
    assert result["ambiguity_kind"] == "indistinguishable_on_development"
    assert result["selected_package_digest"] is None
    assert not (tmp_path / "candidate" / "project-package.json").exists()
    elicitation = result["active_elicitation"]
    assert elicitation["status"] == "questions_available"
    question, = elicitation["questions"]
    assert question["dimension"] == "acquisition_budget"
    assert question["scope"] == {"project_id": "stations"}
    assert question["scientific_impact"] == "operational"
    assert question["expert_effort"] == "policy_choice"
    assert [item["candidate_ids"] for item in question["alternatives"]] == [
        [first["candidate_id"]], [second["candidate_id"]],
    ]
    assert [item["decision"] for item in question["alternatives"]] == [
        {"max_rounds": 3, "max_requests": 8}, {"max_rounds": 4, "max_requests": 8},
    ]
    assert question["probe_intent"]["kind"] == "stopping_boundary"
    assert question["probe_intent"]["reference_status"] == "required"


def test_evidence_admissibility_questions_precede_acquisition_budget_questions(tmp_path, monkeypatch):
    def require_citation(version, outcome):
        package = outcome.package
        policy = package.validation_policy.model_copy(update={"minimum_evidence_fragments": version})
        return outcome.model_copy(update={"package": package.model_copy(update={"validation_policy": policy})})

    cases = suite()
    cases = cases.model_copy(update={"cases": cases.cases[:2]})
    install_search(monkeypatch, (3, 4), rewrite=require_citation)
    with pytest.raises(ValueError, match="ambiguity"):
        run_search(tmp_path, cases=cases)

    questions = archive(tmp_path)["active_elicitation"]["questions"]
    assert [question["dimension"] for question in questions] == ["evidence_sufficiency", "acquisition_budget"]
    assert questions[0]["scientific_impact"] == "evidence_admissibility"
    assert [item["decision"]["minimum_evidence_fragments"] for item in questions[0]["alternatives"]] == [0, 1]


def test_cost_cannot_select_a_passing_candidate_with_an_unresolved_scientific_difference(tmp_path, monkeypatch):
    def change_range(version, outcome):
        if version == 0:
            return outcome
        package = outcome.package
        constraint = ValueConstraint(
            constraint_id="temperature-floor", attribute_id="temperature", minimum=-100,
            status=ConstraintStatus.TENTATIVE,
        )
        validation = package.validation_policy.model_copy(update={"constraints": (constraint,)})
        return outcome.model_copy(update={"package": package.model_copy(update={"validation_policy": validation})})

    install_search(monkeypatch, (3, 3), rewrite=change_range)
    with pytest.raises(ValueError, match="ambiguity"):
        run_search(tmp_path)

    result = archive(tmp_path)
    first, second = [family["attempts"][0] for family in result["families"]]
    assert all(draft["development"]["supports_clearance"] for draft in (first, second))
    assert first["configuration_size"]["rules"] < second["configuration_size"]["rules"]
    assert result["frontier"] == [first["candidate_id"]]
    assert result["ambiguity_kind"] == "unresolved_scientific_assumptions"
    assert result["selected_package_digest"] is None
    assert not (tmp_path / "candidate" / "project-package.json").exists()
    question, = result["active_elicitation"]["questions"]
    assert question["dimension"] == "value_constraints"
    assert question["scope"] == {"project_id": "stations", "attribute_id": "temperature"}
    assert [choice["candidate_ids"] for choice in question["alternatives"]] == [
        [first["candidate_id"]], [second["candidate_id"]],
    ]
    difference, = result["configuration_comparison"]["pairwise"][0]["scientific_differences"]
    assert difference["component"] == "V"
    assert difference["question_id"] == question["question_id"]


def test_completion_question_names_the_task_case_and_groups_equivalent_field_sets():
    base = load_project_package(Path(__file__).parents[2] / "examples" / "projects" / "environmental-monitoring.json")

    def candidate(*survey_fields):
        return ProjectPackage.model_validate({
            **base.model_dump(),
            "required_capabilities": (*base.required_capabilities, "coverage_assessment",
                                      "information_discovery", "information_acquisition"),
            "coverage_objective": {"required_attributes": ["temperature_c"]},
            "collection_policy": {
                "max_rounds": 3, "max_requests": 8,
                "completion_rules": [
                    {"case_values": ["survey"], "required_fields": survey_fields},
                    {"case_values": ["audit"], "required_fields": ["temperature_c"]},
                ],
            },
            "extensions": {**base.extensions, "demonstration_scope": {"fields": ["mode"], "cases": [
                {"values": ["survey"], "demonstration_ids": ["demo-survey"]},
                {"values": ["audit"], "demonstration_ids": ["demo-audit"]},
            ]}},
        })

    result = derive_active_elicitation((
        ("temperature", candidate("temperature_c")),
        ("both", candidate("temperature_c", "station_id")),
        ("both-reordered", candidate("station_id", "temperature_c")),
    )).model_dump(mode="json", exclude_none=True)

    question, = result["questions"]
    assert question["dimension"] == "row_completion"
    assert question["scope"]["task_binding"] == {"mode": "survey"}
    assert [alternative["candidate_ids"] for alternative in question["alternatives"]] == [
        ["temperature"], ["both", "both-reordered"],
    ]
    assert [alternative["decision"] for alternative in question["alternatives"]] == [
        {"sufficient_field_sets": [["temperature_c"]]},
        {"sufficient_field_sets": [["station_id", "temperature_c"]]},
    ]
    follow_up = derive_active_elicitation((
        ("single", base), ("complete", candidate("temperature_c")),
    )).model_dump(mode="json", exclude_none=True)
    question, = follow_up["questions"]
    assert question["dimension"] == "follow_up_policy"
    assert question["expert_effort"] == "example_annotation"
    assert [alternative["decision"] for alternative in question["alternatives"]] == [
        {"complete_row_follow_up": False}, {"complete_row_follow_up": True},
    ]


def test_a_quote_disagreement_scopes_the_question_to_the_affected_field():
    base = load_project_package(Path(__file__).parents[2] / "examples" / "projects" / "environmental-monitoring.json")
    policy = ScientificValidationPolicy(policy_id="quoted-evidence", version="1.0.0", quote_requirements=(
        QuoteRequirement(attribute_id="temperature_c", require_literal_value=True),
    ))
    strict = base.model_copy(update={"validation_policy": policy})

    result = derive_active_elicitation((("standard", base), ("quoted", strict))).model_dump(mode="json", exclude_none=True)

    question, = result["questions"]
    assert question["dimension"] == "evidence_quotation"
    assert question["scope"] == {"project_id": "environmental-monitoring", "attribute_id": "temperature_c"}
    assert [alternative["decision"] for alternative in question["alternatives"]] == [
        {"quote_requirement": "none"}, {"quote_requirement": "literal_value"},
    ]


def test_no_clearing_candidate_keeps_a_review_that_still_blocks_approval(tmp_path, monkeypatch):
    install_search(monkeypatch, (None, None))
    package, _, review = run_search(tmp_path)

    assert archive(tmp_path)["status"] == "no_admissible_candidate"
    assert review["status"] == "blocked"
    with pytest.raises(ValueError, match="blocked"):
        require_candidate_workflow_review(package, review_candidate_workflow(package)["digest"])


def test_a_family_can_reflect_on_replay_failure_and_keep_its_parent_in_the_archive(tmp_path, monkeypatch):
    install_search(monkeypatch, (None, 3))
    package, _, _ = run_search(tmp_path, revise=True)
    families = archive(tmp_path)["families"]
    original, revision = families[0]["attempts"]

    assert revision["parent_id"] == original["candidate_id"]
    assert original["development"]["passed_cases"] == 2
    assert revision["development"]["passed_cases"] == 3
    assert revision["decision"] == "selected"
    assert package.collection_policy.max_rounds == 3
    assert families[1]["attempts"][0]["duplicate_of"] == revision["candidate_id"]


def test_disagreement_between_duplicate_runs_blocks_selection(tmp_path, monkeypatch):
    def inconsistent(index, reply):
        if index == 0 and reply.structured_output:
            structured = {"observations": [
                {**item, "value_json": "999"} for item in reply.structured_output["observations"]
            ]}
            return reply.model_copy(update={"structured_output": structured})
        return reply

    install_search(monkeypatch, (3, 3), runtime_override=inconsistent)
    package, _, review = run_search(tmp_path)
    result = archive(tmp_path)

    matching = [family["attempts"][0] for family in result["families"]]
    assert result["stop_reason"] == "inconsistent_duplicate_evaluation"
    assert result["unstable_behaviors"] == [matching[0]["behavior_digest"]]
    assert matching[1]["decision"] == "unstable"
    assert result["selected_package_digest"] is None
    assert review["status"] == "blocked"
    with pytest.raises(ValueError, match="blocked"):
        require_candidate_workflow_review(package, review_candidate_workflow(package)["digest"])


def test_a_passing_draft_must_preserve_the_confirmed_output_contract(tmp_path, monkeypatch):
    from hikari.projects.output_design import OUTPUT_DESIGN_KEY

    def drop_confirmed_design(version, outcome):
        if version != 0:
            return outcome
        extensions = {key: value for key, value in outcome.package.extensions.items() if key != OUTPUT_DESIGN_KEY}
        return outcome.model_copy(update={"package": outcome.package.model_copy(update={"extensions": extensions})})

    install_search(monkeypatch, (3, 3), rewrite=drop_confirmed_design)
    package, _, _ = run_search(tmp_path, confirm_fields=True)
    result = archive(tmp_path)

    first, second = [family["attempts"][0] for family in result["families"]]
    assert first["development"]["supports_clearance"]
    assert first["decision"] == "ineligible"
    assert second["decision"] == "selected"
    assert all(field["required"] for field in package.extensions[OUTPUT_DESIGN_KEY]["fields"])


def test_runtime_visible_configuration_text_prevents_deduplication(tmp_path, monkeypatch):
    def change_runtime_description(version, outcome):
        package = outcome.package
        schema = package.output_schema
        fields = schema["properties"]
        updated = {**schema, "properties": {
            **fields, "temperature": {**fields["temperature"], "description": f"Treatment-specific scope {version}"},
        }}
        return outcome.model_copy(update={"package": package.model_copy(update={"output_schema": updated})})

    cases = suite()
    cases = cases.model_copy(update={"cases": cases.cases[:2]})
    install_search(monkeypatch, (3, 3), rewrite=change_runtime_description)
    with pytest.raises(ValueError, match="ambiguity"):
        run_search(tmp_path, cases=cases)
    result = archive(tmp_path)
    first, second = [family["attempts"][0] for family in result["families"]]
    assert first["behavior_digest"] != second["behavior_digest"]
    assert result["active_elicitation"] == {"status": "no_typed_disagreement", "questions": []}


def test_characterization_recognizes_every_named_product_format(tmp_path):
    from hikari.demonstrations.ingestion import ingest_collection
    from hikari.initialization.elicitation_models import ScientificTaskBrief
    from hikari.initialization.hypothesis_generation import characterize_task

    reviewed_case(tmp_path, premature_clearance=True, methods_require_collection=False)
    brief = ScientificTaskBrief.model_validate_json((tmp_path / "candidate" / "scientific-task-brief.json").read_bytes())
    corpus = tmp_path / "bundle"
    example = corpus / "one"
    example.mkdir(parents=True)
    (example / "input.json").write_text("{}", encoding="utf-8")
    (example / "table.csv").write_text("value\n1\n", encoding="utf-8")
    (example / "report.md").write_text("Historical report.", encoding="utf-8")
    (example / "products.json").write_text(json.dumps({"products": [
        {"name": "table", "path": "table.csv", "kind": "table"},
        {"name": "report", "path": "report.md", "kind": "report"},
    ]}), encoding="utf-8")
    collection = ingest_collection(corpus, tmp_path / "ingestion")

    result = characterize_task(brief, collection)
    assert result.output_formats == ("csv", "md")
    assert len(result.example_ids) == 1

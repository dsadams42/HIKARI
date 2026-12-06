from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import AgentDefinition, ExecutionBudget, ReasoningRequest
from hikari.multilingual.models import LanguageCandidate, LanguageIdentification
from hikari.multilingual.testing import FakeTranslationProvider
from hikari.projects.models import (
    KnowledgeStatus,
    LanguagePolicy,
    ProjectPackage,
    UnsupportedLanguageAction,
)
from hikari.workflow.models import WorkflowState


class ScriptDetector:
    detector_id = "script-fixture"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def identify(self, text: str, *, candidate_languages=()):  # type: ignore[no-untyped-def]
        del candidate_languages
        self.calls.append(text)
        language = "ru" if any("а" <= char.lower() <= "я" for char in text) else "es"
        digest = hashlib.sha256(text.encode()).hexdigest()[:16]
        return LanguageIdentification(
            identification_id=f"fixture-{digest}",
            fragment_id=f"fixture-fragment-{digest}",
            detected_language=language,
            candidates=(
                LanguageCandidate(
                    language=language,
                    score=1.0,
                    score_description="deterministic script fixture",
                ),
            ),
            detector_id=self.detector_id,
            detector_version="1.0",
        )


def _package() -> ProjectPackage:
    capabilities = (
        "language_identification",
        "evidence_translation",
        "evidence_extraction",
    )
    return ProjectPackage(
        package_version="0.2.0",
        project_id="multilingual-stations",
        name="Multilingual station evidence",
        objective="Extract station concentrations in English.",
        required_capabilities=capabilities,
        ontology={"entity_types": ["station"]},
        output_schema={
            "type": "object",
            "properties": {"concentration": {"type": "number"}},
            "additionalProperties": False,
        },
        agents=(
            AgentDefinition(
                agent_id="multilingual-extractor",
                purpose="Extract supported station observations.",
                instructions="Use original evidence and literal translations.",
                capabilities=capabilities,
                completion_criteria=("Return draft observations.",),
            ),
        ),
        workflow={
            "steps": [
                "language_identification",
                "evidence_translation",
                "evidence_extraction",
                "human_review",
            ]
        },
        language_policy=LanguagePolicy(
            working_language="en",
            output_language="en",
            expected_source_languages=("es", "ru"),
            allowed_routes=(("es", "en"), ("ru", "en")),
            protected_terms=("STATION-12", "STATION-14"),
            knowledge_status=KnowledgeStatus.EXPLICITLY_PROVIDED,
        ),
    )


def _backend(seen: list[ReasoningRequest] | None = None) -> MockReasoningBackend:
    response: dict[str, object] = {
            "observations": [
                {
                    "observation_id": "obs-es",
                    "entity_id": "station-12",
                    "entity_type": "station",
                    "entity_label": "STATION-12",
                    "attribute_id": "concentration",
                    "value_json": "12",
                    "unit": "mg/L",
                    "evidence_fragment_ids": ["fragment-es"],
                    "missing_reason": "",
                    "conflict_group": "",
                    "geographic_context_json": "{}",
                },
                {
                    "observation_id": "obs-ru",
                    "entity_id": "station-14",
                    "entity_type": "station",
                    "entity_label": "STATION-14",
                    "attribute_id": "concentration",
                    "value_json": "14",
                    "unit": "mg/L",
                    "evidence_fragment_ids": ["fragment-ru"],
                    "missing_reason": "",
                    "conflict_group": "",
                    "geographic_context_json": "{}",
                },
            ]
        }
    if seen is None:
        return MockReasoningBackend(response)

    def capture(request: ReasoningRequest) -> dict[str, object]:
        seen.append(request)
        return response

    return MockReasoningBackend(capture)


def _evidence() -> tuple[EvidenceInput, ...]:
    return (
        EvidenceInput(
            source_uri="synthetic://station/es",
            media_type="text/plain",
            content="STATION-12 informó 12 mg/L.".encode(),
            fragment_id_overrides={0: "fragment-es"},
        ),
        EvidenceInput(
            source_uri="synthetic://station/ru",
            media_type="text/plain",
            content="STATION-14 сообщил 14 mg/L.".encode(),
            fragment_id_overrides={0: "fragment-ru"},
        ),
    )


def test_multilingual_workflow_resumes_without_duplicate_translation(tmp_path: Path) -> None:
    detector = ScriptDetector()
    provider = FakeTranslationProvider(
        {
            ("es", "en"): "STATION-12 reported 12 mg/L.",
            ("ru", "en"): "STATION-14 reported 14 mg/L.",
        }
    )
    started = ResearchApplication(
        tmp_path,
        extraction_backend=_backend(),
        language_detector=detector,
        translation_provider=provider,
        allow_unregistered_experimental=True,
    ).execute_local(
        _package(),
        ScientificTask(
            task_id="multilingual-task",
            objective="Extract concentrations.",
            parameters={},
        ),
        _evidence(),
        run_id="multilingual-run",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=ExecutionBudget(max_reasoning_calls=2, max_tool_calls=10),
        max_operations=3,
    )
    assert started.workflow.state is WorkflowState.PARTIALLY_COMPLETED

    restarted_detector = ScriptDetector()
    restarted_provider = FakeTranslationProvider(
        {
            ("es", "en"): "STATION-12 reported 12 mg/L.",
            ("ru", "en"): "STATION-14 reported 14 mg/L.",
        }
    )
    extraction_requests: list[ReasoningRequest] = []
    restarted = ResearchApplication(
        tmp_path,
        extraction_backend=_backend(extraction_requests),
        language_detector=restarted_detector,
        translation_provider=restarted_provider,
        allow_unregistered_experimental=True,
    )
    awaiting_review = restarted.resume("multilingual-run")
    assert awaiting_review.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert restarted_detector.calls == []
    assert restarted_provider.calls == []
    assert len(extraction_requests) == 1
    multilingual_context = extraction_requests[0].context["multilingual_evidence"]
    assert multilingual_context[0]["original_fragment"]["content"].startswith("STATION-12")
    assert multilingual_context[0]["literal_translation"]["literal_text"] == "STATION-12 reported 12 mg/L."

    observations = {
        item.extensions["model_local_observation_id"]: item for item in restarted.observations()
    }
    assert observations["obs-es"].translation_record_ids
    assert observations["obs-ru"].translation_record_ids
    es_lineage = restarted.repository.reconstruct_lineage(observations["obs-es"].observation_id)
    assert es_lineage.evidence_fragment_ids == ("fragment-es",)
    assert len(es_lineage.translation_ids) == 1
    translation = restarted.repository.get_translation(es_lineage.translation_ids[0])
    assert translation.literal_text == "STATION-12 reported 12 mg/L."
    assert translation.fragment_id == "fragment-es"

    with restarted.repository.database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM language_identifications").fetchone()[0] == 2
        assert connection.execute("SELECT count(*) FROM translations").fetchone()[0] == 2


def test_multilingual_package_reports_capability_gap_without_runtime_services(tmp_path: Path) -> None:
    application = ResearchApplication(
        tmp_path,
        extraction_backend=_backend(),
        allow_unregistered_experimental=True,
    )
    with pytest.raises(ValueError, match="evidence_translation.*unavailable"):
        application.execute_local(
            _package(),
            ScientificTask(task_id="missing-language-runtime", objective="Extract.", parameters={}),
            _evidence(),
            run_id="missing-language-runtime",
            approval=ExecutionApproval.EXPERIMENTAL,
        )


def test_abstained_foreign_fragment_is_not_sent_to_extraction(tmp_path: Path) -> None:
    class ArabicDetector(ScriptDetector):
        def identify(self, text: str, *, candidate_languages=()):  # type: ignore[no-untyped-def]
            result = super().identify(text, candidate_languages=candidate_languages)
            return result.model_copy(update={"detected_language": "ar"})

    seen: list[ReasoningRequest] = []

    def capture_empty(request: ReasoningRequest) -> dict[str, object]:
        seen.append(request)
        return {
            "observations": [
                {
                    "observation_id": "hallucinated-ar",
                    "entity_id": "station-ar",
                    "entity_type": "station",
                    "entity_label": "station-ar",
                    "attribute_id": "concentration",
                    "value_json": "99",
                    "unit": "mg/L",
                    "evidence_fragment_ids": ["fragment-ar"],
                    "missing_reason": "",
                    "conflict_group": "",
                    "geographic_context_json": "{}",
                }
            ]
        }
    package = _package().model_copy(
        update={
            "language_policy": LanguagePolicy(
                working_language="en",
                expected_source_languages=("ar",),
                unsupported_language_action=UnsupportedLanguageAction.ABSTAIN,
            )
        }
    )
    evidence = (
        EvidenceInput(
            source_uri="synthetic://station/ar",
            media_type="text/plain",
            content="قيمة علمية".encode(),
            fragment_id_overrides={0: "fragment-ar"},
        ),
    )
    application = ResearchApplication(
        tmp_path,
        extraction_backend=MockReasoningBackend(capture_empty),
        language_detector=ArabicDetector(),
        translation_provider=FakeTranslationProvider({}),
        allow_unregistered_experimental=True,
    )
    execution = application.execute_local(
        package,
        ScientificTask(task_id="abstain-task", objective="Extract.", parameters={}),
        evidence,
        run_id="abstain-run",
        approval=ExecutionApproval.EXPERIMENTAL,
        max_operations=10,
    )
    assert execution.workflow.state is WorkflowState.PARTIALLY_COMPLETED
    assert any(
        record.state is WorkflowState.TERMINAL_FAILURE
        and "unavailable evidence fragments" in (record.error or "")
        for record in execution.workflow.operations.values()
    )
    assert seen[0].context["evidence_fragments"] == []
    assert seen[0].context["multilingual_evidence"] == []
    assert application.observations() == ()


def test_untranslated_evidence_is_supplied_once_to_extraction(tmp_path: Path) -> None:
    seen: list[ReasoningRequest] = []

    def capture(request: ReasoningRequest) -> dict[str, object]:
        seen.append(request)
        return {"observations": []}

    template = _package()
    capabilities = ("evidence_extraction",)
    package = template.model_copy(update={
        "required_capabilities": capabilities,
        "language_policy": None,
        "workflow": {"steps": ["evidence_extraction", "human_review"]},
        "agents": (template.agents[0].model_copy(update={"capabilities": capabilities}),),
    })
    evidence_text = "The station reported a concentration of 19 mg/L."
    application = ResearchApplication(
        tmp_path, extraction_backend=MockReasoningBackend(capture), allow_unregistered_experimental=True,
    )
    application.execute_local(
        package, ScientificTask(task_id="source-task", objective="Extract observed concentrations.", parameters={}),
        (EvidenceInput(
            source_uri="synthetic://concentration/report", media_type="text/plain",
            content=evidence_text.encode(), fragment_id_overrides={0: "original-fragment"},
        ),), run_id="source-run", approval=ExecutionApproval.EXPERIMENTAL,
    )

    request, = seen
    original, = request.context["evidence_fragments"]
    assert original["fragment_id"] == "original-fragment"
    assert original["content"] == evidence_text
    assert request.context["multilingual_evidence"] == []

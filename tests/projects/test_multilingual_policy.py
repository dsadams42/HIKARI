from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.core.contracts import AgentDefinition
from hikari.projects.models import (
    KnowledgeStatus,
    LanguagePolicy,
    ProjectPackage,
    TranslationScope,
    UnsupportedLanguageAction,
)


def _package(policy: LanguagePolicy | None) -> ProjectPackage:
    capabilities = ["evidence_extraction"]
    if policy is not None:
        capabilities = [
            "language_identification",
            "evidence_translation",
            "evidence_extraction",
        ]
    return ProjectPackage(
        package_version="0.1.0",
        project_id="multilingual-project",
        name="Multilingual project",
        objective="Extract multilingual measurements.",
        required_capabilities=capabilities,
        ontology={},
        output_schema={"type": "object", "properties": {}},
        agents=(
            AgentDefinition(
                agent_id="extractor",
                purpose="Extract evidence.",
                instructions="Use evidence only.",
                capabilities=tuple(capabilities),
                completion_criteria=("Return draft observations.",),
            ),
        ),
        language_policy=policy,
    )


def test_language_policy_supports_independent_working_and_output_languages() -> None:
    policy = LanguagePolicy(
        working_language="en",
        output_language="fr",
        expected_source_languages=("ru", "es", "ar"),
        allowed_routes=(("ru", "en"), ("es", "en"), ("ar", "en")),
        translation_scope=TranslationScope.ALL_TEXT_FRAGMENTS,
        unsupported_language_action=UnsupportedLanguageAction.REQUIRE_REVIEW,
        protected_terms=("Байкал-1",),
        glossary={"ПДК": "maximum permissible concentration"},
        max_fragments=25,
        max_characters=100_000,
    )
    package = _package(policy)
    assert package.language_policy is not None
    assert package.language_policy.output_language == "fr"
    assert package.language_policy.allowed_routes[0] == ("ru", "en")


def test_output_language_defaults_to_working_language() -> None:
    policy = LanguagePolicy(working_language="en")
    assert policy.output_language == "en"


def test_multilingual_package_requires_explicit_capabilities() -> None:
    package = _package(LanguagePolicy(working_language="en"))
    data = package.model_dump(mode="json")
    data["required_capabilities"] = ["evidence_extraction"]
    data["agents"][0]["capabilities"] = ["evidence_extraction"]
    with pytest.raises(ValidationError, match="language policy requires"):
        ProjectPackage.model_validate(data)


def test_language_policy_rejects_routes_that_do_not_end_in_working_language() -> None:
    with pytest.raises(ValidationError, match="working language"):
        LanguagePolicy(
            working_language="en",
            allowed_routes=(("ru", "de"),),
        )


def test_tentative_policy_remains_explicit() -> None:
    policy = LanguagePolicy(
        working_language="en",
        knowledge_status=KnowledgeStatus.TENTATIVELY_INFERRED,
    )
    assert policy.knowledge_status is KnowledgeStatus.TENTATIVELY_INFERRED


@pytest.mark.parametrize(
    "values, message",
    [
        ({"auto_detect": False}, "auto_detect"),
        ({"translation_scope": TranslationScope.MANUAL}, "all_text_fragments"),
        ({"preserve_original_names": False}, "preserve_original_names"),
        ({"allowed_routes": (("ru", "de", "en"),)}, "direct routes"),
    ],
)
def test_language_policy_rejects_controls_not_yet_executable(values, message: str) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValidationError, match=message):
        LanguagePolicy(working_language="en", **values)


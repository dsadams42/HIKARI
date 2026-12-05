"""Typed proposals for existing research operations and their ledger provenance."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.adaptation.ledger import KnowledgeAssertion, KnowledgeOrigin
from hikari.coverage.models import CoverageObjective
from hikari.discovery.service import SearchProbePolicy
from hikari.projects.models import KnowledgeStatus, LocationResolutionPolicy
from hikari.validation.models import QuoteRequirement


def restrict_policy_attribute_schema(
    schema: dict[str, Any], *, proposal_name: str, attribute_ids: Sequence[str],
) -> None:
    """Only measurements may be referenced by a proposed research policy."""
    if not attribute_ids:
        return
    options = sorted(attribute_ids)
    definitions = schema["$defs"]
    properties = definitions[proposal_name]["properties"]
    properties["entity_evidence_alternatives"]["items"]["items"]["enum"] = options
    definitions["QuoteRequirement"]["properties"]["attribute_id"]["enum"] = options


class ResearchPolicyProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rationale: str = Field(min_length=1, max_length=2000)
    quote_requirements: tuple[QuoteRequirement, ...] = Field(default=(), max_length=50)
    entity_evidence_alternatives: tuple[tuple[str, ...], ...] = Field(default=(), max_length=10)
    search_probe_policy: SearchProbePolicy | None = None
    location_resolution_policy: LocationResolutionPolicy | None = None

    @model_validator(mode="after")
    def validate_policies(self) -> ResearchPolicyProposal:
        if not self.required_capabilities() or not self.rationale.strip():
            raise ValueError("research policy proposal requires a policy and a rationale")
        if len({item.attribute_id for item in self.quote_requirements}) != len(self.quote_requirements):
            raise ValueError("quote requirements must be unique per attribute")
        CoverageObjective(entity_evidence_alternatives=self.entity_evidence_alternatives)
        return self

    def required_capabilities(self) -> tuple[str, ...]:
        capabilities = []
        if self.quote_requirements or self.location_resolution_policy is not None:
            capabilities.extend(("evidence_extraction", "scientific_validation"))
        if self.location_resolution_policy is not None:
            capabilities.append("geocoding")
        if self.search_probe_policy is not None:
            capabilities.extend(("information_discovery", "information_acquisition"))
        if self.entity_evidence_alternatives or self.search_probe_policy is not None:
            capabilities.append("coverage_assessment")
        return tuple(capabilities)

    def validate_attributes(self, properties: Mapping[str, Mapping[str, object]]) -> None:
        referenced = {item.attribute_id for item in self.quote_requirements}
        referenced.update(
            attribute for alternative in self.entity_evidence_alternatives for attribute in alternative
        )
        if self.location_resolution_policy is not None:
            referenced.add(self.location_resolution_policy.query_attribute)
        if unknown := referenced - properties.keys():
            raise ValueError("research policy refers to unknown output attributes: " + ", ".join(sorted(unknown)))
        if self.location_resolution_policy is not None:
            query_attribute = self.location_resolution_policy.query_attribute
            if properties[query_attribute].get("type") != "string":
                raise ValueError(f"location query attribute must be a string: {query_attribute}")

    def assertion(
        self,
        *,
        origin: KnowledgeOrigin,
        package_version: str,
        demonstration_ids: tuple[str, ...] = (),
        context_artifact_ids: tuple[str, ...] = (),
        objective_assertion_id: str | None = None,
    ) -> KnowledgeAssertion:
        configuration = self.model_dump(
            mode="json", exclude={"rationale", "supporting_demonstration_ids"}, exclude_none=True
        )
        material = f"{origin.value}:{self.model_dump_json()}:{objective_assertion_id}"
        digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:20]
        scope: dict[str, object] = {"configuration": configuration}
        if objective_assertion_id is not None:
            scope["objective_assertion_id"] = objective_assertion_id
        return KnowledgeAssertion(
            assertion_id=f"research-policy-{digest}",
            description=self.rationale,
            category="research-policy",
            scope=scope,
            origin=origin,
            status=KnowledgeStatus.TENTATIVELY_INFERRED,
            supporting_demonstration_ids=demonstration_ids,
            supporting_context_artifact_ids=context_artifact_ids,
            project_package_versions=(package_version,),
        )


class DemonstrationResearchPolicyProposal(ResearchPolicyProposal):
    supporting_demonstration_ids: tuple[str, ...] = ()

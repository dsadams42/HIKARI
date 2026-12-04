"""Check reviewed completion rules with the same evidence table used at runtime."""

from __future__ import annotations

from typing import Any

from hikari.collection.search_table import build_search_table, target_table_gap
from hikari.coverage.models import CoverageObjective, CoverageRecord
from hikari.demonstrations.coverage import SCOPE_KEY, DemonstrationScope
from hikari.discovery.service import DiscoveryObjective, EntityDiscoveryTarget
from hikari.evidence.models import Observation
from hikari.projects.models import ProjectPackage


def _check_partial_result(objective: CoverageObjective) -> dict[str, Any]:
    # The example checks routing on already-sufficient field evidence.
    objective = objective.model_copy(update={
        "minimum_evidence_fragments": 1, "minimum_source_families_per_attribute": 1,
    })
    entity = EntityDiscoveryTarget(
        entity_id=next(iter(objective.required_entities), "example-entity"),
        label="Example entity",
    )
    alternatives = [tuple(dict.fromkeys((*objective.required_attributes, *fields)))
                    for fields in objective.entity_evidence_alternatives or ((),)]
    chosen = min(alternatives, key=len)
    fields = tuple(dict.fromkeys(field for group in alternatives for field in group))
    fragments = ("example-fragment",)
    families = ("example-family",)
    records = tuple(CoverageRecord(
        observation_id=field, entity_id=entity.entity_id, attribute_id=field,
        evidence_fragment_ids=fragments, source_family_ids=families,
        geographic_unit=next(iter(objective.required_geographic_units), None),
        temporal_period=next(iter(objective.required_temporal_periods), None),
    ) for field in chosen)
    observations = {field: Observation(
        observation_id=field, entity_id=entity.entity_id, attribute_id=field,
        value=1, evidence_fragment_ids=fragments,
        extensions={"table_search_identity": entity.model_dump(mode="json")},
    ) for field in chosen}
    # Preserve the identified row in the one-field case before a value is found.
    pending = records[-1].model_copy(update={"supported": False, "evidence_fragment_ids": ()})
    partial = build_search_table(objective, fields, (*records[:-1], pending), observations)
    complete = build_search_table(objective, fields, records, observations)
    gaps = tuple(gap for gap in partial.gaps() if gap.entity_id == entity.entity_id)
    next_search = target_table_gap(DiscoveryObjective(
        scientific_need="Check the completion rule.", terminology=("example evidence",),
    ), entity, gaps[0]) if gaps else None
    retained = [item.attribute_id for row in partial.rows if row.entity_id == entity.entity_id
                for item in row.cells if item.status == "supported"]
    verified = partial.complete_rows == 0 and complete.complete_rows == 1 and bool(
        next_search and next_search.entity_target == entity and next_search.required_attributes == chosen[-1:]
        and set(retained) == set(chosen[:-1])
    )
    return {
        "status": "verified_controller" if verified else "failed",
        "partial": {
            "retained": retained,
            "missing": [gap.attribute_id for gap in gaps if gap.attribute_id],
            "next_search_fields": list(next_search.required_attributes) if next_search else [],
            "derived_inputs": list(objective.derivation_components.get(chosen[-1], ())),
            "action": "search_same_entity" if next_search else None,
        },
        "complete": {"counts_toward_target": bool(complete.complete_rows)},
    }


def review_completion_rules(package: ProjectPackage) -> list[dict[str, Any]]:
    policy = package.collection_policy
    objective = package.coverage_objective
    if policy is None or objective is None or not policy.completion_rules:
        return []
    scoped = bool(policy.completion_rules[0].case_values)
    fields = DemonstrationScope.model_validate(package.extensions[SCOPE_KEY]).fields if scoped else ()
    return [{
        "task_binding": dict(zip(fields, rule.case_values, strict=True)),
        "required_fields": list(rule.required_fields),
        "any_of": [list(group) for group in rule.any_of],
        "verification": _check_partial_result(rule.apply(objective)),
    } for rule in policy.completion_rules]

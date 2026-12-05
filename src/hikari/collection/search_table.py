"""Evidence-backed research rows used by the bounded collection loop."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from hikari.coverage.models import CoverageGap, CoverageGapKind, CoverageObjective, CoverageRecord
from hikari.discovery.service import DiscoveryObjective, EntityDiscoveryTarget
from hikari.discovery.terminology import contains_phrase, normalized_text
from hikari.evidence.models import Observation
from hikari.projects.loader import package_content_digest


def public_search_text(value: str) -> bool:
    return bool(
        value and len(value) <= 160 and re.fullmatch(r"[\w .,()'’%\-–—]+", value)
        and not re.search(r"\b(?:AND|OR|NOT)\b", value)
    )


def target_table_gap(
    objective: DiscoveryObjective, target: EntityDiscoveryTarget, gap: CoverageGap,
) -> DiscoveryObjective:
    attributes = gap.missing_attribute_ids or ((gap.attribute_id,) if gap.attribute_id else ())
    return objective.model_copy(update={
        "entity_target": target,
        "terminology": tuple(attribute.replace("_", " ") for attribute in attributes) or objective.terminology,
        "geographic_constraints": tuple(dict.fromkeys((*objective.geographic_constraints, *target.identity_context.values()))),
        "required_attributes": attributes,
    })


def identify_search_row(
    *, collection_id: str, label: str, proposed_id: str, geography: dict[str, object],
    fragments: dict[str, str], target: EntityDiscoveryTarget | None,
    approved_identities: dict[str, tuple[str, ...]], required_ids: tuple[str, ...],
    known_identities: tuple[EntityDiscoveryTarget, ...] = (),
) -> EntityDiscoveryTarget | None:
    """Require a public name in the cited evidence before routing table observations."""
    label = " ".join(label.split())
    if not public_search_text(label):
        return None
    citations = tuple(key for key, content in fragments.items() if contains_phrase(content, label))
    if not citations:
        return None
    known_scope = {
        key: value for key, value in geography.items()
        if key in {"city", "country", "region", "geographic_unit", "address"}
        and isinstance(value, str) and public_search_text(value)
        and any(contains_phrase(text, value) for text in fragments.values())
    }
    normalized_label = normalized_text(label)
    prior = tuple(item for item in known_identities if (
        normalized_label in {normalized_text(name) for name in (item.label, *item.aliases)}
        and all(normalized_text(known_scope[key]) == normalized_text(value)
                for key, value in item.identity_context.items() if key in known_scope)
    ))
    if target is not None:
        if normalized_label not in {normalized_text(name) for name in (target.label, *target.aliases)}:
            return None
        if any(item.entity_id != target.entity_id for item in prior):
            return None
        if any(normalized_text(str(geography[key])) != normalized_text(value)
               for key, value in target.identity_context.items() if geography.get(key)):
            return None
        return target.model_copy(update={"evidence_fragment_ids": citations})
    matches = tuple(entity_id for entity_id, names in approved_identities.items()
                    if any(normalized_text(label) == normalized_text(name) for name in names))
    if len(matches) > 1:
        return None
    entity_id = matches[0] if matches else proposed_id if proposed_id in required_ids else None
    if required_ids and entity_id not in required_ids:
        return None
    approved = approved_identities.get(entity_id, ()) if entity_id is not None else ()
    if approved and normalized_text(label) not in {normalized_text(name) for name in approved}:
        return None
    if entity_id is None:
        if len(prior) > 1:
            return None
        if prior:
            return prior[0].model_copy(update={"evidence_fragment_ids": citations})
        entity_id = "table-entity-" + package_content_digest({
            "collection": collection_id, "label": normalized_label,
            "geography": {key: normalized_text(value) for key, value in known_scope.items()},
        })[:32]
    return EntityDiscoveryTarget(
        entity_id=entity_id, label=label,
        aliases=tuple(name for name in approved if (
            normalized_text(name) != normalized_text(label) and public_search_text(name)
            and any(contains_phrase(text, name) for text in fragments.values())
        ))[:6],
        identity_context=known_scope, evidence_fragment_ids=citations,
    )


class SearchCell(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    attribute_id: str
    required: bool
    status: Literal["unsearched", "insufficient", "supported", "conflicting", "not_applicable"]
    searched: bool = False
    value: Any = None
    unit: str | None = None
    observation_ids: tuple[str, ...]
    supporting_observation_ids: tuple[str, ...]
    evidence_fragment_ids: tuple[str, ...]
    source_family_ids: tuple[str, ...]


class SearchRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str
    label: str
    identity: EntityDiscoveryTarget | None = None
    cells: tuple[SearchCell, ...]

    @property
    def complete(self) -> bool:
        required = tuple(cell for cell in self.cells if cell.required)
        return bool(required) and all(cell.status == "supported" for cell in required)


class SearchTable(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    columns: tuple[str, ...]
    rows: tuple[SearchRow, ...]

    @property
    def complete_rows(self) -> int:
        return len({row.entity_id for row in self.rows if row.complete})

    def gaps(self) -> tuple[CoverageGap, ...]:
        if not self.rows:
            return (CoverageGap(
                gap_id="table-discover-entity", kind=CoverageGapKind.MISSING_ENTITY_EVIDENCE,
                priority=90, target="entity discovery", description="No in-scope entity has been recorded.",
                follow_up_objective="Discover an entity matching the approved scientific objective.",
            ),)
        return tuple(
            CoverageGap(
                gap_id="table-" + package_content_digest({"entity": row.entity_id, "attribute": cell.attribute_id})[:24],
                kind=(CoverageGapKind.CONFLICTING_EVIDENCE if cell.status == "conflicting"
                      else CoverageGapKind.MISSING_ENTITY_EVIDENCE),
                priority=90, entity_id=row.entity_id, attribute_id=cell.attribute_id,
                target=f"{row.entity_id}:{cell.attribute_id}",
                description=f"{row.label}: {cell.attribute_id} ({cell.status}).",
                follow_up_objective=f"Find supporting evidence for {cell.attribute_id} on {row.label}.",
            )
            for row in self.rows for cell in row.cells
            if cell.required and cell.status != "supported"
        )

    def advanced(self, prior: SearchTable | None, objective: CoverageObjective) -> bool:
        """Count advances in requirements, with corroboration capped at the policy thresholds."""
        before = {row.entity_id: row for row in prior.rows} if prior else {}
        operands = {field for fields in objective.derivation_components.values() for field in fields}
        for row in self.rows:
            previous = before.get(row.entity_id)
            if previous is None and (row.identity is not None or any(
                cell.status == "supported" for cell in row.cells
            )):
                return True
            if previous is None:
                continue
            if row.identity is not None and previous.identity is None:
                return True
            for cell, old in zip(row.cells, previous.cells, strict=True):
                if (not cell.required and cell.attribute_id not in operands) or cell.status == "conflicting":
                    continue
                if cell.status == "supported" and old.status != "supported":
                    return True
                if (
                    min(len(cell.evidence_fragment_ids), objective.minimum_evidence_fragments)
                    > min(len(old.evidence_fragment_ids), objective.minimum_evidence_fragments)
                    or min(len(cell.source_family_ids), objective.minimum_source_families_per_attribute)
                    > min(len(old.source_family_ids), objective.minimum_source_families_per_attribute)
                ):
                    return True
        return False


def build_search_table(
    objective: CoverageObjective, columns: tuple[str, ...], records: tuple[CoverageRecord, ...],
    observations: dict[str, Observation], *, attempted: frozenset[tuple[str, str]] = frozenset(),
) -> SearchTable:
    records = tuple(record for record in records if (
        (not objective.required_geographic_units or record.geographic_unit in objective.required_geographic_units)
        and (not objective.required_temporal_periods or record.temporal_period in objective.required_temporal_periods)
    ))
    by_pair: dict[tuple[str, str], list[CoverageRecord]] = defaultdict(list)
    identities: dict[str, EntityDiscoveryTarget] = {}
    for record in records:
        by_pair[(record.entity_id, record.attribute_id)].append(record)
        observation = observations[record.observation_id]
        identity = observation.extensions.get("table_search_identity")
        if identity and record.review_status not in {"rejected", "corrected"}:
            identities.setdefault(record.entity_id, EntityDiscoveryTarget.model_validate(identity).model_copy(
                update={"entity_id": record.entity_id},
            ))
    discovered = tuple(dict.fromkeys(record.entity_id for record in records if (
        record.entity_id in identities or record.supported
    )))
    rows = []
    alternatives = objective.entity_evidence_alternatives or ((),)
    alternative_fields = set().union(*alternatives)
    for entity_id in dict.fromkeys(objective.required_entities or discovered):
        cells = {}
        for attribute in columns:
            candidates = by_pair[(entity_id, attribute)]
            searched = (entity_id, attribute) in attempted
            supporting = [item for item in candidates if (
                item.supported and not item.conflicting and observations[item.observation_id].value is not None
            )]
            claim_keys = {package_content_digest(observations[item.observation_id].model_dump(mode="json", include={
                "value", "unit", "temporal_context", "geographic_context", "scientific_context",
            })) for item in supporting}
            conflicting = len(claim_keys) > 1 or any(item.conflicting for item in candidates)
            if conflicting:
                supporting = []
            fragments = tuple(dict.fromkeys(ref for item in supporting for ref in item.evidence_fragment_ids))
            families = tuple(dict.fromkeys(ref for item in supporting for ref in item.source_family_ids))
            if conflicting:
                status = "conflicting"
            elif supporting and len(fragments) >= objective.minimum_evidence_fragments and (
                len(families) >= objective.minimum_source_families_per_attribute
            ):
                status = "supported"
            else:
                status = "insufficient" if candidates or searched else "unsearched"
            representative = observations[supporting[0].observation_id] if status == "supported" else None
            cells[attribute] = SearchCell(
                attribute_id=attribute, required=False, status=status,
                searched=searched,
                value=representative.value if representative else None,
                unit=representative.unit if representative else None,
                observation_ids=tuple(item.observation_id for item in candidates),
                supporting_observation_ids=tuple(item.observation_id for item in supporting),
                evidence_fragment_ids=fragments, source_family_ids=families,
            )
        scopes_by_field = {
            field: {(item.geographic_unit, item.temporal_period) for item in by_pair[(entity_id, field)]
                    if item.observation_id in cell.supporting_observation_ids}
            for field, cell in cells.items() if cell.status == "supported"
        }

        def alternative_priority(fields: set[str]) -> tuple[bool, bool, int, int]:
            scopes = set().union(*(scopes_by_field.get(field, ()) for field in fields))
            missing = [cells[field] for field in fields if cells[field].status != "supported"]
            searched = sum(cell.searched for cell in missing)
            return len(scopes) > 1, bool(missing) and searched == len(missing), len(missing), searched

        required = min((set(objective.required_attributes).union(alternative) for alternative in alternatives),
                       key=alternative_priority)
        supported_fields = [field for field in required if cells[field].status == "supported"]
        scopes = set().union(*(scopes_by_field[field] for field in supported_fields))
        if len(scopes) > 1:
            for field in supported_fields:
                cells[field] = cells[field].model_copy(update={"status": "conflicting", "value": None, "unit": None})
        identity = identities.get(entity_id)
        rows.append(SearchRow(
            entity_id=entity_id, label=identity.label if identity else entity_id, identity=identity,
            cells=tuple(cell.model_copy(update={
                "required": field in required,
                "status": ("not_applicable" if field in alternative_fields and field not in required
                           and cell.status == "unsearched" else cell.status),
            }) for field, cell in cells.items()),
        ))
    return SearchTable(columns=columns, rows=tuple(rows))

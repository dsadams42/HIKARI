"""Assess a reviewed pilot quota using deduplicated, cited scientific claims."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import urlsplit

from hikari.coverage.models import CoverageGap, CoverageGapKind, CoverageObjective, CoverageRecord
from hikari.coverage.service import CoverageService, _gap
from hikari.evidence.models import EvidenceFragment, Observation, SourceArtifact
from hikari.projects.loader import package_content_digest
from hikari.resolution.models import Coordinate, SpatialStatus


class PilotCountingUnit(StrEnum):
    ENTITY = "complete_rows"
    OBSERVATION = "cited_observations"


@dataclass(frozen=True)
class PilotCoverage:
    count: int
    satisfied: bool
    policy_satisfied: bool
    gaps: tuple[CoverageGap, ...]
    observation_ids: tuple[str, ...]


_PERIOD_KEYS = ("temporal_period", "period", "date", "year")
_GEOGRAPHY_KEYS = ("geographic_unit", "region", "country")


def assess_pilot_coverage(
    objective: CoverageObjective | None,
    observations: Iterable[Observation],
    *,
    counting_unit: PilotCountingUnit = PilotCountingUnit.ENTITY,
    fragments: Mapping[str, EvidenceFragment],
    artifacts: Mapping[str, SourceArtifact],
    target: int = 1,
    reviewed_observation_ids: Collection[str] = (),
    derivation_input_attributes: Mapping[str, tuple[str, ...]] | None = None,
    spatial_resolution_statuses: Mapping[str, SpatialStatus] | None = None,
    require_compatible_scope: bool = False,
) -> PilotCoverage:
    """Count eligible entity rows or attribute claims within a common scientific scope.

    The caller supplies eligible observations for draft or accepted coverage.
    Repository-backed citations are required in both cases.
    """
    objective = objective or CoverageObjective()
    required = set(objective.required_attributes)
    alternatives = tuple(set(fields) for fields in objective.entity_evidence_alternatives)
    target_fields = required.union(*alternatives)
    relevant = target_fields.union(objective.derivation_components, *objective.derivation_components.values())
    minimum_citations = max(1, objective.minimum_evidence_fragments)
    minimum_families = objective.minimum_source_families_per_attribute
    derivation_input_attributes = derivation_input_attributes or {}
    spatial_resolution_statuses = spatial_resolution_statuses or {}
    counting_unit = PilotCountingUnit(counting_unit)
    by_row: dict[tuple[str, str], dict[str, list[Observation]]] = defaultdict(lambda: defaultdict(list))
    for item in observations:
        if item.value is None or (relevant and item.attribute_id not in relevant):
            continue
        if objective.required_entities and item.entity_id not in objective.required_entities:
            continue
        geography = _context_value(item.geographic_context, _GEOGRAPHY_KEYS)
        period = _context_value(item.temporal_context, _PERIOD_KEYS)
        if objective.required_geographic_units and geography not in objective.required_geographic_units:
            continue
        if objective.required_temporal_periods and period not in objective.required_temporal_periods:
            continue
        scope = _scope(item) if counting_unit is PilotCountingUnit.OBSERVATION else ""
        by_row[(item.entity_id, scope)][item.attribute_id].append(item)

    gaps: list[CoverageGap] = []
    records: list[CoverageRecord] = []
    counted_claims: list[str] = []
    complete_rows = 0
    for (entity, scope), row in sorted(by_row.items()):
        supported: dict[str, CoverageRecord] = {}
        for attribute, candidates in sorted(row.items()):
            evidence, claims = _claim_evidence(candidates, fragments, artifacts, counting_unit)
            identifier = f"{entity}:{scope}:{attribute}" if scope else f"{entity}:{attribute}"
            unresolved_conflict = any(
                item.conflict_group and item.observation_id not in reviewed_observation_ids for item in candidates
            )
            if len(claims) > 1 or unresolved_conflict:
                gaps.append(_gap(
                    CoverageGapKind.CONFLICTING_EVIDENCE, 100, identifier,
                    f"Competing values for {attribute} on {entity} need review.",
                    f"Find evidence to resolve the competing values for {attribute} on {entity}.",
                    entity=entity, attribute=attribute,
                ))
                continue
            citations = {_fragment_key(fragment, artifact): fragment.fragment_id for fragment, artifact in evidence}
            sources = {artifact.artifact_id: artifact for _, artifact in evidence}
            families = _source_families(sources.values(), minimum_families)
            enough_citations = len(citations) >= minimum_citations
            enough_families = len(families) >= minimum_families
            if not enough_citations:
                gaps.append(_gap(
                    CoverageGapKind.INSUFFICIENT_EVIDENCE, 95, identifier,
                    f"Too few distinct citations support {attribute} on {entity}.",
                    f"Find distinct supporting evidence for {attribute} on {entity}.",
                    entity=entity, attribute=attribute,
                ))
            if not enough_families:
                gaps.append(_gap(
                    CoverageGapKind.INSUFFICIENT_SOURCE_DIVERSITY, 60, identifier,
                    f"Too few independent source families support {attribute} on {entity}.",
                    f"Find an independent source family supporting {attribute} on {entity}.",
                    entity=entity, attribute=attribute,
                ))
            if not (enough_citations and enough_families):
                continue
            representative = min(claims[0], key=lambda item: (
                item.observation_id not in reviewed_observation_ids, item.observation_id,
            ))
            observation_id = representative.observation_id
            supported[attribute] = CoverageRecord(
                observation_id=observation_id, entity_id=entity, attribute_id=attribute,
                evidence_fragment_ids=tuple(sorted(citations.values())),
                source_ids=tuple(sources), source_family_ids=families,
                source_content_hashes=tuple(item.content_hash for item in sources.values()),
                geographic_unit=_context_value(representative.geographic_context, _GEOGRAPHY_KEYS),
                temporal_period=_context_value(representative.temporal_context, _PERIOD_KEYS),
                review_status="accepted" if observation_id in reviewed_observation_ids else "draft",
                derivation_input_attributes=derivation_input_attributes.get(observation_id, ()),
                coordinate=_coordinate(representative.geographic_context),
                spatial_resolution_status=spatial_resolution_statuses.get(observation_id),
            )

        matching = tuple(fields for fields in alternatives if fields <= supported.keys())
        missing_required = required - supported.keys()
        missing_alternative = min((fields - supported.keys() for fields in alternatives), key=len, default=set())
        if missing_required or (alternatives and not matching):
            for attribute in sorted(missing_required | missing_alternative):
                if attribute not in row:
                    gaps.append(_gap(
                        CoverageGapKind.MISSING_ENTITY_EVIDENCE, 90, f"{entity}:{scope}:{attribute}",
                        f"The cited result for {entity} lacks {attribute}.",
                        f"Find supporting evidence for {attribute} on {entity} within the same scope.",
                        entity=entity, attribute=attribute,
                    ))
            continue
        if supported:
            eligible_fields = required.union(*matching) or supported.keys()
            if require_compatible_scope:
                compatible = tuple(fields for fields in (
                    required.union(group) for group in matching or (set(),)
                ) if len({(supported[field].geographic_unit, supported[field].temporal_period)
                          for field in fields}) <= 1)
                if not compatible:
                    gaps.append(_gap(
                        CoverageGapKind.CONFLICTING_EVIDENCE, 100, f"{entity}:scope",
                        f"The cited fields for {entity} do not share a geographic and temporal scope.",
                        f"Find an evidence-complete set for {entity} within one scope.",
                        entity=entity,
                    ))
                    continue
                eligible_fields = set().union(*compatible) or eligible_fields
            counted_claims.extend(supported[field].observation_id for field in sorted(eligible_fields))
            records.extend(supported.values())
            complete_rows += 1

    count = complete_rows if counting_unit is PilotCountingUnit.ENTITY else len(counted_claims)
    report = CoverageService().assess(objective.model_copy(update={"entity_evidence_alternatives": ()}), tuple(records))
    objective_gaps = list(report.gaps)
    if not required:
        for entity in sorted(set(objective.required_entities) - {record.entity_id for record in records}):
            objective_gaps.append(_gap(
                CoverageGapKind.MISSING_ENTITY_EVIDENCE, 90, entity,
                f"No complete cited result covers {entity}.",
                f"Find a complete cited result for {entity}.", entity=entity,
            ))
    if count >= target and not objective_gaps:
        return PilotCoverage(
            count=count, satisfied=True, policy_satisfied=True, gaps=(), observation_ids=tuple(counted_claims),
        )
    gaps.extend(objective_gaps)
    if count < target:
        is_entity = counting_unit is PilotCountingUnit.ENTITY
        quota_kind = (CoverageGapKind.INSUFFICIENT_COMPLETE_ROWS if is_entity
                      else CoverageGapKind.INSUFFICIENT_SUPPORTED_OBSERVATIONS)
        unit_name = "complete entity rows" if is_entity else "distinct cited observations"
        if not any(gap.kind is quota_kind and gap.target == str(target) for gap in gaps):
            gaps.append(_gap(
                quota_kind, 80, str(target),
                f"The pilot found {count} of {target} required {unit_name}.",
                f"Find additional {unit_name} within the approved scope to reach {target}.",
            ))
    return PilotCoverage(
        count=count, satisfied=False, policy_satisfied=not objective_gaps, observation_ids=tuple(counted_claims),
        gaps=tuple(sorted(gaps, key=lambda item: (-item.priority, item.gap_id))),
    )


def _claim_evidence(
    candidates: list[Observation],
    fragments: Mapping[str, EvidenceFragment],
    artifacts: Mapping[str, SourceArtifact],
    counting_unit: PilotCountingUnit,
) -> tuple[list[tuple[EvidenceFragment, SourceArtifact]], list[list[Observation]]]:
    evidence = []
    claims: dict[str, list[Observation]] = defaultdict(list)
    for item in candidates:
        citations = [
            (fragment, artifact)
            for fragment_id in dict.fromkeys(item.evidence_fragment_ids)
            if (fragment := fragments.get(fragment_id)) is not None
            if (artifact := artifacts.get(fragment.artifact_id)) is not None
        ]
        if citations:
            value = item.model_dump(mode="json", include={"value", "unit"})
            if counting_unit is PilotCountingUnit.ENTITY:
                value["scope"] = _scope(item)
            claims[package_content_digest(value)].append(item)
            evidence.extend(citations)
    return evidence, list(claims.values())


def _scope(item: Observation) -> str:
    contexts = item.model_dump(mode="json", include={"temporal_context", "geographic_context", "scientific_context"})
    for name, keys in (("temporal_context", _PERIOD_KEYS), ("geographic_context", _GEOGRAPHY_KEYS)):
        context = contexts[name]
        if (value := _context_value(context, keys)) is not None:
            contexts[name] = {
                **{key: entry for key, entry in context.items() if key not in keys or str(entry).strip() != value},
                keys[0]: value,
            }
    return package_content_digest(contexts)


def _context_value(context: Mapping[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = context.get(key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool) and str(value).strip():
            return str(value).strip()
    return None


def _fragment_key(fragment: EvidenceFragment, artifact: SourceArtifact) -> str:
    return package_content_digest({
        "hash": artifact.content_hash, "content": fragment.content,
        "location": fragment.location.model_dump(mode="json"),
    })


def _source_families(artifacts: Iterable[SourceArtifact], minimum: int) -> tuple[str, ...]:
    groups_by_hash: dict[str, set[str]] = defaultdict(set)
    for artifact in artifacts:
        family = _source_family(artifact)
        if family:
            groups_by_hash[artifact.content_hash].add(family)
        elif minimum <= 1:
            groups_by_hash[artifact.content_hash].add("unattributed source")
    # A byte-identical copy cannot establish independence under another label.
    families: list[set[str]] = []
    for group in groups_by_hash.values():
        merged = set(group)
        independent = []
        for family in families:
            if merged & family:
                merged.update(family)
            else:
                independent.append(family)
        families = [*independent, merged]
    return tuple(sorted(min(family) for family in families))


def _source_family(artifact: SourceArtifact) -> str | None:
    for field in ("source_family_id", "independent_source_id"):
        declared = artifact.metadata.get(field)
        if isinstance(declared, str) and declared.strip():
            return declared.strip().casefold()
    try:
        hostname = urlsplit(artifact.source_uri).hostname
    except ValueError:
        hostname = None
    if hostname:
        return hostname.casefold().removeprefix("www.")
    if artifact.publisher and artifact.publisher.strip():
        return artifact.publisher.strip().casefold()
    return None


def _coordinate(context: Mapping[str, Any]) -> Coordinate | None:
    latitude, longitude = context.get("latitude"), context.get("longitude")
    if latitude is None or longitude is None or isinstance(latitude, bool) or isinstance(longitude, bool):
        return None
    try:
        return Coordinate(
            latitude=latitude, longitude=longitude, uncertainty_radius_m=context.get("uncertainty_radius_m"),
        )
    except ValueError:
        return None

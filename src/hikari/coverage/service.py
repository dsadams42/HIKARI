"""Deterministic coverage assessment and bounded follow-up collection."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from collections.abc import Callable

from hikari.coverage.models import (
    CollectionIteration,
    CollectionLoopBudget,
    CollectionStopReason,
    CoverageGap,
    CoverageGapKind,
    CoverageObjective,
    CoverageRecord,
    CoverageReport,
    GapCollectionResult,
    SpatialCoverageReport,
)
from hikari.coverage.spatial import SpatialCoveragePlanner


FollowUpAcquirer = Callable[
    [tuple[CoverageGap, ...]], tuple[CoverageRecord, ...]
]


class CoverageService:
    def assess(
        self,
        objective: CoverageObjective,
        records: tuple[CoverageRecord, ...],
        *,
        spatial_report: SpatialCoverageReport | None = None,
    ) -> CoverageReport:
        supported = tuple(record for record in records if record.supported)
        gaps: list[CoverageGap] = []
        covered_pairs = {(record.entity_id, record.attribute_id) for record in supported}
        required_pairs = {
            (entity, attribute)
            for entity in objective.required_entities
            for attribute in objective.required_attributes
        }
        for entity, attribute in sorted(required_pairs - covered_pairs):
            gaps.append(
                _gap(
                    CoverageGapKind.MISSING_ENTITY_ATTRIBUTE,
                    90,
                    f"{entity}:{attribute}",
                    f"Missing {attribute} for {entity}.",
                    f"Find evidence for {attribute} for entity {entity}.",
                    entity=entity,
                    attribute=attribute,
                )
            )
        if objective.entity_evidence_alternatives:
            gaps.extend(_entity_evidence_gaps(objective, records))
        for record in records:
            if record.conflicting:
                gaps.append(
                    _gap(
                        CoverageGapKind.CONFLICTING_EVIDENCE,
                        100,
                        record.observation_id,
                        f"Observation {record.observation_id} has conflicting evidence.",
                        f"Acquire or review evidence to resolve {record.attribute_id} "
                        f"for {record.entity_id}.",
                        entity=record.entity_id,
                        attribute=record.attribute_id,
                    )
                )
            if (
                record.attribute_id in objective.required_attributes
                and len(record.evidence_fragment_ids)
                < objective.minimum_evidence_fragments
            ):
                gaps.append(
                    _gap(
                        CoverageGapKind.INSUFFICIENT_EVIDENCE,
                        95,
                        record.observation_id,
                        f"Observation {record.observation_id} lacks required evidence.",
                        f"Acquire supporting evidence for {record.attribute_id} on {record.entity_id}.",
                        entity=record.entity_id,
                        attribute=record.attribute_id,
                    )
                )
        for attribute in objective.required_attributes:
            families = {
                family
                for record in supported
                if record.attribute_id == attribute
                for family in record.source_family_ids
            }
            if len(families) < objective.minimum_source_families_per_attribute:
                gaps.append(
                    _gap(
                        CoverageGapKind.INSUFFICIENT_SOURCE_DIVERSITY,
                        60,
                        attribute,
                        f"Attribute {attribute} has {len(families)} source families; "
                        f"{objective.minimum_source_families_per_attribute} required.",
                        f"Find an independent source family supporting {attribute}.",
                        attribute=attribute,
                    )
                )
        geographies = {record.geographic_unit for record in supported if record.geographic_unit}
        for geography in sorted(set(objective.required_geographic_units) - geographies):
            gaps.append(
                _gap(
                    CoverageGapKind.MISSING_GEOGRAPHY,
                    70,
                    geography,
                    f"No supported observation covers geographic unit {geography}.",
                    f"Collect relevant observations for geographic unit {geography}.",
                )
            )
        periods = {record.temporal_period for record in supported if record.temporal_period}
        for period in sorted(set(objective.required_temporal_periods) - periods):
            gaps.append(
                _gap(
                    CoverageGapKind.MISSING_TIME_PERIOD,
                    70,
                    period,
                    f"No supported observation covers temporal period {period}.",
                    f"Collect relevant observations for temporal period {period}.",
                )
            )
        by_entity: dict[str, set[str]] = {}
        for record in supported:
            by_entity.setdefault(record.entity_id, set()).add(record.attribute_id)
        derived_records = {
            (record.entity_id, record.attribute_id): record for record in supported
        }
        for derived_attribute, components in objective.derivation_components.items():
            for entity in objective.required_entities:
                available = by_entity.get(entity, set())
                derived = derived_records.get((entity, derived_attribute))
                supplied = set(derived.derivation_input_attributes) if derived else set()
                missing = set(components) - (available & supplied if derived else available)
                if missing:
                    gaps.append(
                        _gap(
                            CoverageGapKind.MISSING_DERIVATION_COMPONENT,
                            100,
                            f"{entity}:{derived_attribute}:{','.join(sorted(missing))}",
                            f"Derivation {derived_attribute} for {entity} lacks components: "
                            + ", ".join(sorted(missing)),
                            f"Acquire derivation components {', '.join(sorted(missing))} for {entity}.",
                            entity=entity,
                            attribute=derived_attribute,
                            missing_attributes=tuple(sorted(missing)),
                        )
                    )
        if len(supported) < objective.minimum_supported_observations:
            gaps.append(
                _gap(
                    CoverageGapKind.INSUFFICIENT_SUPPORTED_OBSERVATIONS,
                    80,
                    str(objective.minimum_supported_observations),
                    f"Only {len(supported)} supported observations are available; "
                    f"{objective.minimum_supported_observations} required.",
                    "Collect additional supported observations relevant to the objective.",
                )
            )
        if objective.spatial_policy is not None:
            spatial_report = spatial_report or SpatialCoveragePlanner().assess(
                objective.spatial_policy, records
            )
            if (
                spatial_report.policy_id != objective.spatial_policy.policy_id
                or spatial_report.policy_version != objective.spatial_policy.version
            ):
                raise ValueError("spatial report does not match the coverage objective policy")
            for spatial_gap in spatial_report.gaps:
                gaps.append(
                    CoverageGap(
                        gap_id=spatial_gap.gap_id,
                        kind=CoverageGapKind.SPATIAL_COVERAGE,
                        priority=(
                            90
                            + min(5, spatial_gap.observation_deficit)
                            + min(5, int(spatial_gap.priority_weight / 2))
                            if spatial_gap.observation_deficit
                            else 70 + min(19, int(spatial_gap.priority_weight * 2))
                        ),
                        target=spatial_gap.cell_id,
                        description=spatial_gap.reason,
                        follow_up_objective=spatial_gap.follow_up_objective,
                        spatial_target=spatial_gap,
                    )
                )
        elif spatial_report is not None:
            raise ValueError("spatial report requires a spatial coverage policy")
        source_hashes = {
            (source_id, content_hash)
            for record in records
            for source_id, content_hash in zip(
                record.source_ids, record.source_content_hashes, strict=False
            )
        }
        content_counts = Counter(content_hash for _, content_hash in source_hashes)
        redundant = sum(max(0, count - 1) for count in content_counts.values())
        gaps.sort(key=lambda gap: (-gap.priority, gap.gap_id))
        reviewed_states = {"accepted", "corrected"}
        return CoverageReport(
            satisfied=not gaps,
            gaps=tuple(gaps),
            required_entity_attribute_pairs=len(required_pairs),
            covered_entity_attribute_pairs=len(required_pairs & covered_pairs),
            draft_supported_observations=len(supported),
            reviewed_supported_observations=sum(
                record.review_status in reviewed_states for record in supported
            ),
            geographic_units_covered=tuple(sorted(geographies)),
            temporal_periods_covered=tuple(sorted(periods)),
            source_families_covered=tuple(
                sorted({family for record in supported for family in record.source_family_ids})
            ),
            redundant_source_count=redundant,
            spatial_report=spatial_report,
        )


class GapDrivenCollectionLoop:
    def __init__(self, coverage: CoverageService) -> None:
        self.coverage = coverage

    def run(
        self,
        objective: CoverageObjective,
        initial_records: tuple[CoverageRecord, ...],
        *,
        acquire_follow_up: FollowUpAcquirer,
        budget: CollectionLoopBudget,
    ) -> GapCollectionResult:
        records = {record.observation_id: record for record in initial_records}
        initial = self.coverage.assess(objective, tuple(records.values()))
        current = initial
        iterations: list[CollectionIteration] = []
        follow_up_tasks = 0
        if current.satisfied:
            return self._result(records, initial, current, iterations, CollectionStopReason.OBJECTIVE_SATISFIED)
        if budget.max_iterations == 0 or budget.max_follow_up_tasks == 0:
            return self._result(records, initial, current, iterations, CollectionStopReason.BUDGET_EXHAUSTED)
        for iteration_number in range(1, budget.max_iterations + 1):
            remaining = budget.max_follow_up_tasks - follow_up_tasks
            if remaining <= 0:
                return self._result(records, initial, current, iterations, CollectionStopReason.BUDGET_EXHAUSTED)
            targeted = current.gaps[:remaining]
            if not targeted:
                return self._result(records, initial, current, iterations, CollectionStopReason.HUMAN_CLARIFICATION_REQUIRED)
            follow_up_tasks += len(targeted)
            acquired = acquire_follow_up(targeted)
            new_ids = tuple(
                record.observation_id
                for record in acquired
                if record.observation_id not in records
            )
            for record in acquired:
                records.setdefault(record.observation_id, record)
            current = self.coverage.assess(objective, tuple(records.values()))
            iterations.append(
                CollectionIteration(
                    iteration=iteration_number,
                    targeted_gap_ids=tuple(gap.gap_id for gap in targeted),
                    new_observation_ids=new_ids,
                    report=current,
                )
            )
            if current.satisfied:
                return self._result(records, initial, current, iterations, CollectionStopReason.OBJECTIVE_SATISFIED)
            if not new_ids:
                return self._result(records, initial, current, iterations, CollectionStopReason.NO_NEW_INFORMATION)
        return self._result(records, initial, current, iterations, CollectionStopReason.MAX_ITERATIONS)

    @staticmethod
    def _result(
        records: dict[str, CoverageRecord],
        initial: CoverageReport,
        current: CoverageReport,
        iterations: list[CollectionIteration],
        reason: CollectionStopReason,
    ) -> GapCollectionResult:
        return GapCollectionResult(
            records=tuple(records.values()),
            initial_report=initial,
            final_report=current,
            iterations=tuple(iterations),
            iterations_completed=len(iterations),
            stop_reason=reason,
        )


def _entity_evidence_gaps(
    objective: CoverageObjective, records: tuple[CoverageRecord, ...]
) -> list[CoverageGap]:
    entities = set(objective.required_entities) or {record.entity_id for record in records}
    if not entities:
        return [
            _gap(
                CoverageGapKind.MISSING_ENTITY_EVIDENCE,
                90,
                "entity-discovery",
                "No entity is available for evidence completion.",
                "Discover an entity and collect supporting evidence for it.",
            )
        ]

    fragments_by_pair: dict[tuple[str, str], set[str]] = defaultdict(set)
    families_by_pair: dict[tuple[str, str], set[str]] = defaultdict(set)
    for record in records:
        if (
            record.supported
            and not record.conflicting
            and record.review_status not in {"rejected", "corrected", "deferred"}
        ):
            pair = (record.entity_id, record.attribute_id)
            fragments_by_pair[pair].update(record.evidence_fragment_ids)
            families_by_pair[pair].update(record.source_family_ids)

    gaps: list[CoverageGap] = []
    for entity in sorted(entities):
        supported = {
            attribute
            for (entity_id, attribute), fragments in fragments_by_pair.items()
            if entity_id == entity
            and len(fragments) >= objective.minimum_evidence_fragments
            and len(families_by_pair[(entity_id, attribute)])
            >= objective.minimum_source_families_per_attribute
        }
        missing = min(
            (
                tuple(attribute for attribute in alternative if attribute not in supported)
                for alternative in objective.entity_evidence_alternatives
            ),
            key=len,
        )
        for attribute in missing:
            gaps.append(
                _gap(
                    CoverageGapKind.MISSING_ENTITY_EVIDENCE,
                    90,
                    f"{entity}:{attribute}",
                    f"More evidence for {attribute} is needed to complete {entity}.",
                    f"Find supporting evidence for {attribute} on {entity}.",
                    entity=entity,
                    attribute=attribute,
                )
            )
    return gaps


def _gap(
    kind: CoverageGapKind,
    priority: int,
    target: str,
    description: str,
    follow_up: str,
    *,
    entity: str | None = None,
    attribute: str | None = None,
    missing_attributes: tuple[str, ...] = (),
) -> CoverageGap:
    material = f"{kind.value}:{target}"
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:12]
    return CoverageGap(
        gap_id=f"gap-{kind.value.replace('_', '-')}-{digest}",
        kind=kind,
        priority=priority,
        entity_id=entity,
        attribute_id=attribute,
        missing_attribute_ids=missing_attributes,
        derived_attribute_id=attribute if missing_attributes else None,
        target=target,
        description=description,
        follow_up_objective=follow_up,
    )


__all__ = ["CoverageService", "GapDrivenCollectionLoop"]

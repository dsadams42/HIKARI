"""Count distinct citations separately from declared independent sources."""

from collections.abc import Mapping, Sequence

from hikari.evidence.models import EvidenceFragment, SourceArtifact
from hikari.validation.models import ScientificValidationPolicy


def evidence_shortfall(
    policy: ScientificValidationPolicy,
    cited_fragments: Sequence[EvidenceFragment],
    artifacts: Mapping[str, SourceArtifact],
) -> str | None:
    if policy.require_evidence and (
        len({fragment.fragment_id for fragment in cited_fragments})
        < policy.minimum_evidence_fragments
    ):
        return "Required distinct supporting evidence fragments are incomplete."
    if policy.minimum_independent_sources:
        groups_by_hash: dict[str, set[str]] = {}
        for artifact_id in {fragment.artifact_id for fragment in cited_fragments}:
            if (artifact := artifacts.get(artifact_id)) is None:
                continue
            group = artifact.metadata.get("independent_source_id")
            if isinstance(group, str) and group.strip():
                groups_by_hash.setdefault(artifact.content_hash, set()).add(group.strip())
        # Byte-identical material cannot create independence, even if asserted
        # under different labels. Merge those declared groups transitively.
        components: list[set[str]] = []
        for groups in groups_by_hash.values():
            merged = set(groups)
            disjoint = []
            for component in components:
                if merged & component:
                    merged.update(component)
                else:
                    disjoint.append(component)
            components = [*disjoint, merged]
        if len(components) < policy.minimum_independent_sources:
            return "Required independent source groups are incomplete or undeclared."
    return None

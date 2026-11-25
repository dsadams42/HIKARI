"""Deterministic derivation-lineage reconstruction."""

from __future__ import annotations

from dataclasses import dataclass

from hikari.evidence.models import Derivation, EvidenceFragment, Observation


@dataclass(frozen=True)
class ObservationLineage:
    observation_ids: tuple[str, ...]
    derivation_ids: tuple[str, ...]
    evidence_fragment_ids: tuple[str, ...]
    artifact_ids: tuple[str, ...]


class LineageGraph:
    """Indexes derivations by output and traces transitive inputs."""

    def __init__(
        self,
        *,
        derivations: list[Derivation],
        observations: list[Observation],
        fragments: list[EvidenceFragment],
    ) -> None:
        self._by_output: dict[str, Derivation] = {}
        for derivation in derivations:
            if derivation.output_observation_id in self._by_output:
                raise ValueError(
                    "multiple derivations produce observation "
                    f"{derivation.output_observation_id}"
                )
            self._by_output[derivation.output_observation_id] = derivation
        observation_ids = [observation.observation_id for observation in observations]
        if len(observation_ids) != len(set(observation_ids)):
            raise ValueError("duplicate observation identifiers")
        fragment_ids = [fragment.fragment_id for fragment in fragments]
        if len(fragment_ids) != len(set(fragment_ids)):
            raise ValueError("duplicate fragment identifiers")
        self._observations = {
            observation.observation_id: observation for observation in observations
        }
        self._fragments = {fragment.fragment_id: fragment for fragment in fragments}

    def trace_observation(self, observation_id: str) -> ObservationLineage:
        observations: set[str] = set()
        derivations: list[str] = []
        fragment_ids: set[str] = set()
        active: set[str] = set()

        def visit(current: str) -> None:
            if current in active:
                raise ValueError(f"cyclic derivation lineage at {current}")
            if current in observations:
                return
            active.add(current)
            derivation = self._by_output.get(current)
            observation = self._observations.get(current)
            if observation is None:
                raise ValueError(f"lineage references unknown observation: {current}")
            fragment_ids.update(observation.evidence_fragment_ids)
            if derivation is not None:
                fragment_ids.update(derivation.evidence_fragment_ids)
                for input_id in sorted(derivation.input_observation_ids):
                    visit(input_id)
                derivations.append(derivation.derivation_id)
            observations.add(current)
            active.remove(current)

        visit(observation_id)
        missing_fragments = fragment_ids - set(self._fragments)
        if missing_fragments:
            raise ValueError(
                f"lineage references unknown fragments: {sorted(missing_fragments)}"
            )
        return ObservationLineage(
            observation_ids=tuple(sorted(observations)),
            derivation_ids=tuple(derivations),
            evidence_fragment_ids=tuple(sorted(fragment_ids)),
            artifact_ids=tuple(
                sorted(
                    {
                        self._fragments[fragment_id].artifact_id
                        for fragment_id in fragment_ids
                    }
                )
            ),
        )

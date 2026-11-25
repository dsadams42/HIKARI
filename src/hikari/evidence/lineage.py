"""Deterministic derivation-lineage reconstruction."""

from __future__ import annotations

from dataclasses import dataclass

from hikari.evidence.models import Derivation


@dataclass(frozen=True)
class ObservationLineage:
    observation_ids: tuple[str, ...]
    derivation_ids: tuple[str, ...]


class LineageGraph:
    """Indexes derivations by output and traces transitive inputs."""

    def __init__(self, *, derivations: list[Derivation]) -> None:
        self._by_output: dict[str, Derivation] = {}
        for derivation in derivations:
            if derivation.output_observation_id in self._by_output:
                raise ValueError(
                    "multiple derivations produce observation "
                    f"{derivation.output_observation_id}"
                )
            self._by_output[derivation.output_observation_id] = derivation

    def trace_observation(self, observation_id: str) -> ObservationLineage:
        observations: set[str] = set()
        derivations: list[str] = []
        active: set[str] = set()

        def visit(current: str) -> None:
            if current in active:
                raise ValueError(f"cyclic derivation lineage at {current}")
            if current in observations:
                return
            active.add(current)
            derivation = self._by_output.get(current)
            if derivation is not None:
                for input_id in sorted(derivation.input_observation_ids):
                    visit(input_id)
                derivations.append(derivation.derivation_id)
            observations.add(current)
            active.remove(current)

        visit(observation_id)
        return ObservationLineage(
            observation_ids=tuple(sorted(observations)),
            derivation_ids=tuple(derivations),
        )

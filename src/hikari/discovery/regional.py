"""Run-time search routing proved by task-specific research."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from hikari.discovery.service import DiscoveryObjective
from hikari.discovery.terminology import normalized_text

PublicPhrase = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120,
    pattern=r"^[\p{L}\p{M}\p{N}][\p{L}\p{M}\p{N} '\x{2019}-]*$")]
TaskPath = Annotated[str, StringConstraints(max_length=160, pattern=r"^[\w-]+(?:\.[\w-]+)*$")]
Publisher = Annotated[str, StringConstraints(to_lower=True, max_length=253,
    pattern=r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")]


class RegionalSearchProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    place: PublicPhrase
    language: Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,2}$")]
    search_terms: tuple[PublicPhrase, ...] = Field(min_length=1, max_length=4)
    preferred_domains: tuple[Publisher, ...] = Field(min_length=1, max_length=8)


class RegionalDiscoveryPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    task_parameter: TaskPath | None = None
    profiles: tuple[RegionalSearchProfile, ...] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def require_unambiguous_regions(self) -> RegionalDiscoveryPolicy:
        if len({normalized_text(item.place) for item in self.profiles}) != len(self.profiles):
            raise ValueError("Each research profile needs a distinct place.")
        if len(self.profiles) > 1 and self.task_parameter is None:
            raise ValueError("Bind multiple research profiles to a task parameter.")
        return self

    def apply(self, parameters: dict[str, Any], objective: DiscoveryObjective) -> DiscoveryObjective:
        if self.task_parameter:
            from hikari.compiler.conditions import value_at_path

            place = value_at_path(parameters, self.task_parameter)
            if not isinstance(place, str) or not place.strip():
                raise ValueError(f"Bind the reviewed research location through {self.task_parameter}.")
            chosen = next((item for item in self.profiles if normalized_text(item.place) == normalized_text(place)), None)
            if chosen is None:
                raise ValueError(f"Prepare and approve discovery research for {place} before running this workflow.")
        else:
            chosen = self.profiles[0]
        conflicting_profiles = {normalized_text(item.place) for item in self.profiles if item != chosen}
        if any(normalized_text(place) in conflicting_profiles for place in objective.geographic_constraints):
            raise ValueError(f"A discovery request includes a different reviewed region from {chosen.place}.")
        if objective.entity_target is None and objective.geographic_constraints and not any(
            normalized_text(item) == normalized_text(chosen.place) for item in objective.geographic_constraints
        ):
            raise ValueError(f"Include the reviewed locality {chosen.place} in the supplied discovery geography.")
        geography = (*objective.geographic_constraints, chosen.place)
        return objective.model_copy(update={
            "geographic_constraints": tuple(dict.fromkeys(geography)),
            "regional_terms": chosen.search_terms,
            "preferred_domains": tuple(dict.fromkeys((*objective.preferred_domains, *chosen.preferred_domains))),
        })

    def refresh(self, new: RegionalDiscoveryPolicy) -> RegionalDiscoveryPolicy:
        if self.task_parameter != new.task_parameter:
            raise ValueError("Keep the approved geographic task parameter when refreshing research.")
        combined = {normalized_text(item.place): item for item in (*self.profiles, *new.profiles)}
        return RegionalDiscoveryPolicy(task_parameter=self.task_parameter, profiles=tuple(combined.values()))

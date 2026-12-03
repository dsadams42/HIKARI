"""Reproducible sampling from an explicit bounded frame."""

import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Literal, Mapping

from pydantic import Field, model_validator

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.profile import read_dataset
from hikari.inventory.workflow_adapters import OperatorConfig, OperatorDefinition


class SamplingPolicy(OperatorConfig):
    method: Literal["simple_random", "stratified_random", "systematic", "targeted"]
    target_population: str = Field(min_length=1, max_length=500)
    seed: int = Field(ge=0, le=2**64-1, strict=True)
    unit_id_field: str = Field(min_length=1, max_length=256)
    stratum_field: str | None = Field(default=None, min_length=1, max_length=256)
    sample_size: int = Field(ge=1, le=5000, strict=True)

    @model_validator(mode="after")
    def check_sampling_scope(self):
        if (self.method == "stratified_random") != (self.stratum_field is not None):
            raise ValueError("A stratum field is required only for stratified sampling.")
        return self


def _frame_key(row: dict, field: str) -> str:
    key = row.get(field)
    if type(key) not in {str, int} or key == "":
        raise ValueError(f"The declared sampling field {field} requires nonempty string or integer identifiers.")
    return json.dumps(key, ensure_ascii=False)


def _sample(policy: SamplingPolicy, paths: Mapping[str, Path], *, workspace: Path,
            provider: AcquisitionProvider | None) -> dict[str, bytes]:
    dataset = read_dataset(paths["frame"])
    if dataset.metadata.format == "geojson":
        raise ValueError("Provide an explicit tabular sampling frame with identifiers and relevant strata.")
    randomizer = random.Random(policy.seed)
    units, groups = set(), defaultdict(list)
    for index, row in enumerate(dataset.records, start=1):
        key = _frame_key(row, policy.unit_id_field)
        if key in units:
            raise ValueError("The sampling frame contains duplicate unit identifiers.")
        units.add(key)
        stratum = _frame_key(row, policy.stratum_field) if policy.stratum_field else "null"
        groups[stratum].append((index, row[policy.unit_id_field]))
    if not groups or len(groups) > 200:
        raise ValueError("Use a nonempty frame with no more than 200 explicit strata.")
    if policy.sample_size * len(groups) > 5000:
        raise ValueError("The requested allocation exceeds the sample size limit.")
    selection, allocations = [], []
    for stratum, entries in sorted(groups.items()):
        count = len(entries)
        size = min(policy.sample_size, count)
        probability = None if policy.method == "targeted" else {"numerator": size, "denominator": count}
        if policy.method == "systematic":
            start = randomizer.randrange(count)
            offsets = [(start + index * count // size) % count for index in range(size)]
        elif policy.method == "targeted":
            offsets = range(size)
        else:
            offsets = randomizer.sample(range(count), size)
        allocations.append({"stratum": json.loads(stratum), "frame_count": count, "sample_count": size,
                            "requested_count": policy.sample_size, "inclusion_probability": probability})
        selection.extend({"stratum": json.loads(stratum), "source_row": entries[index][0],
                          "unit_id": entries[index][1], "inclusion_probability": probability} for index in sorted(offsets))
    result = {"sampling_design": policy.model_dump(mode="json"), "source_sha256": dataset.metadata.source_sha256,
              "frame_records": len(dataset.records), "selection": selection, "allocations": allocations,
              "replacement": False, "probability_design": policy.method != "targeted", "review_required": True,
              "limitations": ["Inclusion probabilities refer only to the supplied frame. Assess frame coverage and ordering before inference."]}
    return {"sample": json.dumps(result, sort_keys=True, ensure_ascii=False).encode()}


SAMPLING_OPERATORS = {
    "sampling_design": OperatorDefinition("sampling_design", "1.0.0", SamplingPolicy,
        {"frame": ("scientific_dataset",)}, {"sample": "scientific_sampling_report"}, _sample),
}

"""Criterion-level dataset fitness assessment with bounded evidence."""

import json
from pathlib import Path
from typing import Annotated, Literal, Mapping

from pydantic import Field, model_validator

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.profile import DatasetProfile
from hikari.inventory.tables import read_document
from hikari.inventory.workflow_adapters import OperatorConfig, OperatorDefinition


class RequiredFields(OperatorConfig):
    kind: Literal["required_fields"]
    fields: tuple[str, ...] = Field(min_length=1, max_length=80)


class FullDatasetCompleteness(OperatorConfig):
    kind: Literal["full_dataset_completeness"]
    field: str = Field(min_length=1, max_length=256)
    minimum_share: float = Field(ge=0, le=1)


class ScientificJudgment(OperatorConfig):
    kind: Literal["scientific_judgment"]
    requirement: str = Field(min_length=1, max_length=500)


Criterion = Annotated[RequiredFields | FullDatasetCompleteness | ScientificJudgment, Field(discriminator="kind")]


class DatasetFitnessPolicy(OperatorConfig):
    intended_use: str = Field(min_length=1, max_length=500)
    criteria: tuple[Criterion, ...] = Field(min_length=1, max_length=60)

    @model_validator(mode="after")
    def distinct_criteria(self):
        if len({item.model_dump_json() for item in self.criteria}) != len(self.criteria):
            raise ValueError("Each criterion must be distinct.")
        return self


def _assess(config: DatasetFitnessPolicy, paths: Mapping[str, Path], *, workspace: Path,
            provider: AcquisitionProvider | None) -> dict[str, bytes]:
    content, digest = read_document(paths["profile"])
    profile = DatasetProfile.model_validate_json(content)
    columns = {column.name: column for column in profile.columns}
    findings = []
    for policy in config.criteria:
        if isinstance(policy, RequiredFields):
            missing = sorted(set(policy.fields) - set(profile.metadata.field_names))
            status = "not_satisfied" if missing else "satisfied"
            finding = {"missing_fields": missing, "basis": "field names in the profiled dataset"}
        elif isinstance(policy, FullDatasetCompleteness):
            if policy.field not in profile.metadata.field_names:
                status, finding = "not_satisfied", {"basis": "field absent"}
            elif (profile.mode != "full" or not profile.profiled_record_count or policy.field not in columns
                    or profile.profiled_record_count != profile.metadata.record_count):
                status, finding = "insufficient_evidence", {"basis": "a nonempty full-profile column is required"}
            else:
                observed = 1 - columns[policy.field].missing_rate
                status = "satisfied" if observed >= policy.minimum_share else "not_satisfied"
                finding = {"basis": "full-profile nonmissing share", "observed_share": observed,
                           "records": profile.profiled_record_count}
        else:
            status, finding = "requires_scientific_judgment", {"basis": "the stated requirement requires scientific review"}
        findings.append({"criterion": policy.model_dump(mode="json"), "status": status, **finding})
    statuses = {item["status"] for item in findings}
    conclusion = "insufficient_for_use" if "not_satisfied" in statuses else (
        "criteria_satisfied_pending_review" if statuses == {"satisfied"} else "indeterminate")
    result = {"intended_use": config.intended_use, "profile_sha256": digest,
              "dataset_sha256": profile.metadata.source_sha256,
              "finding": conclusion, "criteria": findings, "review_required": True}
    return {"assessment": json.dumps(result, sort_keys=True).encode()}


DATASET_FITNESS_OPERATORS = {
    "fitness_for_use_assessment": OperatorDefinition(
        "fitness_for_use_assessment", "1.0.0", DatasetFitnessPolicy, {"profile": ("dataset_profile",)},
        {"assessment": "fitness_for_use_assessment"}, _assess,
    ),
}

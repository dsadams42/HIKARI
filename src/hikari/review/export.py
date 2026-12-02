"""Status-separated scientific exports with portable provenance."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from hikari.persistence.repository import ScientificRepository
from hikari.projects.output_design import OutputDesign
from hikari.review.models import ExportManifest, InvalidReviewTransition, ReviewStatus
from hikari.review.service import ReviewService


_EXPORT_GROUPS = {
    ReviewStatus.DRAFT: "draft",
    ReviewStatus.ACCEPTED: "accepted",
    ReviewStatus.REJECTED: "rejected",
    ReviewStatus.CORRECTED: "corrected",
    ReviewStatus.DEFERRED: "unresolved",
}


class ScientificExporter:
    def __init__(
        self, repository: ScientificRepository, review_service: ReviewService
    ) -> None:
        self.repository = repository
        self.review_service = review_service

    def export(
        self,
        destination: Path,
        *,
        output_schema: dict[str, Any],
        workflow_run_id: str,
        fixed_evidence: dict[str, Any] | None = None,
        output_design: OutputDesign | None = None,
    ) -> ExportManifest:
        if output_design is not None:
            output_schema = output_design.export_schema()
        Draft202012Validator.check_schema(output_schema)
        destination.mkdir(parents=True, exist_ok=True)
        grouped: dict[str, list[Any]] = {name: [] for name in _EXPORT_GROUPS.values()}
        scoped_observations = self.repository.list_observations(
            workflow_run_id=workflow_run_id
        )
        normalized_inputs = set(
            self.repository.entity_normalization_input_ids(
                workflow_run_id=workflow_run_id
            )
        )
        export_observations = tuple(
            item
            for item in scoped_observations
            if item.observation_id not in normalized_inputs
        )
        for observation in export_observations:
            status = self.review_service.status(observation.observation_id)
            if status is ReviewStatus.ACCEPTED:
                try:
                    self.review_service.require_technically_acceptable(observation)
                except InvalidReviewTransition as exc:
                    raise ValueError(f"Accepted observation {observation.observation_id}: {exc}") from exc
            grouped[_EXPORT_GROUPS[status]].append(observation)

        properties = list(output_schema.get("properties", {}))
        records = {
            name: self._designed_records(observations, output_design) if output_design else self._records_for(
                observations,
                include_entity_id="entity_id" in properties,
                include_evidence_fragment_ids="evidence_fragment_ids" in properties,
            )
            for name, observations in grouped.items()
        }
        validator = Draft202012Validator(
            output_schema, format_checker=Draft202012Validator.FORMAT_CHECKER
        )
        for index, record in enumerate(records["accepted"]):
            errors = sorted(validator.iter_errors(record), key=lambda error: list(error.path))
            if errors:
                raise ValueError(
                    f"accepted record {index} violates output schema: {errors[0].message}"
                )

        files: dict[str, str] = {}
        for group, group_records in records.items():
            json_path = destination / f"{group}.json"
            csv_path = destination / f"{group}.csv"
            json_path.write_text(
                json.dumps(group_records, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            csv_records = (
                [{name: json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value
                  for name, value in record.items()} for record in group_records]
                if output_design else group_records
            )
            self._write_csv(csv_path, csv_records, properties)
            files[f"{group}_json"] = json_path.name
            files[f"{group}_csv"] = csv_path.name

        provenance = self._provenance(export_observations)
        if fixed_evidence is not None:
            provenance["fixed_evidence"] = fixed_evidence
        provenance_path = destination / "provenance.json"
        provenance_path.write_text(
            json.dumps(provenance, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        files["provenance"] = provenance_path.name
        schema_digest = hashlib.sha256(
            json.dumps(output_schema, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        manifest = ExportManifest(
            counts={name: len(group_records) for name, group_records in records.items()},
            files=files,
            output_schema_digest=schema_digest,
        )
        manifest_path = destination / "manifest.json"
        manifest_path.write_text(
            manifest.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        return manifest

    def _designed_records(self, observations: list[Any], design: OutputDesign) -> list[dict[str, Any]]:
        """Keep each scientific observation and its own citations together."""
        fields = {field.name: field for field in design.fields}
        records = []
        for observation in observations:
            field = fields.get(observation.attribute_id)
            if field is None:
                continue
            record = {design.entity_id_column: observation.entity_id} if design.entity_id_column else {}
            record[field.name] = observation.value
            if field.include_source:
                sources = []
                for fragment_id in dict.fromkeys(observation.evidence_fragment_ids):
                    fragment = self.repository.get_fragment(fragment_id)
                    artifact = self.repository.get_artifact(fragment.artifact_id)
                    sources.append({
                        "source_uri": artifact.source_uri, "fragment_id": fragment_id,
                        "locator": fragment.location.model_dump(mode="json", exclude_none=True),
                    })
                record[field.source_column] = sources
            records.append(record)
        return records

    @staticmethod
    def _records_for(
        observations: list[Any],
        *,
        include_entity_id: bool,
        include_evidence_fragment_ids: bool,
    ) -> list[dict[str, Any]]:
        by_entity: dict[str, dict[str, Any]] = {}
        evidence_by_entity: dict[str, set[str]] = {}
        for observation in observations:
            initial = {"entity_id": observation.entity_id} if include_entity_id else {}
            record = by_entity.setdefault(observation.entity_id, initial)
            evidence_by_entity.setdefault(observation.entity_id, set()).update(
                observation.evidence_fragment_ids
            )
            if observation.attribute_id in record:
                if (
                    observation.attribute_id == "entity_id"
                    and observation.value == observation.entity_id
                ):
                    continue
                raise ValueError(
                    "multiple observations for one entity and attribute require an "
                    "explicit project record key"
                )
            record[observation.attribute_id] = observation.value
        if include_evidence_fragment_ids:
            for entity_id, record in by_entity.items():
                record["evidence_fragment_ids"] = sorted(evidence_by_entity[entity_id])
        return [by_entity[key] for key in sorted(by_entity)]

    @staticmethod
    def _write_csv(
        path: Path, records: list[dict[str, Any]], properties: list[str]
    ) -> None:
        fieldnames = properties or sorted({key for record in records for key in record})
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="raise")
            writer.writeheader()
            writer.writerows(records)

    def _provenance(self, scoped_observations: tuple[Any, ...]) -> dict[str, Any]:
        observations: dict[str, Any] = {}
        review_history: dict[str, Any] = {}
        translations: dict[str, Any] = {}
        interpretations: dict[str, Any] = {}
        scoped_ids = {item.observation_id for item in scoped_observations}
        for observation in scoped_observations:
            lineage = self.repository.reconstruct_lineage(observation.observation_id)
            observations[observation.observation_id] = {
                key: list(value)
                for key, value in vars(lineage).items()
            }
            revalidations = [
                item.model_dump(mode="json")
                for item in self.repository.validations_for(observation.observation_id)
                if item.details.get("collection_revalidation")
            ]
            if revalidations:
                observations[observation.observation_id]["collection_revalidations"] = revalidations
            for translation_id in lineage.translation_ids:
                translations[translation_id] = self.repository.get_translation(
                    translation_id
                ).model_dump(mode="json")
            for interpretation_id in lineage.translation_interpretation_ids:
                interpretations[interpretation_id] = (
                    self.repository.get_translation_interpretation(
                        interpretation_id
                    ).model_dump(mode="json")
                )
            history = self.review_service.history(observation.observation_id)
            if history:
                review_history[observation.observation_id] = [
                    event.model_dump(mode="json") for event in history
                ]
        return {
            "observations": observations,
            "translations": translations,
            "translation_interpretations": interpretations,
            "review_history": review_history,
            "corrections": [
                correction.model_dump(mode="json")
                for correction in self.repository.list_corrections()
                if correction.original_observation_id in scoped_ids
                or correction.corrected_observation_id in scoped_ids
            ],
        }


__all__ = ["ScientificExporter"]

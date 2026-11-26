"""Run supervised pilots and bootstrap only from reviewed scientific work."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from hikari.acquisition.base import AcquisitionProvider
from hikari.application.services import ResearchApplication
from hikari.collection.models import CollectionBudget, CollectionRun
from hikari.collection.service import CollectionCoordinator
from hikari.collection.store import CollectionStore
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.discovery.service import DiscoveryObjective
from hikari.projects.models import ProjectPackage
from hikari.review.models import ReviewStatus


class PilotModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)


class PilotDemonstrationExport(PilotModel):
    collection_id: str
    demonstration_directory: Path
    input_path: Path
    output_path: Path
    review_path: Path
    evidence_directory: Path
    accepted_observation_ids: tuple[str, ...]
    excluded_observation_ids: tuple[str, ...]


class SupervisedPilotService:
    def __init__(self, coordinator: CollectionCoordinator) -> None:
        self.coordinator = coordinator

    def start(
        self,
        package: ProjectPackage,
        task: ScientificTask,
        *,
        provider: AcquisitionProvider,
        objective: DiscoveryObjective,
        pilot_id: str,
        budget: CollectionBudget,
    ) -> CollectionRun:
        if not package.package_version.endswith(("-provisional", "-hybrid")):
            raise ValueError("supervised pilot requires a provisional or hybrid package")
        return self.coordinator.start(
            package,
            task,
            provider=provider,
            objective=objective,
            collection_id=pilot_id,
            approval=ExecutionApproval.APPROVED,
            budget=budget,
        )


class PilotDemonstrationExporter:
    def __init__(
        self, application: ResearchApplication, collection_store: CollectionStore
    ) -> None:
        self.application = application
        self.collection_store = collection_store

    def export(
        self, collection_id: str, collection_root: Path
    ) -> PilotDemonstrationExport:
        run = self.collection_store.get(collection_id)
        original_ids = tuple(
            dict.fromkeys(
                identifier
                for collection_round in run.rounds
                for identifier in collection_round.observation_ids
            )
        )
        if not original_ids:
            raise ValueError("pilot contains no observations to review")
        accepted_ids: list[str] = []
        excluded_ids: list[str] = []
        review_payload: dict[str, Any] = {
            "collection_id": run.collection_id,
            "package_digest": run.package_digest,
            "package_version": run.package_content.get("package_version"),
            "generated_observation_ids": list(original_ids),
            "review_history": {},
            "corrections": [],
        }
        for identifier in original_ids:
            status = self.application.review.status(identifier)
            review_payload["review_history"][identifier] = [
                item.model_dump(mode="json")
                for item in self.application.review.history(identifier)
            ]
            if status is ReviewStatus.DRAFT:
                raise ValueError(
                    f"pilot contains unreviewed observation: {identifier}"
                )
            if status is ReviewStatus.ACCEPTED:
                accepted_ids.append(identifier)
                continue
            excluded_ids.append(identifier)
            if status is not ReviewStatus.CORRECTED:
                continue
            corrections = self.application.repository.corrections_for(identifier)
            if not corrections:
                raise ValueError(f"corrected pilot observation has no correction: {identifier}")
            correction = corrections[-1]
            replacement_id = correction.corrected_observation_id
            replacement_status = self.application.review.status(replacement_id)
            review_payload["corrections"].append(
                correction.model_dump(mode="json")
            )
            review_payload["review_history"][replacement_id] = [
                item.model_dump(mode="json")
                for item in self.application.review.history(replacement_id)
            ]
            if replacement_status is ReviewStatus.DRAFT:
                raise ValueError(
                    f"pilot contains unreviewed corrected observation: {replacement_id}"
                )
            if replacement_status is ReviewStatus.ACCEPTED:
                accepted_ids.append(replacement_id)
            else:
                excluded_ids.append(replacement_id)
        if not accepted_ids:
            raise ValueError("pilot has no accepted observations for a positive demonstration")

        collection_root.mkdir(parents=True, exist_ok=True)
        existing = sorted(collection_root.glob("example_*"))
        destination = collection_root / f"example_{len(existing) + 1:03d}"
        destination.mkdir(parents=True, exist_ok=False)
        input_path = destination / "input.json"
        output_path = destination / "output.csv"
        review_directory = destination / "reviews"
        evidence_directory = destination / "evidence"
        review_directory.mkdir()
        evidence_directory.mkdir()
        input_path.write_text(
            json.dumps(run.task.model_dump(mode="json"), indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        rows, fieldnames = self._rows(tuple(accepted_ids))
        with output_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        review_path = review_directory / "review.json"
        review_path.write_text(
            json.dumps(review_payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        artifact_ids = tuple(
            dict.fromkeys(
                identifier
                for collection_round in run.rounds
                for identifier in collection_round.artifact_ids
            )
        )
        for artifact_id in artifact_ids:
            (evidence_directory / f"{artifact_id}.bin").write_bytes(
                self.application.artifacts.read_bytes(artifact_id)
            )
        return PilotDemonstrationExport(
            collection_id=run.collection_id,
            demonstration_directory=destination,
            input_path=input_path,
            output_path=output_path,
            review_path=review_path,
            evidence_directory=evidence_directory,
            accepted_observation_ids=tuple(accepted_ids),
            excluded_observation_ids=tuple(excluded_ids),
        )

    def _rows(
        self, accepted_ids: tuple[str, ...]
    ) -> tuple[list[dict[str, Any]], tuple[str, ...]]:
        by_entity: dict[str, dict[str, Any]] = {}
        attributes: list[str] = []
        for identifier in accepted_ids:
            observation = self.application.repository.get_observation(identifier)
            row = by_entity.setdefault(
                observation.entity_id, {"entity_id": observation.entity_id}
            )
            if observation.attribute_id in row:
                raise ValueError(
                    "accepted pilot contains multiple values for "
                    f"{observation.entity_id}:{observation.attribute_id}"
                )
            row[observation.attribute_id] = observation.value
            if observation.unit is not None:
                row[f"{observation.attribute_id}_unit"] = observation.unit
            if observation.attribute_id not in attributes:
                attributes.append(observation.attribute_id)
        fieldnames = ["entity_id"]
        for attribute in sorted(attributes):
            fieldnames.append(attribute)
            if any(f"{attribute}_unit" in row for row in by_entity.values()):
                fieldnames.append(f"{attribute}_unit")
        return (
            [
                {field: row.get(field, "") for field in fieldnames}
                for _, row in sorted(by_entity.items())
            ],
            tuple(fieldnames),
        )


__all__ = [
    "PilotDemonstrationExport",
    "PilotDemonstrationExporter",
    "SupervisedPilotService",
]

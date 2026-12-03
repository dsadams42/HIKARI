"""Approved byte-preserving dataset access and sample acquisition."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Mapping

from pydantic import Field, field_validator

from hikari.acquisition.base import AcquisitionProvider
from hikari.acquisition.direct import DirectHttpAcquisitionProvider
from hikari.acquisition.models import RetrievalRequest
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.inventory.catalog import public_uri_key
from hikari.inventory.tables import read_json
from hikari.inventory.workflow_adapters import ArtifactPayload, OperatorConfig, OperatorDefinition


DATASET_MEDIA_SUFFIX = {
    "application/json": ".json", "text/csv": ".csv", "text/tab-separated-values": ".tsv",
    "application/x-ndjson": ".jsonl", "application/geo+json": ".geojson",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.apache.parquet": ".parquet",
}


class DatasetAccessPolicy(OperatorConfig):
    approved_endpoint: str = Field(max_length=2048)
    max_sample_bytes: int = Field(default=1024 * 1024, ge=1, le=8 * 1024 * 1024, strict=True)

    @field_validator("approved_endpoint")
    @classmethod
    def approved_public_endpoint(cls, uri: str) -> str:
        if public_uri_key(uri) is None:
            raise ValueError("Use an explicitly approved public endpoint without access credentials.")
        return uri


def _access(policy: DatasetAccessPolicy, inputs: Mapping[str, Path], *, workspace: Path,
            provider: AcquisitionProvider | None) -> dict[str, bytes | ArtifactPayload]:
    if not isinstance(provider, (DirectHttpAcquisitionProvider, ReplayAcquisitionProvider)):
        raise ValueError("Dataset samples require approved direct HTTP or byte-preserving replay.")
    documentation = None
    if "brief" in inputs:
        brief, digest = read_json(inputs["brief"])
        if not isinstance(brief, dict) or not isinstance(candidates := brief.get("candidates"), list):
            raise ValueError("Expected an acquisition brief with candidate records.")
        documentation = next((item for item in candidates if isinstance(item, dict) and
                              _attests_endpoint(item, policy.approved_endpoint)), None)
        if documentation is None:
            raise ValueError("The acquisition brief does not document the approved dataset endpoint.")
    else:
        digest = None

    with provider.budget.limit(requests=1, bytes_=policy.max_sample_bytes):
        response = provider.retrieve(RetrievalRequest(
            request_id="dataset-sample-" + hashlib.sha256(policy.approved_endpoint.encode()).hexdigest()[:16],
            uri=policy.approved_endpoint,
        ))
    media = response.media_type.split(";", 1)[0].strip().lower()
    if media not in DATASET_MEDIA_SUFFIX or not response.content or len(response.content) > policy.max_sample_bytes:
        raise ValueError("The endpoint did not return a supported bounded dataset sample.")
    report = {
        "dataset_documented": documentation is not None, "access_mechanism_identified": True,
        "access_attempted": True, "access_verified": True, "sample_acquired": True,
        "sample_inspected": False, "scientific_fitness_assessed": False,
        "provider": response.provider, "acquisition_mode": response.mode.value,
        "source_uri": response.uri, "sample_sha256": response.content_hash, "sample_bytes": len(response.content),
        "retrieved_at": response.retrieved_at.isoformat(), "media_type": media, "brief_sha256": digest,
        "documented_candidate": documentation.get("uri") if documentation else None,
        "limitations": ["Completeness, licensing, and fitness require separate assessment."],
    }
    return {"assessment": json.dumps(report, sort_keys=True).encode(), "sample": ArtifactPayload(response.content, media)}


def _attests_endpoint(candidate: dict, endpoint: str) -> bool:
    expected = public_uri_key(endpoint)
    leads = candidate.get("resources", [])
    return public_uri_key(str(candidate.get("uri", ""))) == expected or (
        isinstance(leads, list) and any(isinstance(item, dict) and
            public_uri_key(str(item.get("uri", item.get("url", "")))) == expected for item in leads)
    )


DATASET_ACCESS_OPERATORS = {
    "dataset_access_assessment": OperatorDefinition(
        "dataset_access_assessment", "1.0.0", DatasetAccessPolicy, {"brief": ("acquisition_brief",)},
        {"assessment": "dataset_access_report", "sample": "scientific_dataset"}, _access,
        optional_inputs=frozenset({"brief"}), requires_provider=True,
    ),
}

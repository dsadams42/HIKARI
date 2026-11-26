"""Treatment-neutral comparison of scientific acquisition providers."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from hikari.acquisition.base import AcquisitionError, AcquisitionProvider
from hikari.acquisition.models import SearchRequest


class _EvaluationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AcquisitionComparisonCase(_EvaluationModel):
    case_id: str = Field(min_length=1)
    query: str = Field(min_length=1)
    relevant_uris: frozenset[str] = frozenset()
    limit: int = Field(default=10, ge=1)


class AcquisitionCaseResult(_EvaluationModel):
    case_id: str
    query: str
    candidate_uris: tuple[str, ...]
    relevant_candidate_uris: tuple[str, ...]
    runtime_seconds: float = Field(ge=0)
    error_type: str | None = None
    error_summary: str | None = None


class AcquisitionProviderMetrics(_EvaluationModel):
    queries_attempted: int = Field(ge=0)
    queries_succeeded: int = Field(ge=0)
    failures: int = Field(ge=0)
    candidates: int = Field(ge=0)
    unique_candidates: int = Field(ge=0)
    duplicate_candidates: int = Field(ge=0)
    relevant_candidates: int = Field(ge=0)
    relevant_recall: float = Field(ge=0, le=1)
    acquisition_requests: int = Field(ge=0)
    acquisition_results: int = Field(ge=0)
    acquisition_bytes: int = Field(ge=0)
    runtime_seconds: float = Field(ge=0)


class AcquisitionProviderTreatmentResult(_EvaluationModel):
    treatment_id: str
    provider: str
    case_results: tuple[AcquisitionCaseResult, ...]
    metrics: AcquisitionProviderMetrics


class AcquisitionProviderComparison(_EvaluationModel):
    experiment_id: str
    cases: tuple[AcquisitionComparisonCase, ...]
    treatments: dict[str, AcquisitionProviderTreatmentResult]
    limitations: tuple[str, ...] = (
        "Acquisition provider corpora and ranking behavior can differ; identical queries "
        "do not imply identical accessible evidence.",
        "Discovery relevance metrics do not establish scientific correctness.",
    )


@dataclass(frozen=True)
class AcquisitionProviderReportPaths:
    json_path: Path
    markdown_path: Path


def compare_acquisition_providers(
    *,
    experiment_id: str,
    cases: tuple[AcquisitionComparisonCase, ...],
    providers: dict[str, AcquisitionProvider],
) -> AcquisitionProviderComparison:
    """Run the same controlled search cases against separately labelled providers."""

    treatments: dict[str, AcquisitionProviderTreatmentResult] = {}
    total_relevant = len({uri for case in cases for uri in case.relevant_uris})
    for treatment_id, provider in providers.items():
        case_results: list[AcquisitionCaseResult] = []
        all_candidates: list[str] = []
        relevant_found: set[str] = set()
        provider_name = treatment_id
        started = time.perf_counter()
        for case in cases:
            case_started = time.perf_counter()
            try:
                response = provider.search(
                    SearchRequest(
                        request_id=f"{experiment_id}:{treatment_id}:{case.case_id}",
                        query=case.query,
                        limit=case.limit,
                    )
                )
            except AcquisitionError as exc:
                case_results.append(
                    AcquisitionCaseResult(
                        case_id=case.case_id,
                        query=case.query,
                        candidate_uris=(),
                        relevant_candidate_uris=(),
                        runtime_seconds=time.perf_counter() - case_started,
                        error_type=type(exc).__name__,
                        error_summary=_redacted_error(exc),
                    )
                )
                continue
            provider_name = response.provider
            candidate_uris = tuple(item.uri for item in response.candidates)
            relevant = tuple(uri for uri in candidate_uris if uri in case.relevant_uris)
            all_candidates.extend(candidate_uris)
            relevant_found.update(relevant)
            case_results.append(
                AcquisitionCaseResult(
                    case_id=case.case_id,
                    query=case.query,
                    candidate_uris=candidate_uris,
                    relevant_candidate_uris=relevant,
                    runtime_seconds=time.perf_counter() - case_started,
                )
            )
        unique_candidates = len(set(all_candidates))
        failures = sum(item.error_type is not None for item in case_results)
        metrics = AcquisitionProviderMetrics(
            queries_attempted=len(cases),
            queries_succeeded=len(cases) - failures,
            failures=failures,
            candidates=len(all_candidates),
            unique_candidates=unique_candidates,
            duplicate_candidates=len(all_candidates) - unique_candidates,
            relevant_candidates=len(relevant_found),
            relevant_recall=(len(relevant_found) / total_relevant if total_relevant else 1.0),
            acquisition_requests=provider.budget.requests,
            acquisition_results=provider.budget.results,
            acquisition_bytes=provider.budget.bytes,
            runtime_seconds=time.perf_counter() - started,
        )
        treatments[treatment_id] = AcquisitionProviderTreatmentResult(
            treatment_id=treatment_id,
            provider=provider_name,
            case_results=tuple(case_results),
            metrics=metrics,
        )
    return AcquisitionProviderComparison(
        experiment_id=experiment_id,
        cases=cases,
        treatments=treatments,
    )


def write_acquisition_provider_report(
    comparison: AcquisitionProviderComparison, destination: Path
) -> AcquisitionProviderReportPaths:
    destination.mkdir(parents=True, exist_ok=True)
    json_path = destination / "acquisition-provider-comparison.json"
    json_path.write_text(
        json.dumps(comparison.model_dump(mode="json"), indent=2, sort_keys=True),
        encoding="utf-8",
    )
    lines = [
        "# Acquisition provider comparison",
        "",
        f"Experiment: `{comparison.experiment_id}`",
        "",
        "| Treatment | Provider | Successful queries | Candidates | Relevant | Recall | Failures | Runtime (s) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for treatment_id, treatment in comparison.treatments.items():
        metrics = treatment.metrics
        lines.append(
            f"| {treatment_id} | {treatment.provider} | {metrics.queries_succeeded} / "
            f"{metrics.queries_attempted} | {metrics.candidates} | "
            f"{metrics.relevant_candidates} | {metrics.relevant_recall:.3f} | "
            f"{metrics.failures} | {metrics.runtime_seconds:.3f} |"
        )
    lines.extend(("", "## Limitations", ""))
    lines.extend(f"- {item}" for item in comparison.limitations)
    markdown_path = destination / "acquisition-provider-comparison.md"
    markdown_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return AcquisitionProviderReportPaths(
        json_path=json_path,
        markdown_path=markdown_path,
    )


def _redacted_error(exc: Exception) -> str:
    encoded = str(exc).encode("utf-8", errors="replace")
    digest = hashlib.sha256(encoded).hexdigest()
    return f"provider search failed; details redacted; sha256={digest}"


__all__ = [
    "AcquisitionComparisonCase",
    "AcquisitionProviderComparison",
    "AcquisitionProviderReportPaths",
    "compare_acquisition_providers",
    "write_acquisition_provider_report",
]

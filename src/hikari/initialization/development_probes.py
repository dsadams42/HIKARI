"""Evaluate adjudicated probes without opening an independent evaluation partition."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints

from hikari.backends.base import ReasoningBackend
from hikari.initialization.counterexamples import (
    MAX_DEVELOPMENT_SUITE_BYTES,
    DevelopmentCase,
    DevelopmentModel,
    DevelopmentSuite,
    Identifier,
    evaluate_development_suite,
    parse_development_suite,
)
from hikari.initialization.design_replay import (
    MAX_DESIGN_REPLAY_BYTES,
    snapshot_replay,
    validate_replay,
)
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage

Sha256 = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
OBSERVED_FAILURES = frozenset({
    "citation_mismatch", "conflicting_observations", "expected_abstention",
    "missing_observation", "unexpected_observation", "value_or_unit_mismatch",
})
UNVERIFIABLE_FAILURES = frozenset({"execution_unavailable", "unreached_evidence"})


class DevelopmentProbe(DevelopmentModel):
    probe_id: Identifier
    adjudication_id: Identifier
    case: DevelopmentCase


class DevelopmentProbeSet(DevelopmentModel):
    partition: Literal["development"]
    probes: tuple[DevelopmentProbe, ...] = Field(min_length=1, max_length=2)
    baseline_suite_sha256: Sha256 | None = None
    corpus_sha256: Sha256 | None = None


def load_development_probes(path: Path) -> DevelopmentProbeSet:
    with path.open("rb") as stream:
        content = stream.read(MAX_DEVELOPMENT_SUITE_BYTES + 1)
    if len(content) > MAX_DEVELOPMENT_SUITE_BYTES:
        raise ValueError("A development probe manifest must be under 64 KiB.")
    return DevelopmentProbeSet.model_validate_json(content.decode("utf-8-sig"))


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _task_fingerprint(case: DevelopmentCase) -> str:
    task = case.task
    conditions = {
        "parameters": task.parameters,
        "terminology": [" ".join(term.casefold().split()) for term in task.terminology],
        "row_target": task.row_target,
    }
    return _digest(json.dumps(conditions, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def _validate_probes(
    baseline: DevelopmentSuite, probes: DevelopmentProbeSet, replay: dict[str, Any],
) -> None:
    task_fingerprints = {_task_fingerprint(case) for case in baseline.cases}
    probe_ids: set[str] = set()
    documents = replay.get("documents", {})
    for probe in probes.probes:
        if probe.probe_id in probe_ids:
            raise ValueError(f"Duplicate development probe ID {probe.probe_id}.")
        probe_ids.add(probe.probe_id)
        task_fingerprint = _task_fingerprint(probe.case)
        if task_fingerprint in task_fingerprints:
            raise ValueError(f"Probe {probe.probe_id} has duplicate task conditions in this comparison.")
        task_fingerprints.add(task_fingerprint)
        for expectation in probe.case.expectations:
            for citation in expectation.citations:
                document = documents.get(citation.source_uri)
                if document is None or (
                    str(document.get("media_type", "")).split(";", 1)[0].strip().lower() == "text/plain"
                    and citation.quote not in str(document.get("content", ""))
                ):
                    raise ValueError(f"Probe {probe.probe_id} has an unmatched citation in the replay corpus.")


def discover_development_counterexamples(
    package: ProjectPackage, baseline_suite: DevelopmentSuite, probes: DevelopmentProbeSet, corpus: Path | bytes,
    *, output: Path, backend: ReasoningBackend,
) -> dict[str, Any]:
    """Run up to three combined cases and freeze adjudicated failures in a new local suite."""
    if len(baseline_suite.cases) + len(probes.probes) > 3:
        raise ValueError("Development probe discovery would exceed the three-case suite capacity.")
    baseline_fingerprint = _digest(baseline_suite.model_dump_json().encode())
    if probes.baseline_suite_sha256 is not None and probes.baseline_suite_sha256 != baseline_fingerprint:
        raise ValueError("The baseline fingerprint does not match the probe manifest.")

    if isinstance(corpus, Path):
        with corpus.open("rb") as stream:
            source = stream.read(MAX_DESIGN_REPLAY_BYTES + 1)
    else:
        source = corpus
    validate_replay(source, strict_shape=True)
    replay_bytes = source.removeprefix(b"\xef\xbb\xbf")
    replay_fingerprint = _digest(replay_bytes)
    if probes.corpus_sha256 is not None and probes.corpus_sha256 != replay_fingerprint:
        raise ValueError("The corpus fingerprint does not match the probe manifest.")
    replay = json.loads(replay_bytes)
    _validate_probes(baseline_suite, probes, replay)

    combined = DevelopmentSuite(partition="development", cases=(
        *baseline_suite.cases, *(probe.case for probe in probes.probes),
    ))
    parse_development_suite(combined.model_dump_json(indent=2).encode())
    output.mkdir(parents=True, exist_ok=False)
    frozen_corpus = snapshot_replay(replay_bytes, output)
    scored = evaluate_development_suite(package, combined, frozen_corpus, output=output / "replay", backend=backend)
    baseline_end = len(baseline_suite.cases)
    baseline_scores = scored["cases"][:baseline_end]
    baseline_passed = sum(case["passed"] for case in baseline_scores)
    admitted_cases: list[DevelopmentCase] = []
    admitted_probes: list[str] = []
    decisions = []
    for probe, score in zip(probes.probes, scored["cases"][baseline_end:], strict=True):
        codes = {failure["code"] for failure in score["failures"]}
        if score["passed"]:
            decision = "passed"
        elif codes & OBSERVED_FAILURES and not codes & UNVERIFIABLE_FAILURES:
            decision = "admitted"
            admitted_probes.append(probe.probe_id)
            admitted_cases.append(probe.case)
        else:
            decision = "inconclusive"
        labels = probe.case.model_dump(mode="json", exclude={"task"})
        labels["expected_stop_reason"] = probe.case.task.expected_stop_reason
        decisions.append({
            "probe_id": probe.probe_id,
            "adjudication_id": probe.adjudication_id,
            "task_sha256": _task_fingerprint(probe.case),
            "labels_sha256": _digest(json.dumps(labels, sort_keys=True, separators=(",", ":")).encode()),
            "decision": decision,
            "failures": score["failures"],
        })

    expanded = DevelopmentSuite(partition="development", cases=(*baseline_suite.cases, *admitted_cases))
    expanded_bytes = expanded.model_dump_json(indent=2).encode()
    (output / "expanded-development-suite.json").write_bytes(expanded_bytes)
    report = {
        "report_version": 1,
        "partition": "development",
        "candidate_sha256": package_digest(package),
        "baseline_suite_sha256": baseline_fingerprint,
        "probe_manifest_sha256": _digest(probes.model_dump_json().encode()),
        "source_corpus_sha256": _digest(source),
        "corpus_sha256": replay_fingerprint,
        "expanded_suite_sha256": _digest(expanded.model_dump_json().encode()),
        "baseline_evaluation": {"cases": baseline_scores, "passed_cases": baseline_passed,
                                "supports_clearance": baseline_passed == baseline_end},
        "decisions": decisions,
        "admitted_probes": admitted_probes,
    }
    report_path = output / "probe-discovery.json"
    pending = report_path.with_suffix(".tmp")
    pending.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    pending.replace(report_path)
    return report

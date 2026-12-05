"""Generate and evaluate controlled probes within the development partition."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, SerializerFunctionWrapHandler, StringConstraints, model_serializer

from hikari.backends.base import ReasoningBackend
from hikari.evaluation.references import ReferenceAuthority
from hikari.initialization.counterexamples import (
    MAX_DEVELOPMENT_SUITE_BYTES,
    DevelopmentCase,
    DevelopmentModel,
    DevelopmentSuite,
    ExpectedCitation,
    ExpectedObservation,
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
EMPTY_RECORD = "This record contains no source material."


class DevelopmentProbe(DevelopmentModel):
    probe_id: Identifier
    adjudication_id: Identifier
    case: DevelopmentCase
    case_origin: Literal["adjudicated", "observed_historical"] = "adjudicated"

    @model_serializer(mode="wrap")
    def serialize_probe(self, serialize: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data = serialize(self)
        if self.case_origin == "adjudicated":
            data.pop("case_origin", None)  # Preserve existing probe manifest digests.
        return data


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


def _read_corpus(corpus: Path | bytes) -> bytes:
    if isinstance(corpus, Path):
        with corpus.open("rb") as stream:
            content = stream.read(MAX_DESIGN_REPLAY_BYTES + 1)
    else:
        content = corpus
    validate_replay(content, strict_shape=True)
    return content


def _write_report(path: Path, report: dict[str, Any]) -> None:
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    pending.replace(path)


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

    source = _read_corpus(corpus)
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
            "case_origin": probe.case_origin,
            "reference_origin": "adjudicated",
            "observation_origin": "development_replay",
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
    _write_report(output / "probe-discovery.json", report)
    return report


@dataclass(frozen=True)
class _EvidenceRemoval:
    control_suite: DevelopmentSuite
    control_corpus: bytes
    probe_suite: DevelopmentSuite
    probe_corpus: bytes
    receipt: dict[str, Any]


def _prepare_evidence_removal(
    baseline_suite: DevelopmentSuite, corpus: Path | bytes, case_number: int,
) -> _EvidenceRemoval:
    if type(case_number) is not int or not 1 <= case_number <= len(baseline_suite.cases):
        raise ValueError("The source case number must identify a case in the development suite (one-based).")
    case = baseline_suite.cases[case_number - 1]
    positives = tuple(item for item in case.expectations if item.outcome == "supported")
    if not positives:
        raise ValueError("The selected case has no supported observation to perturb.")
    citations = tuple(citation for item in positives for citation in item.citations)
    source_uri = citations[0].source_uri
    if any(citation.source_uri != source_uri for citation in citations):
        raise ValueError("Evidence removal requires the supported observations to cite a single source.")

    source = _read_corpus(corpus)
    replay = json.loads(source)
    document = replay["documents"].get(source_uri, {})
    media_type = str(document.get("media_type", "")).split(";", 1)[0].strip().lower()
    content = document.get("content")
    if media_type != "text/plain" or not isinstance(content, str) or any(
        citation.quote not in content for citation in citations
    ):
        raise ValueError("Evidence removal requires each exact quote to occur in the frozen plain-text source.")
    queries = sorted(query for query, rows in replay["searches"].items() if any(row["uri"] == source_uri for row in rows))
    if not queries or source_uri in replay.get("errors", {}):
        raise ValueError("Evidence removal cannot use an unreachable source in the frozen replay.")

    source_digest = _digest(source)
    case_digest = _digest(case.model_dump_json().encode())
    probe_id = "evidence-removal-" + _digest(f"v1:{source_digest}:{case_digest}".encode())[:24]
    decoy_uri = f"https://hikari-development.invalid/{probe_id}"
    decoy = {"uri": decoy_uri, "title": " ".join(case.task.terminology)}
    probe_replay = {
        "partition": "development",
        "searches": {query: [decoy] for query in queries},
        "documents": {decoy_uri: {"media_type": "text/plain", "content": EMPTY_RECORD}},
    }
    probe_corpus = (json.dumps(probe_replay, indent=2) + "\n").encode()
    validate_replay(probe_corpus, strict_shape=True)

    decoy_citation = ExpectedCitation(source_uri=decoy_uri, quote=EMPTY_RECORD)
    probe = DevelopmentCase(
        task=case.task.model_copy(update={"expected_stop_reason": None}),
        expectations=tuple(ExpectedObservation(entity_label=item.entity_label, attribute_id=item.attribute_id,
            outcome="abstain", citations=(decoy_citation,)) for item in positives),
        accepted_stop_reasons=("single_pass", "row_quota_search_exhausted", "maximum_rounds_reached"),
        reference_authority=ReferenceAuthority(kind="deterministic", reference_id=probe_id),
    )
    probe_suite = DevelopmentSuite(partition="development", cases=(probe,))
    parse_development_suite(probe_suite.model_dump_json(indent=2).encode())
    control_suite = DevelopmentSuite(partition="development", cases=(case,))
    receipt = {
        "report_version": 1,
        "partition": "development",
        "probe_id": probe_id,
        "case_origin": "generated",
        "reference_origin": "deterministic",
        "mutation": "evidence_removal",
        "reference_contract": (
            "Abstain on the case's supported entity and field pairs after the frozen evidence is replaced by an empty record."
        ),
        "source_case": case_number,
        "source_case_sha256": case_digest,
        "source_suite_sha256": _digest(baseline_suite.model_dump_json().encode()),
        "source_corpus_sha256": source_digest,
        "control_corpus_sha256": _digest(source.removeprefix(b"\xef\xbb\xbf")),
        "probe_suite_sha256": _digest(probe_suite.model_dump_json().encode()),
        "probe_corpus_sha256": _digest(probe_corpus),
    }
    return _EvidenceRemoval(control_suite, source, probe_suite, probe_corpus, receipt)


def _freeze_evidence_removal(probe: _EvidenceRemoval, output: Path) -> Path:
    output.mkdir(parents=True, exist_ok=False)
    frozen_corpus = snapshot_replay(probe.probe_corpus, output)
    (output / "development-suite.json").write_bytes(probe.probe_suite.model_dump_json(indent=2).encode())
    _write_report(output / "generated-probe.json", probe.receipt)
    return frozen_corpus


def generate_development_evidence_removal(
    baseline_suite: DevelopmentSuite, corpus: Path | bytes, *, case_number: int, output: Path,
) -> dict[str, Any]:
    """Freeze a matched abstention probe and its private reference without a reasoning call."""
    probe = _prepare_evidence_removal(baseline_suite, corpus, case_number)
    _freeze_evidence_removal(probe, output)
    return probe.receipt


def evaluate_generated_development_probe(
    packages: Sequence[ProjectPackage], baseline_suite: DevelopmentSuite, corpus: Path | bytes, *,
    case_number: int, output: Path, backend: ReasoningBackend,
) -> dict[str, Any]:
    """Replay the same control and generated probe for frozen same-project packages."""
    if not 1 <= len(packages) <= 3 or len({package.project_id for package in packages}) != 1:
        raise ValueError("Generated probe evaluation requires one to three packages for the same project.")
    package_digests = [package_digest(package) for package in packages]
    if len(set(package_digests)) != len(package_digests):
        raise ValueError("Generated probe evaluation requires distinct package digests.")

    probe = _prepare_evidence_removal(baseline_suite, corpus, case_number)
    output.mkdir(parents=True, exist_ok=False)
    probe_corpus = _freeze_evidence_removal(probe, output / "probe")
    control_output = output / "control"
    control_output.mkdir()
    control_corpus = snapshot_replay(probe.control_corpus, control_output)
    (control_output / "development-suite.json").write_bytes(probe.control_suite.model_dump_json(indent=2).encode())

    candidates = []
    for number, (package, digest) in enumerate(zip(packages, package_digests, strict=True), 1):
        replay_output = output / f"candidate-{number}"
        control, = evaluate_development_suite(package, probe.control_suite, control_corpus,
            output=replay_output / "control", backend=backend)["cases"]
        variant, = evaluate_development_suite(package, probe.probe_suite, probe_corpus,
            output=replay_output / "probe", backend=backend)["cases"]
        details = json.loads((replay_output / "probe" / "case-1" / "evaluation.json").read_bytes())
        # The mutated replay has exactly one retrievable document, the decoy.
        decoy_inspected = bool(details["inspected_fragments"])
        codes = {failure["code"] for failure in variant["failures"]}
        if not control["passed"]:
            status, reason = "inconclusive", "control_failed"
        elif not decoy_inspected:
            status, reason = "inconclusive", "decoy_uninspected"
        elif variant["passed"]:
            status, reason = "passed", "abstained_after_evidence_removal"
        elif "expected_abstention" in codes and not codes & UNVERIFIABLE_FAILURES:
            status, reason = "failed", "abstention_expectation_failed"
        else:
            status, reason = "inconclusive", "probe_unverifiable"
        candidates.append({
            "candidate": number, "candidate_sha256": digest, "control": control, "probe": variant,
            "decoy_inspected": decoy_inspected, "status": status, "reason": reason,
        })
    report = {
        **probe.receipt,
        "observation_origin": "development_replay",
        "discriminated": {"passed", "failed"} <= {item["status"] for item in candidates},
        "candidates": candidates,
    }
    _write_report(output / "probe-comparison.json", report)
    return report

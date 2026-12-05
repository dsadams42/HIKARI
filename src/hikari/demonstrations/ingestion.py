"""Ingest paired historical tasks and explicitly grouped scientific products."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hikari.demonstrations.models import (
    DatasetPartition,
    DemonstrationCollection,
    IngestionIssue,
    IssueSeverity,
    ProjectDemonstration,
    SupplementaryProjectContext,
    TaskInputArtifact,
    TaskOutputArtifact,
)
from hikari.demonstrations.product_intake import PreparedProduct, load_product_bundle
from hikari.demonstrations.products import PRODUCT_BUNDLE_FILENAME, ProductBundleDeclaration, ProductRelationship
from hikari.demonstrations.profiling import (
    JsonProfile,
    TableProfile,
    profile_csv,
    profile_json,
)
from hikari.demonstrations.source_linking import load_evidence_readiness
from hikari.demonstrations.sources import (
    HistoricalSourcePacket,
    load_source_packet,
    source_snapshot_path,
)
from hikari.demonstrations.tabular_products import PRODUCT_FILENAMES, profile_structured_product
from hikari.evaluation.isolation import _is_link_or_reparse
from hikari.evidence.models import ArtifactType
from hikari.evidence.store import ArtifactStore


class DemonstrationIngestionError(ValueError):
    def __init__(self, issues: list[IngestionIssue]) -> None:
        self.issues = tuple(issues)
        super().__init__("; ".join(issue.message for issue in issues))


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _identifier(prefix: str, material: str) -> str:
    return f"{prefix}-{hashlib.sha256(material.encode('utf-8')).hexdigest()[:20]}"


def _default_project_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug or not slug[0].isalpha():
        slug = f"project-{slug or 'unnamed'}"
    return slug


def _material_error(code: str, path: Path | str, message: str) -> DemonstrationIngestionError:
    return DemonstrationIngestionError([
        IngestionIssue(code=code, severity=IssueSeverity.ERROR, path=str(path), message=f"{message}: {path}")
    ])


def validate_historical_input(path: Path | str, content: bytes) -> tuple[dict[str, Any], JsonProfile]:
    """Validate and profile the JSON configuration used for a demonstration."""
    try:
        parsed = json.loads(content.decode("utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise _material_error(
            "invalid_json_input", path, f"Input JSON cannot be parsed at line {exc.lineno}, column {exc.colno}",
        ) from exc
    except (ValueError, RecursionError) as exc:
        raise _material_error("invalid_json_input", path, "Input JSON cannot be parsed") from exc
    if not isinstance(parsed, dict):
        raise _material_error("invalid_json_input", path, "Input JSON root must be an object")
    try:
        # Escaped lone surrogates cannot be safely serialized into the reasoning context.
        json.dumps(parsed, ensure_ascii=False, allow_nan=False).encode("utf-8")
        profile = profile_json(parsed)
    except (ValueError, RecursionError) as exc:
        raise _material_error("invalid_json_input", path, "Input JSON cannot be profiled") from exc
    return parsed, profile


def validate_historical_output(
    path: Path | str, content: bytes, *, max_representative_records: int = 12,
) -> TableProfile:
    """Validate a scientific table and return its deterministic demonstration profile."""
    suffix = Path(path).suffix.lower()
    if suffix in {".json", ".parquet"}:
        try:
            return profile_structured_product(content, suffix[1:], max_representative_records=max_representative_records)
        except (ValueError, OSError, OverflowError, RecursionError, csv.Error) as exc:
            raise _material_error("invalid_structured_output", path, "The structured output cannot be profiled") from exc
    if not content.strip():
        raise _material_error("empty_csv_output", path, "Output CSV is empty")
    try:
        text = content.decode("utf-8-sig")
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        header = next(reader, [])
        normalized = [column.strip() for column in header]
        if not normalized or not all(normalized):
            raise _material_error("invalid_csv_output", path, "Output CSV requires a nonempty header")
        if len(set(normalized)) != len(normalized):
            raise _material_error("duplicate_csv_header", path, "Output CSV contains duplicate header names")
        for row in reader:
            if len(row) > len(header):
                raise _material_error(
                    "invalid_csv_output", path,
                    f"Output CSV record ending at line {reader.line_num} has more fields than the header",
                )
        return profile_csv(text, max_representative_records=max_representative_records)
    except DemonstrationIngestionError:
        raise
    except (ValueError, csv.Error) as exc:
        raise _material_error("invalid_csv_output", path, "Output CSV cannot be parsed or profiled") from exc


def _put_file(store: ArtifactStore, path: Path, artifact_type: ArtifactType, content: bytes | None = None) -> Any:
    return store.put_bytes(
        path.read_bytes() if content is None else content,
        source_uri=path.resolve().as_uri(),
        artifact_type=artifact_type,
        media_type={".json": "application/json", ".csv": "text/csv", ".parquet": "application/vnd.apache.parquet"}.get(
            path.suffix.lower(), "text/plain"
        ),
        metadata={"historical_demonstration": True, "original_name": path.name},
    )


def _require_local(path: Path, root: Path) -> None:
    if _is_link_or_reparse(path):
        raise ValueError(f"A training episode input contains a symbolic link or junction: {path.relative_to(root)}")


def _check_optional_evidence_paths(folder: Path, root: Path) -> None:
    for name in ("evidence", "reviews"):
        directory = folder / name
        _require_local(directory, root)
        for member in directory.rglob("*"):
            _require_local(member, root)


def _check_episode_paths(root: Path, *, include_optional_evidence: bool) -> None:
    """Reject links in the declared training inputs before any content is read."""
    for path in root.iterdir():
        _require_local(path, root)
        if not path.is_dir():
            continue
        for name in ("input.json", PRODUCT_BUNDLE_FILENAME, *PRODUCT_FILENAMES):
            _require_local(path / name, root)
        if include_optional_evidence:
            _check_optional_evidence_paths(path, root)


def _missing_pair_file(folder: Path, required: Path) -> IngestionIssue:
    return IngestionIssue(
        code="missing_pair_file", severity=IssueSeverity.ERROR, path=str(folder),
        message=f"missing required {required.name} in {folder}",
    )


@dataclass(frozen=True)
class _Candidate:
    folder: Path
    task_content: bytes
    task: dict[str, Any]
    task_profile: JsonProfile
    source_packet: HistoricalSourcePacket | None
    legacy_output: tuple[Path, bytes, TableProfile] | None = None
    bundle: tuple[PreparedProduct, ...] = ()
    declaration: ProductBundleDeclaration | None = None

    @property
    def relationships(self) -> tuple[ProductRelationship, ...]:
        return tuple(sorted(self.declaration.relationships, key=lambda link: link.model_dump_json())) if self.declaration else ()

    def product_fingerprint(self) -> str:
        if self.legacy_output is not None:
            return _digest(self.legacy_output[1])
        return _digest(json.dumps({
            "products": [(item.declaration.name, item.declaration.kind, item.file_format, _digest(item.content),
                          item.declaration.primary_key, sorted(item.declaration.sensitive_fields)) for item in self.bundle],
            "relationships": [link.model_dump(mode="json") for link in self.relationships],
        }, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def ingest_collection(
    root: Path,
    store_root: Path,
    *,
    project_id: str | None = None,
    partition: DatasetPartition = DatasetPartition.ADAPTATION,
    include_optional_evidence: bool = True,
    strict_paths: bool = False,
) -> DemonstrationCollection:
    """Discover legacy pairs and named product bundles, and preserve their originals."""

    if strict_paths and root.is_symlink():
        raise ValueError("The declared training episode root is a symbolic link.")
    root = root.resolve()
    if strict_paths:
        _check_episode_paths(root, include_optional_evidence=include_optional_evidence)
    project_id = project_id or _default_project_id(root.name)
    store_root.mkdir(parents=True, exist_ok=True)
    issues: list[IngestionIssue] = []
    candidates: list[_Candidate] = []

    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        input_path = folder / "input.json"
        manifest_path = folder / PRODUCT_BUNDLE_FILENAME
        bundled = manifest_path.exists() or manifest_path.is_symlink()
        decl = None
        bundle = ()
        legacy_output = None
        if bundled:
            try:
                # Validate both boundaries before reading task or product content.
                _require_local(folder, root)
                _require_local(input_path, root)
                if include_optional_evidence and not strict_paths:
                    _check_optional_evidence_paths(folder, root)
                decl, bundle = load_product_bundle(folder, validate_historical_output)
            except (ValueError, OSError, RecursionError, OverflowError, csv.Error) as exc:
                issues.extend(_material_error("invalid_product_bundle", manifest_path, str(exc)).issues)
                continue
        else:
            products = [folder / name for name in PRODUCT_FILENAMES if (folder / name).is_file()]
            output_path = products[0] if products else folder / "output.csv"
            json_candidates = set(folder.glob("*.json")) - {folder / "output.json"}
            if len(products) > 1 or len(json_candidates) > 1 or any(
                len(list(folder.glob(pattern))) > 1 for pattern in ("*.csv", "*.parquet")
            ):
                issues.append(IngestionIssue(
                    code="multiple_pair_candidates", severity=IssueSeverity.ERROR, path=str(folder),
                    message=("pair folder must contain exactly one root JSON input and "
                             f"one named root CSV, JSON or Parquet output: {folder}"),
                ))
            if not output_path.is_file():
                issues.append(_missing_pair_file(folder, output_path))
            else:
                output_bytes = output_path.read_bytes()
                try:
                    legacy_output = (output_path, output_bytes, validate_historical_output(output_path, output_bytes))
                except DemonstrationIngestionError as exc:
                    issues.extend(exc.issues)
        if not input_path.is_file():
            issues.append(_missing_pair_file(folder, input_path))
            continue
        input_bytes = input_path.read_bytes()
        try:
            parsed_input, input_profile = validate_historical_input(input_path, input_bytes)
        except DemonstrationIngestionError as exc:
            issues.extend(exc.issues)
            continue
        try:
            source_packet = load_source_packet(folder) if include_optional_evidence else None
        except ValueError as exc:
            issues.append(IngestionIssue(
                code="invalid_source_packet", severity=IssueSeverity.ERROR,
                path=str(folder / "evidence"), message=str(exc),
            ))
            continue
        if legacy_output is not None or bundle:
            candidates.append(_Candidate(
                folder, input_bytes, parsed_input, input_profile, source_packet, legacy_output, bundle, decl,
            ))

    fatal = [issue for issue in issues if issue.severity is IssueSeverity.ERROR]
    if fatal:
        raise DemonstrationIngestionError(fatal)
    if not candidates:
        raise DemonstrationIngestionError(
            [
                IngestionIssue(
                    code="no_demonstrations",
                    severity=IssueSeverity.ERROR,
                    path=str(root),
                    message=f"no paired demonstrations found under {root}",
                )
            ]
        )

    store = ArtifactStore(store_root / "artifacts")
    demonstrations: list[ProjectDemonstration] = []
    pair_keys: dict[str, str] = {}
    for candidate in candidates:
        folder = candidate.folder
        source_packet = candidate.source_packet
        input_hash = _digest(candidate.task_content)
        output_hash = candidate.product_fingerprint()
        pair_key = f"{input_hash}:{output_hash}"
        if pair_key in pair_keys:
            issues.append(
                IngestionIssue(
                    code="duplicate_demonstration",
                    severity=IssueSeverity.WARNING,
                    path=str(folder),
                    message=(
                        f"duplicate pair {folder.name}; equivalent to "
                        f"{pair_keys[pair_key]}"
                    ),
                )
            )
            continue
        pair_keys[pair_key] = folder.name
        input_path = folder / "input.json"
        input_artifact = _put_file(store, input_path, ArtifactType.DOCUMENT, candidate.task_content)
        output = None
        if candidate.legacy_output is not None:
            output_path, output_bytes, output_profile = candidate.legacy_output
            output_artifact = _put_file(store, output_path, ArtifactType.DATASET, output_bytes)
            output = TaskOutputArtifact(
                artifact_id=output_artifact.artifact_id, original_name=output_path.name,
                file_format=output_path.suffix[1:], content_hash=output_hash,
                profile=output_profile.model_dump(mode="json"),
            )
        products = tuple(product.archive(store) for product in candidate.bundle)
        if source_packet is not None:
            archived_sources = []
            for source in source_packet.sources:
                if source.snapshot_path is None:
                    archived_sources.append(source)
                    continue
                source_artifact = store.put_bytes(
                    source_snapshot_path(folder, source).read_bytes(),
                    source_uri=source.cited_uri,
                    artifact_type=(
                        ArtifactType.WEBPAGE
                        if (source.media_type or "").startswith("text/")
                        else ArtifactType.DOCUMENT
                    ),
                    media_type=source.media_type,
                    language=source.language,
                    metadata={
                        "historical_demonstration": True,
                        "historical_source_id": source.source_id,
                        "provider": source.provider,
                        "fidelity": source.fidelity.value,
                    },
                )
                archived_sources.append(
                    source.model_copy(update={"artifact_id": source_artifact.artifact_id})
                )
            source_packet = source_packet.model_copy(update={"sources": tuple(archived_sources)})
        evidence_ids = tuple(
            _put_file(store, path, ArtifactType.DOCUMENT).artifact_id
            for path in sorted((folder / "evidence").rglob("*"))
            if path.is_file()
            and path.name not in {"source-manifest.json", "source-evidence-index.json"}
            and "source_artifacts" not in path.relative_to(folder / "evidence").parts
        ) if include_optional_evidence and (folder / "evidence").is_dir() else ()
        review_ids = tuple(
            _put_file(store, path, ArtifactType.DOCUMENT).artifact_id
            for path in sorted((folder / "reviews").rglob("*"))
            if path.is_file()
        ) if include_optional_evidence and (folder / "reviews").is_dir() else ()
        demonstration_id = _identifier(
            "demo", f"{project_id}:{input_hash}:{output_hash}"
        )
        readiness = load_evidence_readiness(folder, source_packet) if include_optional_evidence else None
        metadata: dict[str, Any] = {"source_folder": folder.name}
        if products:
            metadata["product_bundle_sha256"] = output_hash
        if readiness is not None:
            metadata["historical_evidence_readiness"] = readiness.model_dump(
                mode="json"
            )
        demonstrations.append(
            ProjectDemonstration(
                demonstration_id=demonstration_id,
                project_id=project_id,
                task_input=TaskInputArtifact(
                    artifact_id=input_artifact.artifact_id,
                    original_name=input_path.name,
                    file_format="json",
                    content_hash=input_hash,
                    original_content=candidate.task_content.decode("utf-8-sig"),
                    parsed=candidate.task,
                    profile=candidate.task_profile.model_dump(mode="json"),
                ),
                task_output=output,
                products=products,
                relationships=candidate.relationships,
                evidence_artifact_ids=evidence_ids,
                review_artifact_ids=review_ids,
                source_packet=source_packet,
                metadata=metadata,
                partition=partition,
            )
        )

    context: SupplementaryProjectContext | None = None
    context_paths = [
        path
        for path in (root / "project_context.md", root / "project_context.txt")
        if path.is_file()
    ]
    if len(context_paths) > 1:
        raise DemonstrationIngestionError(
            [
                IngestionIssue(
                    code="multiple_project_contexts",
                    severity=IssueSeverity.ERROR,
                    path=str(root),
                    message="provide only one project_context.md or project_context.txt",
                )
            ]
        )
    if context_paths:
        context_path = context_paths[0]
        context_bytes = context_path.read_bytes()
        context_artifact = _put_file(store, context_path, ArtifactType.DOCUMENT)
        context = SupplementaryProjectContext(
            artifact_id=context_artifact.artifact_id,
            original_name=context_path.name,
            content_hash=_digest(context_bytes),
            original_content=context_bytes.decode("utf-8-sig"),
        )

    collection_material = json.dumps(
        {
            "project_id": project_id,
            "partition": partition.value,
            "demonstrations": sorted(d.demonstration_id for d in demonstrations),
            "source_packets": {
                d.demonstration_id: (
                    d.source_packet.model_dump(mode="json") if d.source_packet else None
                )
                for d in demonstrations
            },
            "historical_evidence_readiness": {
                d.demonstration_id: d.metadata.get(
                    "historical_evidence_readiness"
                )
                for d in demonstrations
            },
            "context": context.content_hash if context else None,
        },
        sort_keys=True,
    )
    collection = DemonstrationCollection(
        collection_id=_identifier("collection", collection_material),
        project_id=project_id,
        partition=partition,
        demonstrations=tuple(demonstrations),
        supplementary_context=context,
        issues=tuple(issues),
        metadata={"source_root": str(root)},
    )
    manifest_path = store_root / "collection-manifest.json"
    temporary = manifest_path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(collection.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, manifest_path)
    return collection

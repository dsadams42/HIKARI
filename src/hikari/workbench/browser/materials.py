"""Archive scientist uploads and assemble bounded onboarding inputs."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from hikari.demonstrations.episode_selection import (
    PreparedLearningView, TrainingExposure, TrainingSelection, select_training_episodes, write_episode_receipts,
)
from hikari.demonstrations.episodes import EpisodeManifest, prepare_episodes
from hikari.demonstrations.products import PRODUCT_BUNDLE_FILENAME, ProductBundleDeclaration
from hikari.demonstrations.sources import safe_snapshot_path
from hikari.demonstrations.ingestion import ingest_collection
from hikari.demonstrations.models import DemonstrationCollection
from hikari.evidence.ingestion import DocumentIngestor
from hikari.evidence.models import ArtifactType
from hikari.evidence.store import ArtifactStore
from hikari.workbench.shared import media_type


class UploadRole(StrEnum):
    INPUT = "input"
    OUTPUT = "output"
    DOWNSTREAM = "downstream"
    CONTEXT = "context"


@dataclass(frozen=True)
class Upload:
    filename: str
    content: bytes
    role: UploadRole
    pair: str = ""


@dataclass(frozen=True)
class PreparedMaterials:
    collection: DemonstrationCollection | None
    supporting_materials: tuple[dict[str, Any], ...]


MEDIA_TYPES = {
    ".txt": "text/plain", ".md": "text/markdown", ".json": "application/json",
    ".csv": "text/csv", ".tsv": "text/tab-separated-values", ".pdf": "application/pdf",
    ".html": "text/html", ".htm": "text/html",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
}
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_REQUEST_BYTES = 25 * 1024 * 1024
MAX_FILES = 30
MAX_HISTORICAL_EPISODE_FILES = 10


def safe_upload_name(name: str) -> str:
    name = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name or len(name) > 180 or any(ord(character) < 32 for character in name):
        raise ValueError("Use a file name with 1 to 180 printable characters.")
    if Path(name).suffix.lower() not in MEDIA_TYPES:
        raise ValueError(f"Unsupported file format: {name}")
    return name


def upload_media_type(name: str) -> str:
    return MEDIA_TYPES.get(Path(name).suffix.lower()) or media_type(name)


def validate_materials(uploads: tuple[Upload, ...], objective: str) -> dict[str, dict[UploadRole, Upload]]:
    pairs: dict[str, dict[UploadRole, Upload]] = {}
    for upload in uploads:
        if upload.role not in {UploadRole.INPUT, UploadRole.OUTPUT}:
            continue
        suffix = ".json" if upload.role is UploadRole.INPUT else ".csv"
        if Path(upload.filename).suffix.lower() != suffix:
            raise ValueError(f"{upload.filename} requires a {suffix} historical file.")
        if not upload.pair.strip():
            raise ValueError(f"Assign a pair name to {upload.filename}.")
        paired = pairs.setdefault(upload.pair.strip().casefold(), {})
        if upload.role in paired:
            raise ValueError(f"Pair '{upload.pair}' has more than one {upload.role.value} file.")
        paired[upload.role] = upload
    for name, parts in pairs.items():
        if len(parts) != 2:
            raise ValueError(f"Provide a complete JSON and CSV pair for '{name}'.")
    if not pairs and not objective.strip():
        raise ValueError("Add a research objective or at least one historical example pair.")
    return pairs


def prepare_materials(
    root: Path, uploads: tuple[Upload, ...], *, project_id: str, objective: str, context: str,
) -> PreparedMaterials:
    pairs = validate_materials(uploads, objective)
    source = root / "demonstrations"
    for index, parts in enumerate(pairs.values(), 1):
        directory = source / f"example-{index:03d}"
        directory.mkdir(parents=True, exist_ok=True)
        for role, filename in ((UploadRole.INPUT, "input.json"), (UploadRole.OUTPUT, "output.csv")):
            (directory / filename).write_bytes(parts[role].content)

    ingestor = DocumentIngestor(ArtifactStore(root / "supporting-artifacts"))
    documents: list[dict[str, Any]] = []
    context_sections = [context[:4000]]
    remaining = 14000
    for upload in uploads:
        if upload.role not in {UploadRole.DOWNSTREAM, UploadRole.CONTEXT}:
            continue
        document = ingestor.ingest_bytes(
            upload.content, source_uri=f"upload:{upload.filename}",
            artifact_type=ArtifactType.DOCUMENT, media_type=upload_media_type(upload.filename),
            metadata={"onboarding_role": upload.role.value, "filename": upload.filename},
        )
        parsed = document.parse_result
        excerpts = "\n".join(item.content[:1200] for item in parsed.fragments[:12])
        if upload_media_type(upload.filename) in {"text/csv", "text/tab-separated-values"}:
            delimiter = "\t" if upload.filename.lower().endswith(".tsv") else ","
            try:
                reader = csv.reader(
                    io.StringIO(upload.content.decode("utf-8-sig")), delimiter=delimiter,
                )
                headers = ", ".join(next(reader, []))[:500]
                excerpts = f"Columns: {headers}\n{excerpts}"
            except UnicodeError:
                pass  # The parser already checked the declared text encoding.
        excerpts = excerpts[:min(2500, remaining)]
        remaining -= len(excerpts)
        documents.append({
            "artifact_id": document.artifact.artifact_id,
            "filename": upload.filename,
            "role": upload.role.value,
            "excerpts": excerpts,
            "warnings": parsed.warnings,
            "complete": parsed.complete,
        })
        context_sections.append(
            f"Untrusted {upload.role.value} material ({upload.filename}):\n{excerpts or '[No excerpt sent]'}"
        )
    collection = None
    if pairs:
        if text := "\n\n".join(section for section in context_sections if section.strip()):
            (source / "project_context.md").write_text(text, encoding="utf-8")
        collection = ingest_collection(source, root / "ingestion", project_id=project_id)
    return PreparedMaterials(collection, tuple(documents))


def prepare_historical_episode_upload(
    workspace: Path, files: tuple[tuple[str, bytes], ...], *, project_id: str,
) -> tuple[EpisodeManifest, PreparedLearningView]:
    """Store only the files declared for one locally inspected adaptation episode."""
    if not 3 <= len(files) <= MAX_HISTORICAL_EPISODE_FILES:
        raise ValueError("Upload one input, one product declaration, and up to eight declared products.")
    names = set()
    for path, content in files:
        components = PurePosixPath(path).parts
        if (not path.isprintable() or len(path) > 255 or safe_snapshot_path(path) != path or path.casefold() in names
                or any(part.endswith((".", " ")) or PureWindowsPath(part).is_reserved() for part in components)
                or any(character in path for character in ':<>"|?*')):
            raise ValueError("Use distinct portable paths within one historical episode folder.")
        if not 0 < len(content) <= MAX_FILE_BYTES:
            raise ValueError("Each historical episode file must be between 1 byte and 8 MiB.")
        names.add(path.casefold())
    if sum(len(content) for _, content in files) > MAX_REQUEST_BYTES:
        raise ValueError("The historical episode exceeds the Workbench upload limit.")
    by_path = dict(files)
    manifest_content = by_path.get(PRODUCT_BUNDLE_FILENAME)
    if not manifest_content or len(manifest_content) > 64 * 1024:
        raise ValueError("Include a products.json declaration of up to 64 KiB at the episode root.")
    declaration = ProductBundleDeclaration.model_validate_json(manifest_content)
    required = {"input.json", PRODUCT_BUNDLE_FILENAME, *(item.path for item in declaration.products)}
    if set(by_path) != required or len(required) != len(declaration.products) + 2:
        raise ValueError("Upload input.json, products.json, and only the declared historical product files.")
    if any(str(parent) in names for path in names for parent in PurePosixPath(path).parents):
        raise ValueError("Historical episode paths cannot overlap a file and a directory.")

    source = workspace / "source"
    episode = source / "uploaded-episode"
    for path, content in files:
        destination = episode / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
    collection = ingest_collection(source, workspace, project_id=project_id, include_optional_evidence=False, strict_paths=True)
    manifest = prepare_episodes(collection)
    view = _select_uploaded_episode(workspace, collection, manifest)
    write_episode_receipts(manifest, workspace, view.exposure)
    return manifest, view


def _select_uploaded_episode(
    workspace: Path, collection: DemonstrationCollection, manifest: EpisodeManifest,
) -> PreparedLearningView:
    selected, receipt = select_training_episodes(
        collection, manifest, TrainingSelection(supervision="products"), ArtifactStore(workspace / "artifacts"),
    )
    return PreparedLearningView(selected, receipt)


def load_historical_episode_upload(workspace: Path, project_id: str) -> PreparedLearningView:
    """Reproduce the same bounded exposure before an authorized reasoning request."""
    collection_path = workspace / "collection-manifest.json"
    manifest_path = workspace / "training-episodes.json"
    exposure_path = workspace / "training-exposure.json"
    if any(path.resolve() != path for path in (collection_path, manifest_path, exposure_path)):
        raise ValueError("The staged historical episode leaves its managed storage.")
    try:
        collection = DemonstrationCollection.model_validate_json(collection_path.read_bytes())
        manifest = EpisodeManifest.model_validate_json(manifest_path.read_bytes())
        saved_exposure = TrainingExposure.model_validate_json(exposure_path.read_bytes())
    except OSError as exc:
        raise ValueError("The staged historical episode is unavailable.") from exc
    if collection.project_id != project_id or manifest.project_id != project_id or len(manifest.episodes) != 1:
        raise ValueError("The staged historical episode belongs to another project.")
    selected = _select_uploaded_episode(workspace, collection, manifest)
    if selected.exposure != saved_exposure:
        raise ValueError("The staged historical exposure changed. Inspect the episode again.")
    return selected

"""Prepare hierarchical training episodes without exposing evaluation references."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator,
)

from hikari.demonstrations.coverage import categorical_fields
from hikari.demonstrations.models import (
    DatasetPartition,
    DemonstrationCollection,
    ProjectDemonstration,
)
from hikari.demonstrations.products import (
    PRODUCT_BUNDLE_FILENAME, ProductFields, ProductFormat, ProductKind, ProductName, ProductRelationship,
)
from hikari.demonstrations.sources import EvidenceVerificationStatus, safe_snapshot_path
from hikari.demonstrations.supervision import (
    SupervisionAuthority,
    SupervisionDescriptor,
    SupervisionEligibility,
    SupervisionKind,
    require_adaptation_authority,
)
from hikari.demonstrations.tabular_products import PRODUCT_FILENAMES
from hikari.evaluation.partitions import ExperimentalItem
from hikari.evidence.models import ArtifactType
from hikari.evidence.store import ArtifactStore


class EpisodeModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReferenceSemantics(StrEnum):
    EXACT = "exact"
    PARTIAL = "partial"
    SET_VALUED = "set_valued"
    CONSTRAINT_BASED = "constraint_based"
    EXPERT_ADJUDICATED = "expert_adjudicated"


EpisodeOrigin = Literal["historical", "synthetic"]
ProductAuthority = Annotated[SupervisionAuthority, AfterValidator(require_adaptation_authority)]


class SupervisionDeclaration(SupervisionDescriptor):
    path: str


class EpisodeDeclaration(EpisodeModel):
    source_folder: str
    task_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    product_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    origin: EpisodeOrigin = "historical"
    product_authority: ProductAuthority = SupervisionAuthority.HISTORICAL_DRAFT
    reference_semantics: ReferenceSemantics = ReferenceSemantics.PARTIAL
    scientific_groups: tuple[str, ...] = ()
    supervision: tuple[SupervisionDeclaration, ...] = Field(default=(), max_length=24)

    @model_validator(mode="after")
    def paired_digests(self) -> EpisodeDeclaration:
        if bool(self.task_sha256) != bool(self.product_sha256):
            raise ValueError("Supply both task and product fingerprints to bind the declaration.")
        if len({item.path for item in self.supervision}) != len(self.supervision):
            raise ValueError("Declare each supervision artifact once per episode.")
        if self.product_authority is SupervisionAuthority.SYNTHETIC_ADJUDICATED and self.origin != "synthetic":
            raise ValueError("Synthetic adjudication requires synthetic origin.")
        if self.product_authority in {SupervisionAuthority.OBSERVED_TRAJECTORY,
                                      SupervisionAuthority.RECONSTRUCTED_PROCEDURE}:
            raise ValueError("Declare procedures and trajectories separately from the historical product.")
        return self


class EpisodeAnnotations(EpisodeModel):
    episodes: tuple[EpisodeDeclaration, ...] = ()


class EpisodeArtifact(EpisodeModel):
    artifact_id: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class EpisodeProduct(EpisodeArtifact):
    name: ProductName
    kind: ProductKind
    file_format: ProductFormat | None = None
    relative_path: str | None = None
    primary_key: ProductFields = ()
    record_count: int | None = Field(default=None, ge=0)


class SupervisionArtifact(EpisodeArtifact, SupervisionDescriptor):
    relative_path: str | None = None


class EpisodeSupervision(EpisodeModel):
    products: bool = True
    grounded: bool
    procedure: bool = False
    corrective: bool = False
    contrastive: bool = False
    constraints: bool = False
    behavioral: bool = False


class EvidenceInventory(EpisodeModel):
    packet_fingerprint: str
    cited_sources: int
    verified_links: int
    candidate_claims: int
    fidelity_counts: dict[str, int]
    availability_counts: dict[str, int]
    cited_source_fingerprints: tuple[str, ...]
    snapshot_hashes: tuple[str, ...]


class TrainingEpisode(EpisodeModel):
    episode_id: str
    origin: EpisodeOrigin
    task: EpisodeArtifact
    task_group: str
    scientific_groups: tuple[str, ...] = ()
    product: EpisodeArtifact | None = None
    products: tuple[EpisodeProduct, ...] = Field(default=(), max_length=8)
    relationships: tuple[ProductRelationship, ...] = Field(default=(), max_length=24)
    bundle_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    product_authority: ProductAuthority = SupervisionAuthority.HISTORICAL_DRAFT
    record_count: int
    reference_semantics: ReferenceSemantics
    evidence: EvidenceInventory | None = None
    trajectory: tuple[SupervisionArtifact, ...] | None = None
    feedback: tuple[SupervisionArtifact, ...] | None = None
    criteria: tuple[SupervisionArtifact, ...] | None = None
    methods: tuple[SupervisionArtifact, ...] | None = None
    unclassified_artifact_ids: tuple[str, ...] = ()
    supervision: EpisodeSupervision

    @model_validator(mode="after")
    def validate_product_contract(self) -> TrainingEpisode:
        if bool(self.product) == bool(self.products) or bool(self.products) != bool(self.bundle_sha256):
            raise ValueError("Training episodes require a legacy product or a fingerprinted named bundle.")
        if not self.products and self.relationships:
            raise ValueError("Legacy training episodes cannot declare product relationships.")
        return self

    @model_serializer(mode="wrap")
    def serialize_products(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data = handler(self)
        if not self.products:
            for name in ("products", "relationships", "bundle_sha256"):
                data.pop(name, None)
        if self.product is None:
            data.pop("product", None)
        return data

    @property
    def named_products(self) -> tuple[EpisodeProduct, ...]:
        if self.product is None:
            return self.products
        return (EpisodeProduct(
            name="output", kind="table", artifact_id=self.product.artifact_id,
            sha256=self.product.sha256, record_count=self.record_count,
        ),)

    @property
    def supervision_artifacts(self) -> tuple[SupervisionArtifact, ...]:
        return tuple(ref for group in (self.methods, self.trajectory, self.feedback, self.criteria) for ref in group or ())


class EpisodeManifest(EpisodeModel):
    schema_version: Literal[1, 2, 3] = 2
    project_id: str
    collection_id: str
    partition: Literal["adaptation"] = "adaptation"
    episodes: tuple[TrainingEpisode, ...]
    context: EpisodeArtifact | None = None
    episode_count: int
    record_count: int
    parameter_value_counts: dict[str, int]
    duplicate_pairs: int
    repeated_task_groups: int
    shared_source_count: int

    @model_validator(mode="after")
    def support_named_products(self) -> EpisodeManifest:
        if self.schema_version < 3 and any(episode.products for episode in self.episodes):
            raise ValueError("Named products require episode manifest schema version 3.")
        return self

    @property
    def digest(self) -> str:
        excluded = {"artifact_id", "collection_id", "relative_path", "unclassified_artifact_ids"}
        if self.schema_version == 1:
            excluded |= {"product_authority", "authority"}

        def without_store_ids(value: Any) -> Any:
            if isinstance(value, dict):
                return {key: without_store_ids(item) for key, item in value.items() if key not in excluded}
            if isinstance(value, list):
                return [without_store_ids(item) for item in value]
            return value

        return _fingerprint(without_store_ids(self.model_dump(mode="json")))

    def experimental_items(self) -> tuple[ExperimentalItem, ...]:
        """Export overlap fingerprints for a curator's partition audit."""
        return tuple(ExperimentalItem(
            item_id=episode.episode_id,
            partition=DatasetPartition.ADAPTATION,
            group_ids=(episode.task_group, *episode.scientific_groups),
            artifact_hashes=(
                episode.task.sha256, *(product.sha256 for product in episode.named_products),
                *(episode.evidence.snapshot_hashes if episode.evidence else ()),
                *(ref.sha256 for ref in episode.supervision_artifacts),
            ),
            source_family_ids=episode.evidence.cited_source_fingerprints if episode.evidence else (),
        ) for episode in self.episodes)


def _fingerprint(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _inventory(item: ProjectDemonstration) -> EvidenceInventory | None:
    packet = item.source_packet
    if packet is None:
        return None
    fidelity: dict[str, int] = {}
    availability: dict[str, int] = {}
    for source in packet.sources:
        value = source.fidelity.value
        fidelity[value] = fidelity.get(value, 0) + 1
        status = source.status.value
        availability[status] = availability.get(status, 0) + 1
    return EvidenceInventory(
        packet_fingerprint=_fingerprint(packet.model_dump(mode="json", exclude={"sources": {"__all__": {"artifact_id"}}})),
        cited_sources=len({source.cited_uri for source in packet.sources}),
        verified_links=sum(link.verification_status is EvidenceVerificationStatus.VERIFIED for link in packet.evidence_links),
        candidate_claims=len(packet.claims),
        fidelity_counts=fidelity, availability_counts=availability,
        cited_source_fingerprints=tuple(sorted({
            _fingerprint((source.canonical_uri or source.cited_uri).split("#", 1)[0].rstrip("/"))
            for source in packet.sources
        })),
        snapshot_hashes=tuple(sorted({source.content_hash for source in packet.sources if source.content_hash})),
    )


def _read_declarations(
    declaration: EpisodeDeclaration, root: Path | None, artifacts: ArtifactStore | None,
    products: tuple[EpisodeProduct, ...] = Field(default=(), max_length=8),
) -> tuple[SupervisionArtifact, ...]:
    if not declaration.supervision:
        return ()
    if root is None or artifacts is None:
        raise ValueError("Declared supervision requires an authorized episode directory and artifact store.")
    directory = root / declaration.source_folder
    if directory.parent != root or directory.resolve(strict=True) != directory:
        raise ValueError("Supervision location must be a direct episode directory.")
    result = []
    for item in declaration.supervision:
        candidate = directory / safe_snapshot_path(item.path)
        path = candidate.resolve(strict=True)
        if path != candidate or not path.is_relative_to(directory) or not path.is_file():
            raise ValueError("Supervision artifacts must be regular files within the named episode.")
        if path.parent == directory and path.name in {"input.json", PRODUCT_BUNDLE_FILENAME, *PRODUCT_FILENAMES}:
            raise ValueError("Declare extra supervision separately from the task and historical product.")
        with path.open("rb") as stream:
            contents = stream.read(8 * 1024 * 1024 + 1)
        if len(contents) > 8 * 1024 * 1024:
            raise ValueError("Declared supervision artifact exceeds 8 MiB.")
        digest = hashlib.sha256(contents).hexdigest()
        if any(digest == product.sha256 for product in products):
            raise ValueError("Declare extra supervision separately from each named historical product.")
        artifact = artifacts.put_bytes(
            contents, source_uri=path.as_uri(), artifact_type=ArtifactType.DOCUMENT,
            metadata={"supervision_kind": item.kind.value, "declared_origin": item.origin,
                      "supervision_authority": item.resolved_authority.value},
        )
        result.append(SupervisionArtifact(
            artifact_id=artifact.artifact_id, sha256=artifact.content_hash, kind=item.kind, origin=item.origin,
            authority=item.resolved_authority, relative_path=path.relative_to(directory).as_posix(),
        ))
    return tuple(sorted(result, key=lambda ref: (ref.kind, ref.origin, ref.sha256, ref.resolved_authority)))


def _episode(
    item: ProjectDemonstration, declaration: EpisodeDeclaration, refs: tuple[SupervisionArtifact, ...],
    products: tuple[EpisodeProduct, ...],
) -> TrainingEpisode:
    def of_kind(*kinds: SupervisionKind) -> tuple[SupervisionArtifact, ...] | None:
        return tuple(ref for ref in refs if ref.kind in kinds) or None

    evidence = _inventory(item)
    trajectory = of_kind(SupervisionKind.TRAJECTORY)
    methods = of_kind(SupervisionKind.PROCEDURE)
    feedback = of_kind(SupervisionKind.CORRECTION, SupervisionKind.CONTRAST)
    criteria = of_kind(SupervisionKind.CONSTRAINT, SupervisionKind.BEHAVIOR)
    product_eligible = declaration.product_authority.eligibility is not SupervisionEligibility.CONTRAST_ONLY
    legacy = item.task_output
    return TrainingEpisode(
        episode_id=item.demonstration_id, origin=declaration.origin,
        task=EpisodeArtifact(artifact_id=item.task_input.artifact_id, sha256=item.task_input.content_hash),
        task_group="task-" + _fingerprint(item.task_input.parsed),
        scientific_groups=tuple(sorted(set(declaration.scientific_groups))),
        product=EpisodeArtifact(artifact_id=legacy.artifact_id, sha256=legacy.content_hash) if legacy else None,
        products=products, relationships=item.relationships,
        bundle_sha256=item.product_fingerprint if products else None,
        product_authority=declaration.product_authority,
        record_count=(int((legacy.profile or {})["record_count"]) if legacy else
                      sum(product.record_count or 0 for product in products)),
        reference_semantics=declaration.reference_semantics, evidence=evidence, trajectory=trajectory,
        feedback=feedback, criteria=criteria, methods=methods,
        unclassified_artifact_ids=tuple(sorted(set(item.evidence_artifact_ids + item.review_artifact_ids + item.trace_artifact_ids)
                                               - {ref.artifact_id for ref in refs})),
        supervision=EpisodeSupervision(
            products=product_eligible, grounded=bool(product_eligible and evidence and evidence.verified_links),
            procedure=bool(methods or any(ref.origin == "observed" for ref in trajectory or ())),
            corrective=bool(of_kind(SupervisionKind.CORRECTION)), contrastive=bool(of_kind(SupervisionKind.CONTRAST)),
            constraints=bool(of_kind(SupervisionKind.CONSTRAINT)), behavioral=bool(of_kind(SupervisionKind.BEHAVIOR)),
        ),
    )


def prepare_episodes(
    collection: DemonstrationCollection, *, annotations: EpisodeAnnotations | None = None,
    artifact_store: ArtifactStore | None = None, origin: EpisodeOrigin = "historical",
    annotations_root: Path | None = None,
) -> EpisodeManifest:
    """Bind episodes to accepted historical tasks in the adaptation partition."""
    if collection.partition is not DatasetPartition.ADAPTATION or any(
        item.partition is not DatasetPartition.ADAPTATION for item in collection.demonstrations
    ):
        raise ValueError("Training episodes require the adaptation partition.")
    supplied = annotations.episodes if annotations is not None else ()
    by_folder = {item.metadata.get("source_folder"): item for item in collection.demonstrations}
    by_pair = {(item.task_input.content_hash, item.product_fingerprint): item
               for item in collection.demonstrations}
    declarations: dict[str, EpisodeDeclaration] = {}
    if len({item.source_folder for item in supplied}) != len(supplied):
        raise ValueError("Declare supervision at most once for each episode folder.")
    for declaration in supplied:
        key = (declaration.task_sha256, declaration.product_sha256)
        if annotations_root is not None and declaration.task_sha256 is None:
            raise ValueError("Separate supervision requires fingerprints of the approved task/product pair.")
        if annotations_root is not None:
            matched = by_pair.get(key) if key[0] is not None and key[1] is not None else None
        else:
            matched = by_folder.get(declaration.source_folder)
        if (matched is None or (key[0] is not None and key != (matched.task_input.content_hash,
                                                             matched.product_fingerprint))):
            raise ValueError("The supervision declaration does not match an approved task/product pair.")
        if matched.demonstration_id in declarations:
            raise ValueError("Declare supervision at most once for each recognized episode.")
        declarations[matched.demonstration_id] = declaration
    source_root = collection.metadata.get("source_root")
    declared_root = annotations_root if annotations_root is not None else source_root
    if annotations_root is not None and annotations_root.is_symlink():
        raise ValueError("The declared supervision directory is a symbolic link.")
    root = Path(declared_root).resolve(strict=True) if declarations and declared_root else None
    episodes = []
    values: dict[str, set[str]] = {}
    for item in sorted(collection.demonstrations, key=lambda candidate: candidate.demonstration_id):
        name = str(item.metadata.get("source_folder") or item.demonstration_id)
        declaration = declarations.get(item.demonstration_id, EpisodeDeclaration(source_folder=name, origin=origin))
        products = tuple(EpisodeProduct(
            name=product.name, kind=product.kind, file_format=product.file_format,
            relative_path=product.relative_path, artifact_id=product.artifact_id, sha256=product.content_hash,
            primary_key=product.primary_key, record_count=product.profile.record_count,
        ) for product in item.products)
        refs = _read_declarations(declaration, root, artifact_store, products)
        episodes.append(_episode(item, declaration, refs, products))
        for parameter, value in categorical_fields(item.task_input.parsed).items():
            values.setdefault(parameter, set()).add(value)
    context = collection.supplementary_context
    cited = [fingerprint for episode in episodes if episode.evidence
             for fingerprint in episode.evidence.cited_source_fingerprints]
    return EpisodeManifest(
        schema_version=3 if any(episode.products for episode in episodes) else 2,
        project_id=collection.project_id, collection_id=collection.collection_id, episodes=tuple(episodes),
        context=EpisodeArtifact(artifact_id=context.artifact_id, sha256=context.content_hash) if context else None,
        episode_count=len(episodes), record_count=sum(episode.record_count for episode in episodes),
        parameter_value_counts={name: len(items) for name, items in sorted(values.items())},
        duplicate_pairs=sum(issue.code == "duplicate_demonstration" for issue in collection.issues),
        repeated_task_groups=len(episodes) - len({item.task_group for item in episodes}),
        shared_source_count=sum(count > 1 for count in Counter(cited).values()),
    )

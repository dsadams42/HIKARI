"""Local-file acquisition confined to one explicitly authorized root."""

from __future__ import annotations

import hashlib
import mimetypes
from pathlib import Path

from hikari.acquisition.base import AcquisitionDenied, AcquisitionProvider
from hikari.acquisition.models import (
    AcquisitionBudget,
    AcquisitionEvent,
    AcquisitionMode,
    RetrievalRequest,
    RetrievedArtifact,
    SearchRequest,
    SearchResponse,
)


class LocalAcquisitionProvider(AcquisitionProvider):
    evidence_route = "local"

    def __init__(
        self, root: Path, *, cache_root: Path, budget: AcquisitionBudget
    ) -> None:
        super().__init__(cache_root=cache_root, budget=budget)
        self.root = root.resolve(strict=True)

    def search(self, request: SearchRequest) -> SearchResponse:
        raise AcquisitionDenied("local provider does not perform search")

    def retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
        self.budget.begin_request()
        requested = Path(request.uri)
        candidate = requested if requested.is_absolute() else self.root / requested
        resolved = candidate.resolve(strict=True)
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise AcquisitionDenied("local path is outside the authorized root") from exc
        if resolved.is_symlink() or bool(
            getattr(resolved, "is_junction", lambda: False)()
        ):
            raise AcquisitionDenied("local links and reparse points are not allowed")
        content = resolved.read_bytes()
        self.budget.add_bytes(len(content))
        digest = hashlib.sha256(content).hexdigest()
        media_type = mimetypes.guess_type(resolved.name)[0] or "application/octet-stream"
        result = RetrievedArtifact(
            request_id=request.request_id,
            uri=resolved.as_uri(),
            mode=AcquisitionMode.LOCAL,
            provider="local",
            media_type=media_type,
            content=content,
            content_hash=digest,
            provider_metadata={"relative_path": str(resolved.relative_to(self.root))},
        )
        self.cache.record(
            AcquisitionEvent(
                request_id=request.request_id,
                operation="retrieve",
                provider="local",
                mode=AcquisitionMode.LOCAL,
                request_parameters={"relative_path": str(resolved.relative_to(self.root))},
                provider_status="local_read",
                content_hash=digest,
            )
        )
        return result


__all__ = ["LocalAcquisitionProvider"]

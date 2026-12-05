"""Discover public sources with Codex and retrieve original publisher bytes."""

from pathlib import Path
from threading import Lock

from hikari.acquisition.base import AcquisitionDenied, AcquisitionProvider
from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider, Runner
from hikari.acquisition.direct import (
    DirectHttpAcquisitionProvider,
    DirectHttpConfig,
    DirectHttpTransport,
)
from hikari.acquisition.models import (
    AcquisitionBudget,
    RetrievalRequest,
    RetrievedArtifact,
    SearchRequest,
    SearchResponse,
)


class CodexWebDirectHttpProvider(AcquisitionProvider):
    """Compose separately authorized routes under one acquisition budget and receipt log."""

    evidence_route = "codex-web-direct-http"

    def __init__(
        self,
        search_config: CodexWebConfig,
        retrieval_config: DirectHttpConfig,
        *,
        cache_root: Path,
        budget: AcquisitionBudget,
        runner: Runner | None = None,
        transport: DirectHttpTransport | None = None,
    ) -> None:
        if not (search_config.external_transfer_authorized and retrieval_config.external_transfer_authorized):
            raise AcquisitionDenied("external transfer must be authorized for both Codex web search and direct HTTP")
        if not (search_config.allowed_domains and retrieval_config.allowed_domains):
            raise AcquisitionDenied("Codex web search and direct HTTP both require a domain allowlist")
        super().__init__(cache_root=cache_root, budget=budget)
        self._search = CodexWebSearchProvider(
            search_config, cache_root=cache_root, budget=self.budget, runner=runner,
        )
        self._retrieval = DirectHttpAcquisitionProvider(
            retrieval_config, cache_root=cache_root, budget=self.budget, transport=transport,
        )
        self._lock = Lock()

    def search(self, request: SearchRequest) -> SearchResponse:
        with self._lock:
            return self._search.search(request)

    def retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
        with self._lock:
            return self._retrieval.retrieve(request)

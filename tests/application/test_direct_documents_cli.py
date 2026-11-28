import json
from pathlib import Path

from hikari.acquisition.direct import (
    DirectHttpAcquisitionProvider,
    DirectHttpConfig,
    DirectHttpResponse,
)
from hikari.acquisition.models import AcquisitionBudget
from hikari.cli import main
from hikari.evidence.store import ArtifactStore


def test_direct_fetch_archives_exact_bytes_with_provenance(tmp_path: Path, capsys) -> None:
    content = b"Archive this exact report.\n"
    provider = DirectHttpAcquisitionProvider(
        DirectHttpConfig(allowed_domains=("example.org",), external_transfer_authorized=True),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=1, max_results=1, max_bytes=4096),
        transport=lambda url, *_: (
            DirectHttpResponse(404, {}, b"") if url.endswith("/robots.txt")
            else DirectHttpResponse(200, {"Content-Type": "text/plain"}, content)
        ),
    )
    command = [
        "documents", "fetch", "--workspace", str(tmp_path),
        "--url", "https://example.org/report", "--allowed-domain", "example.org",
    ]
    assert main(command, direct_http_provider=provider) == 1
    assert "explicit transfer authorization" in capsys.readouterr().err
    assert provider.budget.requests == 0
    assert main([*command, "--authorize-external-transfer"], direct_http_provider=provider) == 0
    response = json.loads(capsys.readouterr().out)
    store = ArtifactStore(tmp_path / "document-store")
    artifact = store.get(response["artifact"]["artifact_id"])
    assert store.read_bytes(artifact.artifact_id) == content
    assert artifact.content_hash == artifact.metadata["retrieval_content_hash"]
    assert artifact.metadata["provider"] == "direct-http"
    assert response["parse"]["fragment_count"] == 1


def test_direct_fetch_preserves_declared_charset_for_parsing(tmp_path: Path, capsys) -> None:
    content = b"Caf\xe9 monitoring report."
    provider = DirectHttpAcquisitionProvider(
        DirectHttpConfig(
            allowed_domains=("example.org",), external_transfer_authorized=True,
            min_domain_interval_seconds=0,
        ),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(max_requests=1, max_results=1, max_bytes=4096),
        transport=lambda url, *_: (
            DirectHttpResponse(404, {}, b"") if url.endswith("/robots.txt")
            else DirectHttpResponse(200, {"Content-Type": 'Text/Plain; charset="windows-1252"'}, content)
        ),
    )
    assert main([
        "documents", "fetch", "--workspace", str(tmp_path),
        "--url", "https://example.org/report", "--allowed-domain", "example.org",
        "--authorize-external-transfer",
    ], direct_http_provider=provider) == 0
    response = json.loads(capsys.readouterr().out)
    store = ArtifactStore(tmp_path / "document-store")
    artifact = store.get(response["artifact"]["artifact_id"])
    assert artifact.media_type == 'text/plain; charset="windows-1252"'
    assert store.read_bytes(artifact.artifact_id) == content
    assert response["parse"]["fragment_count"] == 1

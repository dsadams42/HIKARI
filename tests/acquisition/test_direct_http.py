from __future__ import annotations

import hashlib
import socket
from pathlib import Path

import pytest

from hikari.acquisition.base import (
    AcquisitionBudgetExceeded,
    AcquisitionDenied,
    AcquisitionError,
    AcquisitionProviderError,
)
from hikari.acquisition.direct import (
    DirectHttpAcquisitionProvider,
    DirectHttpConfig,
    DirectHttpResponse,
)
from hikari.acquisition.models import (
    AcquisitionBudget,
    AcquisitionMode,
    RetrievalRequest,
    SearchRequest,
)


_REPORT = "https://public.example/report"
_ROBOTS = "https://public.example/robots.txt"


class _Responses:
    def __init__(self, **responses: DirectHttpResponse) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, str], float, int]] = []

    def __call__(
        self, url: str, headers: dict[str, str], timeout: float, max_bytes: int
    ) -> DirectHttpResponse:
        self.calls.append((url, headers, timeout, max_bytes))
        return self.responses[url]


def _provider(
    tmp_path: Path,
    transport: _Responses | None = None,
    *,
    allowed_domains: tuple[str, ...] = ("public.example",),
    authorized: bool = True,
    max_bytes: int = 1000,
    max_requests: int = 2,
    budget_bytes: int = 1000,
    max_redirects: int = 2,
) -> DirectHttpAcquisitionProvider:
    return DirectHttpAcquisitionProvider(
        DirectHttpConfig(
            user_agent="hikari-test/1",
            allowed_domains=allowed_domains,
            external_transfer_authorized=authorized,
            min_domain_interval_seconds=0,
            max_bytes=max_bytes,
            max_redirects=max_redirects,
        ),
        cache_root=tmp_path / "cache",
        budget=AcquisitionBudget(
            max_requests=max_requests, max_results=1, max_bytes=budget_bytes
        ),
        transport=transport,
    )


def test_direct_retrieval_preserves_bytes_and_audits_binary_safe_cache(tmp_path: Path) -> None:
    raw = b"%PDF-1.4\n\xff\x00raw bytes"
    final_url = "https://archive.example/report.pdf"
    transport = _Responses(
        **{
            _ROBOTS: DirectHttpResponse(404, {}, b""),
            _REPORT: DirectHttpResponse(302, {"location": final_url}, b""),
            "https://archive.example/robots.txt": DirectHttpResponse(404, {}, b""),
            final_url: DirectHttpResponse(200, {"Content-Type": "Application/PDF"}, raw),
        }
    )
    provider = _provider(
        tmp_path, transport, allowed_domains=("public.example", "archive.example")
    )
    request = RetrievalRequest(request_id="report", uri=_REPORT)

    artifact = provider.retrieve(request)
    cached = provider.retrieve(request)

    assert artifact == cached
    assert artifact.mode is AcquisitionMode.LIVE
    assert artifact.uri == _REPORT
    assert artifact.provider == "direct-http"
    assert artifact.media_type == "application/pdf"
    assert artifact.content == raw
    assert artifact.content_hash == hashlib.sha256(raw).hexdigest()
    assert artifact.provider_metadata["final_url"] == final_url
    assert artifact.provider_metadata["status_code"] == 200
    assert [call[0] for call in transport.calls] == [
        _ROBOTS,
        _REPORT,
        "https://archive.example/robots.txt",
        final_url,
    ]
    assert transport.calls[0][1]["User-Agent"] == "hikari-test/1"
    assert all(0 < call[2] <= provider.config.timeout_seconds for call in transport.calls)
    assert [event.provider_status for event in provider.cache.events()] == [
        "live_success",
        "live_cache",
    ]
    assert provider.budget.bytes == 2 * len(raw)
    with pytest.raises(AcquisitionBudgetExceeded, match="request budget"):
        provider.retrieve(request)


@pytest.mark.parametrize(
    ("authorized", "allowed_domains", "url"),
    [
        (False, ("public.example",), _REPORT),
        (True, (), _REPORT),
        (True, ("public.example",), "https://public.example.invalid/report"),
        (True, ("public.example",), "https://unlisted.public.example/report"),
        (True, ("127.0.0.1",), "http://127.0.0.1/report"),
        (True, ("224.0.0.1",), "http://224.0.0.1/report"),
        (True, ("2600::%25eth0",), "http://[2600::%25eth0]/report"),
        (True, ("public.example",), "https://name:secret@public.example/report"),
        (True, ("public.example",), "https://public.example/report?access_token=secret"),
        (True, ("public.example",), "https://public.example/report#access_token=secret"),
        (True, ("public.example",), "file:///report"),
    ],
)
def test_direct_retrieval_denies_disallowed_target_before_transport(
    tmp_path: Path, authorized: bool, allowed_domains: tuple[str, ...], url: str
) -> None:
    transport = _Responses()
    provider = _provider(
        tmp_path, transport, allowed_domains=allowed_domains, authorized=authorized
    )

    with pytest.raises(AcquisitionDenied):
        provider.retrieve(RetrievalRequest(request_id="denied", uri=url))

    assert transport.calls == []
    assert provider.cache.events()[0].provider_status == "denied"
    assert "secret" not in provider.cache.events_path.read_text()


def test_direct_retrieval_does_not_follow_unlisted_redirect(tmp_path: Path) -> None:
    transport = _Responses(
        **{
            _ROBOTS: DirectHttpResponse(404, {}, b""),
            _REPORT: DirectHttpResponse(
                302, {"Location": "https://other.example/report"}, b""
            ),
        }
    )
    provider = _provider(tmp_path, transport)

    with pytest.raises(AcquisitionDenied, match="allowlist"):
        provider.retrieve(RetrievalRequest(request_id="redirect", uri=_REPORT))

    assert [call[0] for call in transport.calls] == [_ROBOTS, _REPORT]


def test_direct_retrieval_checks_wildcard_robots_rule(tmp_path: Path) -> None:
    transport = _Responses(
        **{
            _ROBOTS: DirectHttpResponse(
                200,
                {"content-type": "text/plain"},
                b"User-agent: hikari-test\nDisallow: /*.pdf$\n",
            ),
        }
    )
    provider = _provider(tmp_path, transport)

    with pytest.raises(AcquisitionDenied, match="robots"):
        provider.retrieve(
            RetrievalRequest(request_id="robots", uri="https://public.example/report.pdf")
        )

    assert [call[0] for call in transport.calls] == [_ROBOTS]


def test_live_transport_rejects_private_dns_record_before_connecting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def resolve(hostname, port, **kwargs):
        assert hostname == "public.example"
        return [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("8.8.8.8", port)),
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", port)),
        ]

    def unexpected_socket(*args, **kwargs):
        pytest.fail("a hostname with a non-public DNS answer reached the socket")

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "socket", unexpected_socket)
    provider = _provider(tmp_path)

    with pytest.raises(AcquisitionDenied, match="non-public"):
        provider.retrieve(RetrievalRequest(request_id="private", uri=_REPORT))


def test_direct_retrieval_limits_redirect_attempts(tmp_path: Path) -> None:
    transport = _Responses(
        **{
            _ROBOTS: DirectHttpResponse(404, {}, b""),
            _REPORT: DirectHttpResponse(302, {"Location": "/second"}, b""),
            "https://public.example/second": DirectHttpResponse(
                302, {"Location": "/third"}, b""
            ),
        }
    )
    provider = _provider(tmp_path, transport, max_redirects=1)

    with pytest.raises(AcquisitionProviderError, match="redirect limit"):
        provider.retrieve(RetrievalRequest(request_id="redirect-loop", uri=_REPORT))

    assert [call[0] for call in transport.calls] == [
        _ROBOTS,
        _REPORT,
        "https://public.example/second",
    ]


@pytest.mark.parametrize(("max_bytes", "budget_bytes"), [(4, 1000), (1000, 4)])
def test_direct_retrieval_rejects_oversized_content(
    tmp_path: Path, max_bytes: int, budget_bytes: int
) -> None:
    transport = _Responses(
        **{
            _ROBOTS: DirectHttpResponse(404, {}, b""),
            _REPORT: DirectHttpResponse(200, {}, b"12345"),
        }
    )
    provider = _provider(
        tmp_path, transport, max_bytes=max_bytes, budget_bytes=budget_bytes
    )

    with pytest.raises(AcquisitionBudgetExceeded, match="byte"):
        provider.retrieve(RetrievalRequest(request_id="oversized", uri=_REPORT))

    assert transport.calls[-1][3] == 4
    assert list(provider.cache.entries.iterdir()) == []


def test_direct_retrieval_rejects_search(tmp_path: Path) -> None:
    provider = _provider(tmp_path, _Responses())

    with pytest.raises(AcquisitionError, match="does not perform search"):
        provider.search(SearchRequest(request_id="search", query="public research"))


def test_robots_rate_limit_applies_after_path_is_denied(tmp_path: Path) -> None:
    transport = _Responses(
        **{
            _ROBOTS: DirectHttpResponse(
                200,
                {"content-type": "text/plain"},
                b"User-agent: *\nDisallow: /report\nCrawl-delay: 60\n",
            )
        }
    )
    provider = _provider(tmp_path, transport)

    with pytest.raises(AcquisitionDenied, match="robots"):
        provider.retrieve(RetrievalRequest(request_id="denied", uri=_REPORT))
    with pytest.raises(AcquisitionProviderError, match="rate limit"):
        provider.retrieve(RetrievalRequest(request_id="retry", uri=_REPORT))

    assert [call[0] for call in transport.calls] == [_ROBOTS]


def test_live_transport_keeps_the_hostname_in_tls_and_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hikari.acquisition import direct

    client, server = socket.socketpair()
    server.settimeout(1)
    sni: list[str] = []

    class TestTlsSocket:
        def __getattr__(self, name: str):
            return getattr(client, name)

        def do_handshake(self) -> None:
            pass

    class TestTlsContext:
        def wrap_socket(self, sock, *, server_hostname, do_handshake_on_connect):
            assert sock is client
            sni.append(server_hostname)
            return TestTlsSocket()

    monkeypatch.setattr(direct, "_connect", lambda *args: client)
    monkeypatch.setattr(direct.ssl, "create_default_context", TestTlsContext)
    monkeypatch.setattr(direct.ssl, "SSLSocket", TestTlsSocket)
    try:
        server.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nabc")

        response = direct._live_transport(_REPORT, {}, timeout=2, max_bytes=10)

        assert response.content == b"abc"
        assert sni == ["public.example"]
        request = server.recv(2048)
        assert b"Host: public.example\r\n" in request
    finally:
        client.close()
        server.close()

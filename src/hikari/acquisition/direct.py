"""Retrieve a known public HTTP(S) document as source bytes."""

from __future__ import annotations

import base64
import hashlib
import http.client
import ipaddress
import math
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from string import ascii_letters, digits
from typing import Any
from urllib.parse import SplitResult, parse_qsl, quote, urljoin, urlsplit

from hikari.acquisition.base import (
    AcquisitionBudgetExceeded,
    AcquisitionDenied,
    AcquisitionError,
    AcquisitionNotFound,
    AcquisitionProvider,
    AcquisitionProviderError,
    BudgetTracker,
)
from hikari.acquisition.models import (
    AcquisitionBudget,
    AcquisitionEvent,
    AcquisitionMode,
    RetrievalRequest,
    RetrievedArtifact,
    SearchRequest,
    SearchResponse,
)

_PROVIDER = "direct-http"
_REDIRECTS = {301, 302, 303, 307, 308}
_MISSING = {404, 410}
_ROBOTS_MAX_BYTES = 512_000
_DNS_SLOTS = threading.BoundedSemaphore(4)
_UNRESERVED = frozenset(ascii_letters + digits + "-._~")
_URL_SAFE = "!$&'()*+,;=:@/%"
_ESCAPE = re.compile(r"%([0-9a-fA-F]{2})")
_SENSITIVE_PARAMETER = re.compile(
    r"(?:^|[-_])(?:api[-_]?key|auth|authorization|credential|password|passwd|"
    r"secret|signature|token)(?:$|[-_])",
    re.I,
)


@dataclass(frozen=True)
class DirectHttpConfig:
    user_agent: str = "hikari-science/0.1"
    allowed_domains: tuple[str, ...] = ()
    external_transfer_authorized: bool = False
    timeout_seconds: float = 15.0
    max_bytes: int = 5_000_000
    max_redirects: int = 4
    min_domain_interval_seconds: float = 1.0

    def __post_init__(self) -> None:
        if not self.user_agent.strip() or not all(
            32 <= ord(character) <= 126 for character in self.user_agent
        ):
            raise ValueError("user agent must be a nonempty printable ASCII string")
        if not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("timeout must be finite and positive")
        if self.max_bytes <= 0 or not 0 <= self.max_redirects <= 10:
            raise ValueError("byte limit must be positive and redirect limit must be 0–10")
        if (
            not math.isfinite(self.min_domain_interval_seconds)
            or self.min_domain_interval_seconds < 0
        ):
            raise ValueError("domain interval must be finite and nonnegative")


@dataclass(frozen=True)
class DirectHttpResponse:
    status_code: int
    headers: dict[str, str]
    content: bytes


# Transports perform one GET and do not follow redirects. The default transport
# additionally resolves and pins a public address and enforces the passed limits.
DirectHttpTransport = Callable[[str, dict[str, str], float, int], DirectHttpResponse]


class DirectHttpAcquisitionProvider(AcquisitionProvider):
    def __init__(
        self,
        config: DirectHttpConfig,
        *,
        cache_root: Path,
        budget: AcquisitionBudget | BudgetTracker,
        transport: DirectHttpTransport | None = None,
    ) -> None:
        super().__init__(cache_root=cache_root, budget=budget)
        self.config = config
        self.transport = transport if transport is not None else _live_transport
        self._allowed_domains = frozenset(_hostname(host) for host in config.allowed_domains)
        self._ready_at: dict[str, float] = {}
        self._last_request_at: dict[str, float] = {}
        self._robots_interval: dict[str, float] = {}
        self._lock = threading.Lock()

    def search(self, request: SearchRequest) -> SearchResponse:
        raise AcquisitionDenied(
            "direct HTTP acquisition does not perform search; supply a known URL"
        )

    def retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
        with self._lock:
            return self._retrieve(request)

    def _retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
        request_parameters: dict[str, object] = {"formats": list(request.formats)}
        try:
            if not self.config.external_transfer_authorized:
                raise AcquisitionDenied("external transfer for direct HTTP is not authorized")
            if not self._allowed_domains:
                raise AcquisitionDenied("direct HTTP requires a nonempty domain allowlist")
            url = self._url(request.uri)
            parsed = urlsplit(url)
            request_parameters["uri"] = parsed._replace(query="").geturl()
            self.budget.begin_request("retrieval")
            cache_key = self.cache.key(
                "direct-http-retrieve",
                {**request.cache_parameters(), "user_agent": self.config.user_agent},
            )
            max_bytes = min(self.config.max_bytes, self.budget.remaining_bytes)
            if max_bytes <= 0:
                raise AcquisitionBudgetExceeded("acquisition byte budget exhausted")
            cached = self.cache.get_json(cache_key)
            if cached is None:
                result = self._fetch(request, url, max_bytes)
            else:
                result = self._cached_artifact(cached)
            if len(result.content) > max_bytes:
                raise AcquisitionBudgetExceeded("direct HTTP response exceeds the byte limit")
            self.budget.add_bytes(len(result.content))
            if cached is None:
                self.cache.put_json(
                    cache_key,
                    {
                        **result.model_dump(exclude={"content"}, mode="json"),
                        "content_base64": base64.b64encode(result.content).decode("ascii"),
                    },
                )
        except AcquisitionError as exc:
            self.cache.record(
                AcquisitionEvent(
                    request_id=request.request_id,
                    operation="retrieve",
                    provider=_PROVIDER,
                    mode=AcquisitionMode.LIVE,
                    request_parameters=request_parameters,
                    provider_status="denied" if isinstance(exc, AcquisitionDenied) else "error",
                    error=str(exc),
                )
            )
            raise
        self.cache.record(
            AcquisitionEvent(
                request_id=request.request_id,
                operation="retrieve",
                provider=_PROVIDER,
                mode=AcquisitionMode.LIVE,
                request_parameters=request_parameters,
                provider_status="live_cache" if cached is not None else "live_success",
                cache_hit=cached is not None,
                content_hash=result.content_hash,
                provider_metadata=result.provider_metadata,
            )
        )
        return result

    def _cached_artifact(self, cached: dict[str, Any]) -> RetrievedArtifact:
        try:
            content = base64.b64decode(cached["content_base64"], validate=True)
            metadata = {key: value for key, value in cached.items() if key != "content_base64"}
            result = RetrievedArtifact.model_validate({**metadata, "content": content})
            if hashlib.sha256(content).hexdigest() != result.content_hash:
                raise ValueError("content hash differs")
            self._url(result.provider_metadata["final_url"])
        except (KeyError, TypeError, ValueError) as exc:
            raise AcquisitionProviderError("direct HTTP cached artifact is invalid") from exc
        return result

    def _url(self, uri: str) -> str:
        try:
            if any(ord(character) <= 32 or ord(character) == 127 for character in uri):
                raise ValueError("invalid URL character")
            parsed = urlsplit(uri)
            host = _hostname(parsed.hostname or "")
            port = parsed.port
            if (
                parsed.scheme not in {"http", "https"}
                or parsed.username is not None
                or port == 0
                or host == "localhost"
                or host.endswith((".localhost", ".local"))
            ):
                raise ValueError("invalid public HTTP URL")
        except (UnicodeError, ValueError) as exc:
            raise AcquisitionDenied("direct HTTP requires a public HTTP(S) URL") from exc
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            if not _is_public(address):
                raise AcquisitionDenied("direct HTTP requires a public HTTP(S) URL")
        if host not in self._allowed_domains:
            raise AcquisitionDenied("direct HTTP target is outside the domain allowlist")
        if any(
            _SENSITIVE_PARAMETER.search(key)
            for part in (parsed.query, parsed.fragment)
            for key, _ in parse_qsl(part, keep_blank_values=True)
        ):
            raise AcquisitionDenied("direct HTTP URL appears to contain credentials")
        netloc = f"[{host}]" if ":" in host else host
        default_port = 443 if parsed.scheme == "https" else 80
        if port is not None and port != default_port:
            netloc = f"{netloc}:{port}"
        return parsed._replace(
            netloc=netloc,
            path=quote(parsed.path or "/", safe=_URL_SAFE),
            query=quote(parsed.query, safe=_URL_SAFE + "?"),
            fragment="",
        ).geturl()

    def _fetch(self, request: RetrievalRequest, url: str, max_bytes: int) -> RetrievedArtifact:
        deadline = time.monotonic() + self.config.timeout_seconds
        robots: dict[str, _RobotsPolicy] = {}
        for remaining in range(self.config.max_redirects, -1, -1):
            parsed = urlsplit(url)
            origin = parsed._replace(path="", query="").geturl()
            if origin not in robots:
                robots[origin] = self._robots(origin, deadline)
            policy = robots[origin]
            host = parsed.hostname or ""
            self._robots_interval[host] = policy.interval_seconds
            if not policy.can_fetch(parsed):
                raise AcquisitionDenied("robots.txt disallows direct HTTP retrieval")
            response = self._get(url, deadline, max_bytes)
            if response.status_code not in _REDIRECTS:
                break
            url = self._redirect(url, response, remaining)
        if response.status_code in _MISSING:
            raise AcquisitionNotFound(f"direct HTTP returned status {response.status_code}")
        if not 200 <= response.status_code < 300 or response.status_code == 206:
            raise AcquisitionProviderError(f"direct HTTP returned status {response.status_code}")
        media_type, separator, parameters = response.headers.get("content-type", "").partition(";")
        media_type = media_type.strip().lower() or "application/octet-stream"
        if separator and parameters.strip():
            media_type = f"{media_type}; {parameters.strip()}"
        metadata = {
            "final_url": url,
            "status_code": response.status_code,
            "snapshot_fidelity": "publisher_original_bytes",
        }
        if encoding := response.headers.get("content-encoding"):
            metadata["content_encoding"] = encoding
        return RetrievedArtifact(
            request_id=request.request_id,
            uri=request.uri,
            mode=AcquisitionMode.LIVE,
            provider=_PROVIDER,
            media_type=media_type,
            content=response.content,
            content_hash=hashlib.sha256(response.content).hexdigest(),
            provider_metadata=metadata,
        )

    def _robots(self, origin: str, deadline: float) -> _RobotsPolicy:
        url = origin + "/robots.txt"
        for remaining in range(self.config.max_redirects, -1, -1):
            response = self._get(url, deadline, _ROBOTS_MAX_BYTES)
            if response.status_code not in _REDIRECTS:
                break
            url = self._redirect(url, response, remaining)
        if response.status_code in _MISSING:
            return _RobotsPolicy()
        if response.status_code in {401, 403}:
            raise AcquisitionDenied("robots.txt denied direct HTTP retrieval")
        if not 200 <= response.status_code < 300 or response.status_code == 206:
            raise AcquisitionProviderError(f"robots.txt returned status {response.status_code}")
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise AcquisitionProviderError("robots.txt returned unsupported content encoding")
        return _parse_robots(response.content, self.config.user_agent)

    def _redirect(self, url: str, response: DirectHttpResponse, remaining: int) -> str:
        if remaining == 0:
            raise AcquisitionProviderError("direct HTTP redirect limit exhausted")
        location = response.headers.get("location")
        if not location:
            raise AcquisitionProviderError("direct HTTP redirect omitted the location")
        try:
            redirected = urljoin(url, location)
        except ValueError as exc:
            raise AcquisitionDenied("direct HTTP redirect has an invalid URL") from exc
        return self._url(redirected)

    def _get(self, url: str, deadline: float, max_bytes: int) -> DirectHttpResponse:
        host = urlsplit(url).hostname or ""
        interval = max(
            self.config.min_domain_interval_seconds, self._robots_interval.get(host, 0.0)
        )
        earliest = max(
            self._ready_at.get(host, 0.0),
            self._last_request_at.get(host, -math.inf) + interval,
        )
        delay = earliest - time.monotonic()
        if delay > 0:
            if delay >= _remaining(deadline):
                raise AcquisitionProviderError(
                    "direct HTTP rate limit exceeds the retrieval timeout"
                )
            time.sleep(delay)
        timeout = _remaining(deadline)
        self._last_request_at[host] = time.monotonic()
        try:
            raw = self.transport(
                url,
                {"User-Agent": self.config.user_agent, "Accept-Encoding": "identity"},
                timeout,
                max_bytes,
            )
        except (OSError, http.client.HTTPException) as exc:
            raise AcquisitionProviderError(
                f"direct HTTP request failed ({type(exc).__name__})"
            ) from exc
        _remaining(deadline)
        headers = {key.lower(): value for key, value in raw.headers.items()}
        if raw.status_code in {429, 503} and (retry_after := headers.get("retry-after")):
            self._ready_at[host] = time.monotonic() + _retry_delay(retry_after)
        if len(raw.content) > max_bytes:
            raise AcquisitionBudgetExceeded("direct HTTP response exceeds the byte limit")
        return DirectHttpResponse(raw.status_code, headers, raw.content)


def _hostname(hostname: str) -> str:
    host = hostname.removesuffix(".").encode("idna").decode("ascii").lower()
    try:
        return ipaddress.ip_address(host).compressed
    except ValueError:
        if not host or len(host) > 253 or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in host.split(".")
        ):
            raise ValueError("allowed domains must be hostnames or IP addresses")
        return host


def _is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address):
        if address.scope_id is not None or address.is_site_local:
            return False
        if address.ipv4_mapped is not None:
            return _is_public(address.ipv4_mapped)
    return address.is_global and not (address.is_multicast or address.is_reserved)


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise AcquisitionProviderError("direct HTTP retrieval timed out")
    return remaining


def _resolve_public(host: str, port: int, deadline: float) -> list:
    if not _DNS_SLOTS.acquire(timeout=_remaining(deadline)):
        raise AcquisitionProviderError("direct HTTP DNS resolution timed out")
    result: Future[list] = Future()

    def resolve() -> None:
        try:
            result.set_result(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except OSError as exc:
            result.set_exception(exc)
        finally:
            _DNS_SLOTS.release()

    try:
        threading.Thread(target=resolve, daemon=True).start()
    except RuntimeError:
        _DNS_SLOTS.release()
        raise
    addresses = result.result(timeout=_remaining(deadline))
    if not addresses or any(not _is_public(ipaddress.ip_address(row[4][0])) for row in addresses):
        raise AcquisitionDenied("direct HTTP target resolved to a non-public address")
    return addresses


def _connect(host: str, port: int, deadline: float) -> socket.socket:
    last_error: OSError | None = None
    for family, kind, protocol, _, address in _resolve_public(host, port, deadline)[:4]:
        timeout = _remaining(deadline)
        sock = socket.socket(family, kind, protocol)
        try:
            sock.settimeout(timeout)
            sock.connect(address)
        except OSError as exc:
            last_error = exc
            sock.close()
        else:
            return sock
    raise OSError("could not connect to a resolved public address") from last_error


def _live_transport(
    url: str, headers: dict[str, str], timeout: float, max_bytes: int
) -> DirectHttpResponse:
    deadline = time.monotonic() + timeout
    target = urlsplit(url)
    host = target.hostname or ""
    port = target.port or (443 if target.scheme == "https" else 80)
    connection = http.client.HTTPConnection(host, port=port)
    request_target = target._replace(scheme="", netloc="").geturl()
    sock = _connect(host, port, deadline)
    timer: threading.Timer | None = None
    try:
        if target.scheme == "https":
            sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=host, do_handshake_on_connect=False
            )
        sock.settimeout(_remaining(deadline))

        def interrupt() -> None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        # A socket inactivity timeout alone does not bound a slow response.
        timer = threading.Timer(_remaining(deadline), interrupt)
        timer.daemon = True
        timer.start()
        if isinstance(sock, ssl.SSLSocket):
            sock.do_handshake()
        connection.sock = sock  # The validated address is already connected.
        connection.request("GET", request_target, headers={**headers, "Host": target.netloc})
        with connection.getresponse() as response:
            body = b""
            if 200 <= response.status < 300:
                if response.length is not None and response.length > max_bytes:
                    raise AcquisitionBudgetExceeded("direct HTTP response exceeds the byte limit")
                body = response.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise AcquisitionBudgetExceeded("direct HTTP response exceeds the byte limit")
                if response.length:
                    raise AcquisitionProviderError("direct HTTP response body was incomplete")
            _remaining(deadline)
            return DirectHttpResponse(response.status, dict(response.getheaders()), body)
    finally:
        if timer is not None:
            timer.cancel()
        connection.close()
        sock.close()


def _retry_delay(value: str) -> float:
    try:
        if value.isascii() and value.isdigit():
            return float(value)
        moment = parsedate_to_datetime(value)
        if moment.tzinfo is not None:
            return max(0.0, moment.timestamp() - time.time())
    except (OverflowError, TypeError, ValueError):
        pass
    return 0.0


@dataclass(frozen=True)
class _RobotsPolicy:
    rules: tuple[tuple[str, bool], ...] = ()
    interval_seconds: float = 0.0

    def can_fetch(self, url: SplitResult) -> bool:
        path = _robots_path(url.path + ("?" + url.query if url.query else ""))
        return max(
            (
                (len(pattern), allowed)
                for pattern, allowed in self.rules
                if _matches_path(path, pattern)
            ),
            default=(0, True),
        )[1]


def _parse_robots(content: bytes, user_agent: str) -> _RobotsPolicy:
    groups: list[tuple[list[str], list[tuple[str, str]]]] = []
    agents: list[str] = []
    directives: list[tuple[str, str]] = []
    for line in content.decode("utf-8-sig", errors="replace").splitlines():
        field, _, value = line.partition("#")[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent" and value:
            if directives:
                groups.append((agents, directives))
                agents, directives = [], []
            agents.append(value.lower())
        elif agents and field in {"allow", "disallow", "crawl-delay", "request-rate"}:
            directives.append((field, value))
    if agents:
        groups.append((agents, directives))

    product = user_agent.strip().split()[0].partition("/")[0].lower()
    selected = [(names, rules) for names, rules in groups if product in names]
    if not selected:
        selected = [(names, rules) for names, rules in groups if "*" in names]
    patterns: list[tuple[str, bool]] = []
    interval = 0.0
    for _, rules in selected:
        for field, value in rules:
            if field in {"allow", "disallow"} and value.startswith("/"):
                patterns.append((_robots_path(value), field == "allow"))
            elif field == "crawl-delay" and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
                interval = max(interval, float(value))
            elif field == "request-rate" and (rate := re.fullmatch(r"([0-9]+)/([0-9]+)", value)):
                requests, seconds = map(float, rate.groups())
                if requests > 0:
                    interval = max(interval, seconds / requests)
    return _RobotsPolicy(tuple(patterns), interval)


def _robots_path(path: str) -> str:
    def normalize(match: re.Match[str]) -> str:
        character = chr(int(match[1], 16))
        return character if character in _UNRESERVED else match[0].upper()

    return _ESCAPE.sub(normalize, quote(path, safe=_URL_SAFE + "?"))


def _matches_path(path: str, pattern: str) -> bool:
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    first, *rest = pattern.split("*")
    if not rest:
        return path == first if anchored else path.startswith(first)
    if not path.startswith(first):
        return False
    position = len(first)
    for part in rest[:-1]:
        index = path.find(part, position)
        if index < 0:
            return False
        position = index + len(part)
    last = rest[-1]
    if anchored:
        return len(path) - len(last) >= position and path.endswith(last)
    return path.find(last, position) >= 0


__all__ = [
    "DirectHttpAcquisitionProvider",
    "DirectHttpConfig",
    "DirectHttpResponse",
    "DirectHttpTransport",
]

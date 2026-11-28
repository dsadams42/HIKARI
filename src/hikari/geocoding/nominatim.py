"""Policy-bounded Nominatim adapter with canonical caching and review-only results."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.geocoding.base import GeocodingDenied, GeocodingProviderError
from hikari.geocoding.cache import GeocodingCache
from hikari.geocoding.models import (
    ForwardGeocodeRequest,
    GeocodeCandidate,
    GeocodeDisposition,
    GeocodeResponse,
    ReverseGeocodeRequest,
)


class TransportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: int
    final_url: str
    body: bytes


Transport = Callable[[str, dict[str, str], dict[str, str], float], TransportResponse]


class _NominatimPolicyDenied(GeocodingDenied, GeocodingProviderError):
    """Preserve the provider-error contract while identifying a policy denial."""


class NominatimConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    endpoint: str = "https://nominatim.openstreetmap.org"
    user_agent: str
    external_transfer_authorized: bool = False
    timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    max_results: int = Field(default=5, ge=1, le=10)
    max_response_bytes: int = Field(default=2_000_000, gt=0)
    minimum_interval_seconds: float = Field(default=1.0, ge=1.0)

    @model_validator(mode="after")
    def safe_endpoint(self) -> NominatimConfig:
        parsed = urllib.parse.urlparse(self.endpoint)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("Nominatim endpoint must use HTTPS")
        if len(self.user_agent) < 12 or not any(
            token in self.user_agent.lower() for token in ("contact=", "mailto:", "@")
        ):
            raise ValueError("an identifying User-Agent with contact is required")
        return self


class PublicNominatimRateLimiter:
    _lock = threading.Lock()
    _last_by_host: dict[str, float] = {}

    def __init__(self, *, clock: Callable[[], float] = time.monotonic, sleeper: Callable[[float], None] = time.sleep) -> None:
        self.clock = clock
        self.sleeper = sleeper

    def wait(self, host: str, interval: float) -> None:
        with self._lock:
            now = self.clock()
            delay = interval - (now - self._last_by_host.get(host, now - interval))
            if delay > 0:
                self.sleeper(delay)
                now = self.clock()
            self._last_by_host[host] = now


class NominatimProvider:
    provider_id = "nominatim"
    attribution = "© OpenStreetMap contributors"
    license = "ODbL 1.0"

    def __init__(
        self,
        config: NominatimConfig,
        *,
        cache_root: Path,
        transport: Transport | None = None,
        limiter: PublicNominatimRateLimiter | None = None,
    ) -> None:
        self.config = config
        self.cache = GeocodingCache(cache_root)
        self.transport = transport or _urllib_transport
        self.limiter = limiter or PublicNominatimRateLimiter()
        parsed = urllib.parse.urlparse(config.endpoint)
        self._host = parsed.hostname or ""

    def forward(self, request: ForwardGeocodeRequest) -> GeocodeResponse:
        self._authorize(
            " ".join(
                (
                    request.query,
                    *request.structured_address.keys(),
                    *request.structured_address.values(),
                    *request.country_codes,
                    request.language or "",
                )
            )
        )
        limit = min(request.limit, self.config.max_results)
        params = {
            "format": "jsonv2",
            "addressdetails": "1",
            "limit": str(limit),
            "q": request.query,
        }
        for key, value in sorted(request.structured_address.items()):
            params[key] = value
        if request.country_codes:
            params["countrycodes"] = ",".join(code.lower() for code in request.country_codes)
        if request.language:
            params["accept-language"] = request.language
        return self._execute("search", request.request_id, params, reverse=False)

    def reverse(self, request: ReverseGeocodeRequest) -> GeocodeResponse:
        self._authorize(f"{request.latitude},{request.longitude}")
        params = {
            "format": "jsonv2",
            "addressdetails": "1",
            "lat": str(request.latitude),
            "lon": str(request.longitude),
        }
        if request.language:
            params["accept-language"] = request.language
        return self._execute("reverse", request.request_id, params, reverse=True)

    def _execute(self, operation: str, request_id: str, params: dict[str, str], *, reverse: bool) -> GeocodeResponse:
        key = self.cache.key(
            operation,
            {"endpoint": self.config.endpoint, "parameters": params},
        )
        cached = self.cache.get(key)
        if cached is not None:
            return GeocodeResponse.model_validate({**cached, "request_id": request_id, "cached": True})
        self.limiter.wait(self._host, self.config.minimum_interval_seconds)
        url = self.config.endpoint.rstrip("/") + f"/{operation}"
        response = self.transport(
            url,
            params,
            {"User-Agent": self.config.user_agent, "Accept": "application/json"},
            self.config.timeout_seconds,
        )
        final = urllib.parse.urlparse(response.final_url)
        if final.scheme != "https" or final.hostname != self._host:
            raise _NominatimPolicyDenied("Nominatim response host is not approved")
        if response.status in (401, 403):
            raise _NominatimPolicyDenied(f"Nominatim returned HTTP {response.status}")
        if response.status != 200:
            raise GeocodingProviderError(f"Nominatim returned HTTP {response.status}")
        if len(response.body) > self.config.max_response_bytes:
            raise GeocodingProviderError("Nominatim response exceeds byte limit")
        try:
            decoded = json.loads(response.body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GeocodingProviderError("Nominatim returned malformed JSON") from exc
        rows = ([decoded] if reverse and isinstance(decoded, dict) and "lat" in decoded else decoded)
        if not isinstance(rows, list):
            raise GeocodingProviderError("Nominatim response has an unexpected shape")
        candidates = tuple(self._candidate(item) for item in rows[: self.config.max_results] if isinstance(item, dict))
        disposition = (
            GeocodeDisposition.NO_MATCH
            if not candidates
            else GeocodeDisposition.AMBIGUOUS
            if len(candidates) > 1
            else GeocodeDisposition.MATCHED
        )
        warnings = (
            ("Boundary-sensitive reverse geocoding is a candidate interpretation requiring review.",)
            if reverse and candidates
            else ()
        )
        result = GeocodeResponse(
            request_id=request_id,
            provider_id=self.provider_id,
            candidates=candidates,
            disposition=disposition,
            attribution=self.attribution,
            license=self.license,
            warnings=warnings,
            requires_human_review=True,
            provider_metadata={"endpoint_host": self._host, "operation": operation},
        )
        self.cache.put(key, result.model_dump(mode="json"))
        return result

    @staticmethod
    def _candidate(item: dict[str, Any]) -> GeocodeCandidate:
        bounds = item.get("boundingbox")
        bbox = None
        if isinstance(bounds, list) and len(bounds) == 4:
            bbox = tuple(float(value) for value in bounds)
        place_id = str(item.get("place_id", "unknown"))
        return GeocodeCandidate(
            candidate_id=f"nominatim-{place_id}",
            latitude=float(item["lat"]),
            longitude=float(item["lon"]),
            display_name=str(item.get("display_name") or "Unnamed place"),
            bounding_box=bbox,  # type: ignore[arg-type]
            category=item.get("category") or item.get("class"),
            place_type=item.get("type"),
            osm_type=item.get("osm_type"),
            osm_id=int(item["osm_id"]) if item.get("osm_id") is not None else None,
            importance=float(item["importance"]) if item.get("importance") is not None else None,
            address={str(k): str(v) for k, v in (item.get("address") or {}).items()},
            raw_identifiers={"place_id": place_id},
        )

    def _authorize(self, text: str) -> None:
        if not self.config.external_transfer_authorized:
            raise GeocodingDenied("external geocoding transfer is not authorized")
        if re.search(r"(?i)(api[_-]?key|password|secret|token)\s*[:=]", text):
            raise GeocodingDenied("sensitive query material cannot be transferred")


def _urllib_transport(url: str, parameters: dict[str, str], headers: dict[str, str], timeout: float) -> TransportResponse:
    full_url = url + "?" + urllib.parse.urlencode(parameters)
    request = urllib.request.Request(full_url, headers=headers, method="GET")
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
            return None

    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return TransportResponse(
                status=response.status,
                final_url=response.geturl(),
                body=response.read(),
            )
    except urllib.error.HTTPError as exc:
        return TransportResponse(status=exc.code, final_url=exc.url, body=exc.read())
    except urllib.error.URLError as exc:
        raise GeocodingProviderError(f"Nominatim transport failed: {type(exc.reason).__name__}") from exc


__all__ = ["NominatimConfig", "NominatimProvider", "PublicNominatimRateLimiter", "TransportResponse"]

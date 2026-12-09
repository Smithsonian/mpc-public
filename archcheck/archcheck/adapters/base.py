"""Adapter base class, shared HTTP client and the errors adapters raise.

Adapters report what an archive says. They never decide verdicts. On any
failure they raise an error. An empty list means only "the archive answered
and holds nothing here". An empty list can reject real data. So an adapter
must never return an empty list in place of an error.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol

import requests

from archcheck import config
from archcheck.models import Coverage, Exposure, SkyRegion, TimeWindow

__all__ = [
    "ArchiveAPIError",
    "ArchiveAdapter",
    "Coverage",
    "CredentialError",
    "Exposure",
    "HttpClient",
    "ResultTruncated",
    "SkyRegion",
    "SourceUnavailable",
    "TimeWindow",
]


class AdapterError(Exception):
    """Base class for all adapter failures."""


class SourceUnavailable(AdapterError):
    """Timeouts, connection errors, 5xx and 429 after retries."""


class CredentialError(AdapterError):
    """Missing credential, or the archive refused it (401/403)."""


class ArchiveAPIError(AdapterError):
    """The archive answered, but not in a form we can trust.

    Examples: a 4xx status, a bad body, or a changed schema.
    """


class ResultTruncated(AdapterError):
    """The answer reached the row limit. The caller should split the query."""


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------


class Response(Protocol):
    """The part of ``requests.Response`` that the client uses."""

    status_code: int
    headers: Any

    @property
    def text(self) -> str:
        """The body as text."""

    def json(self) -> Any:
        """Decode the body."""


Transport = Callable[..., Response]


def _requests_transport(method: str, url: str, **kwargs: Any) -> Response:
    resp: Response = requests.request(method, url, **kwargs)
    return resp


@dataclass
class HttpClient:
    """Rate-limited HTTP client with retries, timeouts and the MPC User-Agent.

    Every adapter request goes through this client. Tests can pass their own
    ``transport`` and ``sleep``. This lets tests replay recorded responses
    without a network.
    """

    rate_limit_per_s: float = 1.0
    timeout_s: float = 60.0
    max_retries: int = 3
    backoff_s: float = 2.0
    max_retry_after_s: float = 120.0
    user_agent: str = field(default_factory=config.user_agent)
    transport: Transport = _requests_transport
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    n_requests: int = 0
    _last: float = -1e18

    def _throttle(self) -> None:
        wait = self._last + 1.0 / self.rate_limit_per_s - self.clock()
        if wait > 0:
            self.sleep(wait)
        self._last = self.clock()

    def request_json(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        """Send one request and return the decoded JSON body.

        Raises:
            SourceUnavailable: on timeouts, connection errors, 5xx or 429 after retries.
            CredentialError: on 401 or 403.
            ArchiveAPIError: on other 4xx or a body that is not JSON.
        """
        hdrs = {"Accept": "application/json", **(headers or {})}
        resp = self._send(method, url, params, json_body, hdrs)
        try:
            return resp.json()
        except ValueError as exc:
            raise ArchiveAPIError(f"{url} returned a body that is not JSON") from exc

    def request_text(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        """Send one request and return the body as text. Use this for VOTable/XML services.

        Raises the same errors as :meth:`request_json`.
        """
        return self._send(method, url, params, None, dict(headers or {})).text

    def _send(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None,
        json_body: Any,
        headers: dict[str, str],
    ) -> Response:
        hdrs = {"User-Agent": self.user_agent, **headers}
        last_problem = ""
        for attempt in range(self.max_retries + 1):
            self._throttle()
            self.n_requests += 1
            try:
                resp = self.transport(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers=hdrs,
                    timeout=self.timeout_s,
                )
            except (
                requests.Timeout,
                requests.ConnectionError,
                TimeoutError,
                ConnectionError,
            ) as exc:
                last_problem = f"{type(exc).__name__}"
                self.sleep(self.backoff_s * 2**attempt)
                continue
            code = resp.status_code
            if code in (401, 403):
                raise CredentialError(f"{url} answered HTTP {code}")
            if code == 429 or code >= 500:
                last_problem = f"HTTP {code}"
                retry_after = _retry_after(resp.headers)
                delay = (
                    retry_after
                    if retry_after is not None
                    else self.backoff_s * 2**attempt
                )
                self.sleep(min(delay, self.max_retry_after_s))
                continue
            if code >= 400:
                raise ArchiveAPIError(f"{url} answered HTTP {code}: {resp.text[:200]}")
            return resp
        raise SourceUnavailable(
            f"{url}: {last_problem} after {self.max_retries + 1} attempts"
        )


def _retry_after(headers: Any) -> float | None:
    try:
        value = headers.get("Retry-After") if headers is not None else None
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# Adapter base
# --------------------------------------------------------------------------


class ArchiveAdapter(ABC):
    """Base class for one archive. Subclasses set the class attributes and write two methods."""

    name: ClassVar[str]
    obscodes: ClassVar[frozenset[str]]

    time_scale: ClassVar[str]
    time_convention: ClassVar[str]
    footprint_precision: ClassVar[str]

    rate_limit_per_s: ClassVar[float] = 1.0
    max_concurrency: ClassVar[int] = 1
    max_rows_per_query: ClassVar[int] = 10_000
    max_window_days: ClassVar[float] = 1.0
    max_region_deg: ClassVar[float] = 3.0
    max_exptime_s: ClassVar[float] = 3600.0

    requires_credential: ClassVar[bool] = False
    allowed_hosts: ClassVar[frozenset[str]] = frozenset()

    def __init__(
        self, http: HttpClient | None = None, credential: str | None = None
    ) -> None:
        """Create the adapter with its own rate-limited client."""
        self.http = http or HttpClient(rate_limit_per_s=self.rate_limit_per_s)
        self._credential = credential

    @property
    def timeout(self) -> float:
        """Per-request timeout in seconds."""
        return self.http.timeout_s

    def credential(self) -> str:
        """Return this adapter's credential, or raise CredentialError."""
        token = self._credential or config.resolve_credential(self.name)
        if not token:
            raise CredentialError(f"no credential configured for {self.name}")
        return token

    @abstractmethod
    def coverage(self, obscode: str) -> Coverage:
        """Return the date range this source serves for ``obscode``."""

    @abstractmethod
    def find_exposures(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[Exposure]:
        """Return every exposure (or CCD) that meets both conditions.

        The start lies in ``window``, and the footprint overlaps ``region``.
        """

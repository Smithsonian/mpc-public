"""Adapter base class, shared HTTP client and the errors adapters raise.

Adapters report what an archive says. They never decide verdicts. On any
failure they raise an error. An empty list means only "the archive answered
and holds nothing here". An empty list can reject real data. So an adapter
must never return an empty list in place of an error.
"""

from __future__ import annotations

import math
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal, Protocol
from urllib.parse import urlsplit

import requests

from archcheck import config
from archcheck.models import Exposure, Footprint, SkyRegion, TimeWindow
from archcheck.timing import start_utc_mjd, utc_mjd_to_isot, utc_mjd_to_scale

__all__ = [
    "AdapterError",
    "ArchiveAPIError",
    "ArchiveAdapter",
    "CredentialError",
    "Exposure",
    "Footprint",
    "HttpClient",
    "ResultTruncated",
    "SkyRegion",
    "SourceUnavailable",
    "TimeWindow",
    "corners_to_footprint",
    "radec_box",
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

    ``allowed_hosts``: if it is set, the client refuses any URL whose host is
    not in it, before anything is sent. ``ArchiveAdapter`` sets it from the
    adapter's own ``allowed_hosts``. So a token can only go to the hosts the
    adapter names.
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
    allowed_hosts: frozenset[str] | None = None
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
            SourceUnavailable: on network errors, 5xx or 429 after retries.
            CredentialError: on 401 or 403.
            ArchiveAPIError: on other 4xx, a body that is not JSON, or a host
                that is not allowed.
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
        host = urlsplit(url).hostname
        if self.allowed_hosts is not None and host not in self.allowed_hosts:
            raise ArchiveAPIError(
                f"host {host!r} is not in the adapter's allowed_hosts"
            )
        hdrs = {"User-Agent": self.user_agent, **headers}
        last_problem = ""
        delay = 0.0  # the wait before the next attempt; never used after the last one
        for attempt in range(self.max_retries + 1):
            if attempt:
                self.sleep(min(delay, self.max_retry_after_s))
            self._throttle()
            self.n_requests += 1
            delay = self.backoff_s * 2**attempt
            try:
                resp = self.transport(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers=hdrs,
                    timeout=self.timeout_s,
                )
            except (requests.RequestException, OSError) as exc:
                # RequestException covers timeouts, connection errors and
                # broken or badly encoded downloads. OSError covers the
                # built-in TimeoutError and ConnectionError.
                last_problem = type(exc).__name__
                continue
            code = resp.status_code
            if code in (401, 403):
                raise CredentialError(f"{url} answered HTTP {code}")
            if code == 429 or code >= 500:
                last_problem = f"HTTP {code}"
                retry_after = _retry_after(resp.headers)
                if retry_after is not None:
                    delay = retry_after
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
    """Base class for one archive.

    A subclass sets the class attributes and writes two methods: ``_query``
    sends one bounded query and returns the rows of the answer, and
    ``_exposure`` turns one row into an ``Exposure``. The public
    ``find_exposures`` does the steps that every adapter shares:

    1. It refuses an obscode that the adapter does not serve.
    2. It calls ``_query``.
    3. It raises ``ResultTruncated`` if the answer reached the row limit. This
       comes before any row is read, so a full answer is always split.
    4. It calls ``_exposure`` for every row.
    5. If the archive cannot apply the time window itself
       (``server_applies_window = False``), it keeps only the exposures that
       start in the window. This applies the window. It is not a filter for
       the best match.

    A detection source (``lookup = "id"``) is asked differently. The
    submitter quotes an ID for each detection (ADES ``obsSubID``), and the
    adapter looks up those IDs with ``_query_ids``. It returns one Exposure for
    each detection found, with ``source_id`` set. The query is bounded by the
    list of IDs, so no time window is applied: a detection at the wrong time
    must still be returned, so that the core can report the mismatch.
    """

    name: ClassVar[str]
    obscodes: ClassVar[frozenset[str]]

    # How the archive writes exposure times. ``exposure()`` copies these into
    # every Exposure, so the declaration and the data always agree.
    time_scale: ClassVar[Literal["UTC", "TAI", "TT"]]
    time_convention: ClassVar[Literal["START", "MID"]]
    time_format: ClassVar[Literal["isot", "mjd"]] = "isot"

    rate_limit_per_s: ClassVar[float] = 1.0
    max_rows_per_query: ClassVar[int] = 10_000
    max_window_days: ClassVar[float] = 1.0
    max_region_deg: ClassVar[float] = 3.0
    max_exptime_s: ClassVar[float] = 3600.0

    server_applies_window: ClassVar[bool] = True
    # Extra time allowed on each side of the window when the adapter applies it.
    window_slack_s: ClassVar[float] = 0.0

    # Hosts the adapter may contact. The HTTP client refuses every other host.
    allowed_hosts: ClassVar[frozenset[str]] = frozenset()

    # "region": search by time window and sky region (most archives).
    # "id": look up detections by the IDs that submitters quote.
    lookup: ClassVar[Literal["region", "id"]] = "region"
    # The name of the credential to read. Empty means the adapter's own name.
    credential_name: ClassVar[str] = ""

    def __init__(
        self, http: HttpClient | None = None, credential: str | None = None
    ) -> None:
        """Create the adapter with its own rate-limited client."""
        self.http = http or HttpClient(rate_limit_per_s=self.rate_limit_per_s)
        self.http.allowed_hosts = self.allowed_hosts
        self._credential = credential

    def credential(self) -> str:
        """Return this adapter's credential, or raise CredentialError."""
        key = self.credential_name or self.name
        token = self._credential or config.resolve_credential(key)
        if not token:
            raise CredentialError(f"no credential configured for {key}")
        return token

    def find_exposures(
        self,
        obscode: str,
        window: TimeWindow,
        region: SkyRegion,
        ids: Sequence[str] = (),
    ) -> list[Exposure]:
        """Return every exposure (or CCD) that meets both conditions.

        The start lies in ``window``, and the footprint may overlap ``region``.
        For a detection source (``lookup = "id"``), return instead every
        detection whose ID is in ``ids``.
        """
        if obscode not in self.obscodes:
            raise ValueError(f"{self.name} does not serve {obscode}")
        if self.lookup == "id":
            if len(ids) >= self.max_rows_per_query:
                raise ValueError(f"{len(ids)} IDs is more than one query may hold")
            rows = self._query_ids(obscode, ids) if ids else []
        else:
            rows = self._query(obscode, window, region)
        if len(rows) >= self.max_rows_per_query:
            raise ResultTruncated(
                f"{len(rows)} rows reached the limit of {self.max_rows_per_query}"
            )
        exposures = [self._exposure(row, obscode, region) for row in rows]
        if self.server_applies_window or self.lookup == "id":
            return exposures
        return self._starting_in(exposures, window)

    @abstractmethod
    def _query(self, obscode: str, window: TimeWindow, region: SkyRegion) -> list[Any]:
        """Send one bounded query and return every row of the answer."""

    def _query_ids(self, obscode: str, ids: Sequence[str]) -> list[Any]:
        """Detection sources only: return the rows for these IDs."""
        raise NotImplementedError(f"{self.name} does not look up IDs")

    @abstractmethod
    def _exposure(self, row: Any, obscode: str, region: SkyRegion) -> Exposure:
        """Turn one row into an Exposure. Raise ArchiveAPIError if it cannot be read."""

    def exposure(self, **fields: Any) -> Exposure:
        """Build an Exposure with this adapter's name and time conventions."""
        return Exposure(
            archive=self.name,
            time_scale=self.time_scale,
            time_convention=self.time_convention,
            time_format=self.time_format,
            **fields,
        )

    def window_in_native_scale(self, window: TimeWindow) -> tuple[float, float]:
        """Return the window's ends as MJDs in the archive's own time scale."""
        return (
            utc_mjd_to_scale(window.start_mjd, self.time_scale),
            utc_mjd_to_scale(window.end_mjd, self.time_scale),
        )

    @staticmethod
    def utc_isot(mjd_utc: float) -> str:
        """Write an MJD(UTC) as an ISO string, for archives that take ISO times."""
        return utc_mjd_to_isot(mjd_utc)

    def _starting_in(
        self, exposures: list[Exposure], window: TimeWindow
    ) -> list[Exposure]:
        try:
            starts = start_utc_mjd(exposures)
        except ValueError as exc:
            raise ArchiveAPIError(
                f"{self.name}: an exposure time is unreadable"
            ) from exc
        slack = self.window_slack_s / 86400.0
        lo, hi = window.start_mjd - slack, window.end_mjd + slack
        return [e for e, t in zip(exposures, starts, strict=True) if lo <= t <= hi]


# --------------------------------------------------------------------------
# Query helpers
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class RaDecBox:
    """A box in RA and Dec that contains a circle on the sky.

    ``ra_ranges`` holds one (low, high) range, or two ranges when the box
    crosses RA 0/360. It is empty near a pole, where every RA is included.
    """

    dec_lo: float
    dec_hi: float
    ra_ranges: tuple[tuple[float, float], ...]

    def adql(self, ra: str, dec: str) -> list[str]:
        """Return ADQL conditions for this box, on the columns named ``ra`` and ``dec``."""
        where = [f"{dec} BETWEEN {self.dec_lo!r} AND {self.dec_hi!r}"]
        ranges = [f"{ra} BETWEEN {lo!r} AND {hi!r}" for lo, hi in self.ra_ranges]
        if len(ranges) == 1:
            where.append(ranges[0])
        elif ranges:
            where.append("(" + " OR ".join(ranges) + ")")
        else:
            where.append(f"{ra} IS NOT NULL")
        return where


def radec_box(region: SkyRegion, reach_deg: float) -> RaDecBox:
    """Return the RA/Dec box around ``region``, made larger by ``reach_deg``.

    Use the reach for the distance from a row's position (for example a CCD
    centre) to the farthest point of its footprint.
    """
    radius = region.radius_deg + reach_deg
    dec_lo = max(-90.0, region.dec_deg - radius)
    dec_hi = min(90.0, region.dec_deg + radius)
    widest = max(abs(dec_lo), abs(dec_hi))
    if widest >= 89.0:
        return RaDecBox(dec_lo, dec_hi, ())
    half = radius / math.cos(math.radians(widest))
    if half >= 180.0:
        return RaDecBox(dec_lo, dec_hi, ())
    lo, hi = region.ra_deg - half, region.ra_deg + half
    if lo < 0.0:
        return RaDecBox(dec_lo, dec_hi, ((lo + 360.0, 360.0), (0.0, hi)))
    if hi > 360.0:
        return RaDecBox(dec_lo, dec_hi, ((lo, 360.0), (0.0, hi - 360.0)))
    return RaDecBox(dec_lo, dec_hi, ((lo, hi),))


def corners_to_footprint(values: Sequence[float]) -> Footprint:
    """Turn ra1, dec1, ra2, dec2, ... (in degrees, in order) into a polygon footprint."""
    if len(values) < 6 or len(values) % 2:
        raise ArchiveAPIError(
            f"an outline needs 3 or more corners, got {len(values)} numbers"
        )
    vertices = tuple(
        (float(values[i]) % 360.0, float(values[i + 1]))
        for i in range(0, len(values), 2)
    )
    return Footprint(kind="polygon", vertices=vertices)

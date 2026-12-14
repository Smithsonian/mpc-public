"""Adapter base class, shared HTTP client and the errors adapters raise.

Adapters report what an archive says. They never decide verdicts. On any
failure they raise an error. An empty list means only "the archive answered
and holds nothing here". An empty list can reject real data. So an adapter
must never return an empty list in place of an error.
"""

from __future__ import annotations

import math
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal, Protocol
from urllib.parse import urljoin, urlsplit

import requests

from archcheck import config
from archcheck.models import (
    Coverage,
    Detection,
    Exposure,
    Footprint,
    Route,
    SkyRegion,
    TimeWindow,
)
from archcheck.timing import (
    parse_utc_formatted,
    start_utc_mjd,
    utc_mjd_to_isot,
)

__all__ = [
    "AdapterError",
    "ArchiveAPIError",
    "ArchiveAdapter",
    "Coverage",
    "CredentialError",
    "Detection",
    "Exposure",
    "Footprint",
    "HttpClient",
    "ResultTruncated",
    "SkyRegion",
    "SourceUnavailable",
    "TimeWindow",
    "corners_to_footprint",
    "radec_box",
    "unique_exposures",
]


# More than TT - UTC (69.184 s since 2017), the largest difference between the
# time scales an archive may use and UTC, with room for future leap seconds.
NATIVE_TIME_LEAD_S = 120.0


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

    def iter_content(self, chunk_size: int) -> Iterator[bytes]:
        """Read the body in bounded chunks."""

    def close(self) -> None:
        """Release the connection, even if the body was not read."""


Transport = Callable[..., Response]


class _RangeSession(requests.Session):
    """Leave redirects entirely to HttpClient for streamed requests."""

    def get_redirect_target(self, resp: requests.Response) -> None:
        # Even with allow_redirects=False, requests reads the redirect body
        # to prepare Response.next. That body could be a whole image.
        return None


def _requests_transport(method: str, url: str, **kwargs: Any) -> Response:
    # Redirects are followed by HttpClient, which checks each new host.
    if kwargs.get("stream"):
        with _RangeSession() as session:
            return session.request(method, url, allow_redirects=False, **kwargs)
    resp: Response = requests.request(method, url, allow_redirects=False, **kwargs)
    return resp


MAX_REDIRECTS = 5
MAX_RANGE_BYTES = 1024 * 1024


@dataclass
class _ByteRange:
    """A single byte range. Keep the data only after a complete read."""

    start: int
    size: int
    data: bytes = b""

    @property
    def interval(self) -> str:
        return f"{self.start}-{self.start + self.size - 1}"

    def read(self, resp: Response) -> None:
        if resp.status_code != 206:
            raise ArchiveAPIError(
                f"expected HTTP 206 for a range, got {resp.status_code}"
            )
        value = resp.headers.get("Content-Range", "")
        match = re.fullmatch(
            rf"bytes {self.interval}/([0-9]{{1,20}})", value, re.IGNORECASE
        )
        if not match or int(match[1]) < self.start + self.size:
            raise ArchiveAPIError(f"invalid Content-Range for bytes {self.interval}")
        if resp.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise ArchiveAPIError("expected an uncompressed byte range")
        length = resp.headers.get("Content-Length")
        if length is not None and length != str(self.size):
            raise ArchiveAPIError("wrong Content-Length for the byte range")
        body = bytearray()
        for chunk in resp.iter_content(chunk_size=min(65536, self.size + 1)):
            if len(body) + len(chunk) > self.size:
                raise ArchiveAPIError("byte range is longer than requested")
            body.extend(chunk)
        if len(body) != self.size:
            raise ArchiveAPIError("byte range is shorter than requested")
        self.data = bytes(body)


@dataclass
class HttpClient:
    """Rate-limited HTTP client with retries, timeouts and the MPC User-Agent.

    Every adapter request goes through this client. Tests can pass their own
    ``transport`` and ``sleep``. This lets tests replay recorded responses
    without a network.

    ``allowed_hosts``: if it is set, the client refuses any URL whose host is
    not in it, before anything is sent. ``ArchiveAdapter`` sets it from the
    adapter's own ``allowed_hosts``. The client follows redirects itself, and
    checks the host of every new URL in the same way. So a token can only go
    to the hosts the adapter names.

    A token is never sent over plain http. A redirect to another host does not
    carry the token, and a redirect from https to http is refused.
    """

    rate_limit_per_s: float = 1.0
    timeout_s: float = 60.0
    max_retries: int = 3
    # Sending a slow query again at once rarely helps, so a timeout is
    # retried fewer times than an error.
    max_timeout_retries: int = 1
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

    def request_range(self, url: str, start: int, size: int) -> bytes:
        """Read exactly ``size`` bytes at the zero-based offset ``start``, up to 1 MiB.

        A server may ignore Range and return the whole file. Check the status
        and headers before reading any bytes. Refuse a wrong or partial answer.
        """
        if type(start) is not int or start < 0:
            raise ValueError("start must be a non-negative integer")
        if type(size) is not int or not 1 <= size <= MAX_RANGE_BYTES:
            raise ValueError(f"size must be an integer from 1 to {MAX_RANGE_BYTES}")
        part = _ByteRange(start, size)
        headers = {"Range": f"bytes={part.interval}", "Accept-Encoding": "identity"}
        self._send("GET", url, None, None, headers, part)
        return part.data

    def _send(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None,
        json_body: Any,
        headers: dict[str, str],
        part: _ByteRange | None = None,
    ) -> Response:
        """Send a request and follow up to ``MAX_REDIRECTS`` redirects."""
        for _ in range(MAX_REDIRECTS + 1):
            resp = self._send_once(method, url, params, json_body, headers, part)
            code = resp.status_code
            if not 300 <= code < 400:
                return resp
            location = (
                resp.headers.get("Location") if resp.headers is not None else None
            )
            if not location:
                raise ArchiveAPIError(f"{url} answered HTTP {code} without a Location")
            # The new URL is complete, so the query parameters are not sent
            # again. Only 307 and 308 keep the method and the body.
            new_url = urljoin(url, location)
            if urlsplit(url).scheme == "https" and urlsplit(new_url).scheme != "https":
                # The headers may hold a token. Never send it unencrypted.
                raise ArchiveAPIError(f"{url} redirected from https to {new_url}")
            if urlsplit(new_url).hostname != urlsplit(url).hostname:
                headers = {k: v for k, v in headers.items() if not _is_secret(k)}
            url = new_url
            params = None
            if code not in (307, 308):
                method, json_body = "GET", None
        raise ArchiveAPIError(f"more than {MAX_REDIRECTS} redirects, last to {url}")

    def _send_once(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None,
        json_body: Any,
        headers: dict[str, str],
        part: _ByteRange | None,
    ) -> Response:
        parts = urlsplit(url)
        secret_names = [*headers, *(params or {})]
        if parts.scheme != "https" and any(_is_secret(k) for k in secret_names):
            raise ArchiveAPIError(
                f"refusing to send a token over {parts.scheme}: {url}"
            )
        host = parts.hostname
        if self.allowed_hosts is not None and host not in self.allowed_hosts:
            raise ArchiveAPIError(
                f"host {host!r} is not in the adapter's allowed_hosts"
            )
        hdrs = {"User-Agent": self.user_agent, **headers}
        last_problem = ""
        timeouts = 0
        attempts = 0
        delay = 0.0  # the wait before the next attempt; never used after the last one
        for attempt in range(self.max_retries + 1):
            attempts = attempt + 1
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
                    stream=part is not None,
                )
                if part is not None:
                    try:
                        if resp.status_code < 300:
                            part.read(resp)
                    finally:
                        resp.close()
            except (requests.RequestException, OSError) as exc:
                # RequestException covers timeouts, connection errors and
                # broken or badly encoded downloads. OSError covers the
                # built-in TimeoutError and ConnectionError.
                last_problem = type(exc).__name__
                if isinstance(exc, (requests.Timeout, TimeoutError)):
                    timeouts += 1
                    if timeouts > self.max_timeout_retries:
                        break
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
                if part is not None:
                    raise ArchiveAPIError(f"byte range request answered HTTP {code}")
                raise ArchiveAPIError(f"{url} answered HTTP {code}: {resp.text[:200]}")
            asked_range = any(k.lower() == "range" for k in headers)
            if code < 300 and code != 200 and not (code == 206 and asked_range):
                # For example 206 (partial content) or 204 (no content). A
                # partial answer looks complete, and missing rows reject data.
                raise ArchiveAPIError(
                    f"{url} answered HTTP {code}, not 200, so the answer may be incomplete"
                )
            return resp
        raise SourceUnavailable(f"{url}: {last_problem} after {attempts} attempts")


def _is_secret(header: str) -> bool:
    """True for a header or query parameter that may hold a token or a password."""
    name = header.lower()
    return name in ("authorization", "proxy-authorization", "cookie") or any(
        word in name for word in ("token", "key", "secret")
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
    2. It calls ``_query`` with a window that ends later than the planned one
       (see ``query_window``). The adapter sends this window to the archive
       as it is, in the archive's own time column, and never converts it.
    3. It raises ``ResultTruncated`` if the answer reached the row limit. This
       comes before any row is read, so a full answer is always split.
    4. It calls ``_exposure`` for every row.
    5. It keeps only the exposures whose UTC start lies in the planned window.
       This applies the window exactly, after the core has converted the
       times. It is not a filter for the best match.

    ``route`` says how the archive answers, and so which records each
    Exposure must carry. ``find_exposures`` checks this for every row, and
    refuses the answer if a row breaks it:

    * "exposure_search": ``Coverage`` of kind "area" (a footprint), and no
      ``Detection``.
    * "position_lookup": ``Coverage`` of kind "point" at the queried
      position, and no ``Detection``. The archive only says that the image
      holds that position.
    * "detection_id": ``Coverage`` of kind "point" at the detection, and a
      ``Detection``. The submitter quotes an ID for each detection (ADES
      ``obsSubID``), and the adapter looks up those IDs with ``_query_ids``.
      The query is bounded by the list of IDs, so no time window is
      applied: a detection at the wrong time must still be returned, so
      that the core can report the mismatch.
    """

    name: ClassVar[str]
    obscodes: ClassVar[frozenset[str]]

    # How the archive writes exposure times. ``exposure()`` copies these into
    # every Exposure, so the declaration and the data always agree.
    time_scale: ClassVar[Literal["UTC", "TAI", "TT", "TDB"]]
    time_convention: ClassVar[Literal["START", "MID"]]
    time_format: ClassVar[Literal["isot", "mjd", "jd"]] = "isot"
    # For time_format "jd": the Julian date at which the archive's times are
    # zero (the FITS JDREF). A per-exposure light-time correction, if the
    # archive added one, is passed to exposure() as light_time_s.
    time_zero_jd: ClassVar[float] = 0.0

    rate_limit_per_s: ClassVar[float] = 1.0
    # Seconds to wait for one answer. Set it longer for a slow archive.
    timeout_s: ClassVar[float] = 60.0
    max_rows_per_query: ClassVar[int] = 10_000
    # The longest window sent to the archive, including the later end that
    # ``query_window`` adds.
    max_window_days: ClassVar[float] = 1.0
    max_region_deg: ClassVar[float] = 3.0
    max_exptime_s: ClassVar[float] = 3600.0

    # A search index may confirm a match yet be incomplete for some releases.
    can_reject: ClassVar[bool] = True
    # Extra time allowed on each side of the planned window in step 5.
    window_slack_s: ClassVar[float] = 0.0

    # Hosts the adapter may contact. The HTTP client refuses every other host.
    allowed_hosts: ClassVar[frozenset[str]] = frozenset()

    # How the archive answers (see the class docstring and models.Route).
    route: ClassVar[Route] = "exposure_search"
    # The name of the credential to read. Empty means the adapter's own name.
    credential_name: ClassVar[str] = ""

    def __init__(
        self, http: HttpClient | None = None, credential: str | None = None
    ) -> None:
        """Create the adapter with its own rate-limited client."""
        if self.planned_window_days() <= 0:
            raise ValueError(
                f"{self.name}: max_window_days must be longer than the time"
                " added to the end of each query window (query_lead_days)"
            )
        self.http = http or HttpClient(
            rate_limit_per_s=self.rate_limit_per_s, timeout_s=self.timeout_s
        )
        if self.http.allowed_hosts not in (None, self.allowed_hosts):
            # The client checks one set of hosts. Two adapters with different
            # hosts would overwrite each other's set.
            raise ValueError(
                f"{self.name}: this HttpClient already belongs to an adapter"
                " with other allowed_hosts. Give each adapter its own client."
            )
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
        For a detection source (``route = "detection_id"``), return instead
        every detection whose ID is in ``ids``.
        """
        if obscode not in self.obscodes:
            raise ValueError(f"{self.name} does not serve {obscode}")
        if self.route == "detection_id":
            if len(ids) >= self.max_rows_per_query:
                raise ValueError(f"{len(ids)} IDs is more than one query may hold")
            rows = self._query_ids(obscode, ids) if ids else []
        else:
            rows = self._query(obscode, self.query_window(window), region)
        if len(rows) >= self.max_rows_per_query:
            raise ResultTruncated(
                f"{len(rows)} rows reached the limit of {self.max_rows_per_query}"
            )
        try:
            exposures = [self._exposure(row, obscode, region) for row in rows]
        except ValueError as exc:  # for example a footprint that is refused
            raise ArchiveAPIError(f"{self.name}: a row cannot be used: {exc}") from exc
        # Check the rows against each other before the window removes any.
        exposures = unique_exposures(exposures)
        for e in exposures:
            self._check_route(e)
        if self.route == "detection_id":
            return exposures
        return self._starting_in(exposures, window)

    def query_window(self, window: TimeWindow) -> TimeWindow:
        """The window to send to the archive: the planned UTC window, ended later.

        The planned window is in MJD(UTC) and is on exposure start. The archive
        may compare it with a column in another time scale, or with mid-times.
        Such a value is never earlier than the UTC start, and is at most
        ``NATIVE_TIME_LEAD_S`` (more than TT - UTC) plus half the longest
        exposure (for mid-times) later. So the archive is asked for every
        exposure that starts in the planned window. Step 5 of
        ``find_exposures`` then removes the extra rows.
        """
        return TimeWindow(
            start_mjd=window.start_mjd, end_mjd=window.end_mjd + self.query_lead_days()
        )

    @classmethod
    def query_lead_days(cls) -> float:
        """How much later the window sent to the archive ends (``query_window``)."""
        lead_s = NATIVE_TIME_LEAD_S
        if cls.time_convention == "MID":
            lead_s += cls.max_exptime_s / 2.0
        return lead_s / 86400.0

    @classmethod
    def planned_window_days(cls) -> float:
        """The longest planned window, so that the window sent fits ``max_window_days``."""
        return cls.max_window_days - cls.query_lead_days()

    @abstractmethod
    def _query(self, obscode: str, window: TimeWindow, region: SkyRegion) -> list[Any]:
        """Send one bounded query and return every row of the answer."""

    def _query_ids(self, obscode: str, ids: Sequence[str]) -> list[Any]:
        """Detection sources only: return the rows for these IDs."""
        raise NotImplementedError(f"{self.name} does not look up IDs")

    @abstractmethod
    def _exposure(self, row: Any, obscode: str, region: SkyRegion) -> Exposure:
        """Turn one row into an Exposure. Raise ArchiveAPIError if it cannot be read."""

    def _check_route(self, e: Exposure) -> None:
        """Refuse an Exposure whose records do not fit the adapter's route."""
        kind = "point" if self.route != "exposure_search" else "area"
        # An exposure search may hold an exposure whose coverage is unknown.
        kinds = {kind, "unknown"} if kind == "area" else {kind}
        wants_detection = self.route == "detection_id"
        if e.coverage.kind not in kinds or (e.detection is not None) != wants_detection:
            raise ArchiveAPIError(
                f"{self.name}: a {self.route} answer needs {kind} coverage"
                f" {'and' if wants_detection else 'and no'} detection"
            )

    @staticmethod
    def area(
        footprint: Footprint, level: Literal["field", "detector"] = "field"
    ) -> Coverage:
        """Coverage for an exposure search: the area that the exposure covers."""
        return Coverage(kind="area", footprint=footprint, level=level)

    @staticmethod
    def point(
        ra_deg: float, dec_deg: float, level: Literal["field", "detector"] = "field"
    ) -> Coverage:
        """Coverage for a position lookup or a detection: one confirmed position."""
        return Coverage(kind="point", position=(ra_deg, dec_deg), level=level)

    @staticmethod
    def unknown(level: Literal["field", "detector"] = "field") -> Coverage:
        """Coverage for an exposure that the archive holds but cannot place (rule 18)."""
        return Coverage(kind="unknown", level=level)

    def exposure(self, **fields: Any) -> Exposure:
        """Build an Exposure with this adapter's name and time conventions."""
        return Exposure(
            archive=self.name,
            time_scale=self.time_scale,
            time_convention=self.time_convention,
            time_format=self.time_format,
            time_zero_jd=self.time_zero_jd,
            **fields,
        )

    def check_start(
        self, exposure: Exposure, stated_utc: str, fmt: str, tolerance_s: float
    ) -> None:
        """Check an exposure's start against a UTC time the archive states elsewhere.

        For example, a file name that contains the start time. A server that
        returns the wrong file can then be caught. Raise ArchiveAPIError if
        the start, after the core's own conversion, differs by more than
        ``tolerance_s``, or if either time cannot be read.
        """
        try:
            stated = parse_utc_formatted(stated_utc, fmt)
            (start,) = start_utc_mjd([exposure])
        except ValueError as exc:
            raise ArchiveAPIError(
                f"{self.name}: cannot compare the start of {exposure.exposure_id}"
            ) from exc
        if not abs(start - stated) * 86400.0 <= tolerance_s:
            raise ArchiveAPIError(
                f"{self.name}: {exposure.exposure_id} starts more than"
                f" {tolerance_s} s from the time the archive states ({stated_utc})"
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


def unique_exposures(exposures: list[Exposure]) -> list[Exposure]:
    """Drop repeats of the same (exposure_id, ccd, source_id).

    Repeats are expected, for example from overlapping time pieces. The
    executor uses this to combine the answers to split queries, and
    ``find_exposures`` uses it on each answer before the time window is
    applied, so that the window cannot hide a disagreeing row. A repeat
    must agree with the first row on everything that a decision uses: the
    time, the exposure time, the coverage and the detection. If it does not, raise
    ArchiveAPIError, because keeping either row would make the decision
    depend on the order of the rows.
    """
    seen: dict[tuple[str, str | None, str | None], Exposure] = {}
    for e in exposures:
        # A detection source gives many detections on one exposure and CCD.
        # Each has its own source_id, so each is kept.
        key = (e.exposure_id, e.ccd, e.source_id)
        first = seen.setdefault(key, e)
        if first is not e and _decides(first) != _decides(e):
            raise ArchiveAPIError(
                f"{e.archive} {e.exposure_id} (CCD {e.ccd}): two rows for the"
                " same exposure disagree on its time, exposure time or coverage"
            )
    return list(seen.values())


def _decides(e: Exposure) -> dict[str, object]:
    """The fields of an exposure that can change a decision."""
    return e.model_dump(exclude={"extra"})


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
    try:
        vertices = tuple(
            (float(values[i]) % 360.0, float(values[i + 1]))
            for i in range(0, len(values), 2)
        )
        return Footprint(kind="polygon", vertices=vertices)
    except (TypeError, ValueError) as exc:  # None, text, or NaN corners
        raise ArchiveAPIError(f"unusable outline {list(values)}: {exc}") from exc

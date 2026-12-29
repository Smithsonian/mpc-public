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
from urllib.parse import urljoin, urlsplit

import requests

from archcheck import config
from archcheck.models import Exposure, Footprint, SkyRegion, TimeWindow
from archcheck.timing import start_utc_mjd, utc_mjd_to_isot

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

    @property
    def content(self) -> bytes:
        """The body as bytes."""

    def json(self) -> Any:
        """Decode the body."""

    def close(self) -> None:
        """Release the connection, even if the body was not read."""


Transport = Callable[..., Response]


class _NoRedirectBodySession(requests.Session):
    """Leave redirects entirely to HttpClient."""

    def get_redirect_target(self, resp: requests.Response) -> None:
        # Even with allow_redirects=False, requests reads the redirect body
        # to prepare Response.next. That body could be a whole image.
        return None


def _requests_transport(method: str, url: str, **kwargs: Any) -> Response:
    # Redirects are followed by HttpClient, which checks each new host.
    # HttpClient always asks for a streamed answer, so that it reads the body
    # itself and can stop a download that takes too long in total.
    with _NoRedirectBodySession() as session:
        return session.request(method, url, allow_redirects=False, **kwargs)


class DownloadTooSlow(TimeoutError):
    """One attempt took longer than ``HttpClient.max_download_s`` in total."""


def _read_body(
    resp: Response,
    deadline: float,
    clock: Callable[[], float],
    url: str,
    max_bytes: int,
) -> None:
    """Read a streamed ``requests`` body completely, but stop at ``deadline``.

    ``requests`` applies its timeout to each wait for data, not to the whole
    download, so a server that keeps sending a few bytes never times out.
    After this, ``resp.text``, ``resp.content`` and ``resp.json()`` work as
    usual. Test fakes, which hold their body already, are left alone.
    """
    if not isinstance(resp, requests.Response):
        return
    # requests keeps the body in _content, which is False until it is read.
    # The type stubs say bytes | None, hence the ignore.
    if resp._content is not False:  # type: ignore[comparison-overlap]
        return
    if 300 <= resp.status_code < 400:
        return  # a redirect's body is never read: it could be a whole image
    body = bytearray()
    for chunk in resp.iter_content(chunk_size=65536):
        body.extend(chunk)
        if len(body) > max_bytes:
            raise ArchiveAPIError(f"{url}: answer is longer than {max_bytes} bytes")
        if clock() > deadline:
            raise DownloadTooSlow(f"{url}: download not finished in time")
    resp._content = bytes(body)


MAX_REDIRECTS = 5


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
    # timeout_s bounds each wait for the server (to connect, or for the next
    # bytes). max_download_s bounds one whole attempt, from sending the
    # request to the last byte of the body: a server that keeps sending a
    # trickle of bytes never trips timeout_s. Going over it counts as a
    # timeout.
    timeout_s: float = 60.0
    max_download_s: float = 300.0
    # No answer may be longer than this. A whole DECam CCD image is about
    # 5 MB; a whole DECam exposure (300 MB) is refused.
    max_body_bytes: int = 64 * 1024 * 1024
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

    def request_bytes(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> bytes:
        """GET a binary file, such as one FITS extension, and return its bytes.

        The answer may be at most ``max_body_bytes`` long. Raises the same
        errors as :meth:`request_json`.
        """
        return self._send("GET", url, params, None, dict(headers or {})).content

    def _send(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None,
        json_body: Any,
        headers: dict[str, str],
    ) -> Response:
        """Send a request and follow up to ``MAX_REDIRECTS`` redirects."""
        for _ in range(MAX_REDIRECTS + 1):
            resp = self._send_once(method, url, params, json_body, headers)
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
            deadline = self.clock() + self.max_download_s
            try:
                resp = self.transport(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers=hdrs,
                    timeout=self.timeout_s,
                    stream=True,
                )
                try:
                    _read_body(resp, deadline, self.clock, url, self.max_body_bytes)
                finally:
                    # The body has been read, or is not wanted.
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
    """

    name: ClassVar[str]
    obscodes: ClassVar[frozenset[str]]

    # How the archive writes exposure times. ``exposure()`` copies these into
    # every Exposure, so the declaration and the data always agree.
    time_scale: ClassVar[Literal["UTC", "TAI", "TT"]]
    time_convention: ClassVar[Literal["START", "MID"]]
    time_format: ClassVar[Literal["isot", "mjd"]] = "isot"

    rate_limit_per_s: ClassVar[float] = 1.0
    # Seconds to wait for one answer. Set it longer for a slow archive.
    timeout_s: ClassVar[float] = 60.0
    max_rows_per_query: ClassVar[int] = 10_000
    # The longest window sent to the archive, including the later end that
    # ``query_window`` adds.
    max_window_days: ClassVar[float] = 1.0
    max_region_deg: ClassVar[float] = 3.0
    max_exptime_s: ClassVar[float] = 3600.0

    # Extra time allowed on each side of the planned window in step 5.
    window_slack_s: ClassVar[float] = 0.0

    # Hosts the adapter may contact. The HTTP client refuses every other host.
    allowed_hosts: ClassVar[frozenset[str]] = frozenset()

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
        token = self._credential or config.resolve_credential(self.name)
        if not token:
            raise CredentialError(f"no credential configured for {self.name}")
        return token

    def find_exposures(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[Exposure]:
        """Return every exposure (or CCD) that meets both conditions.

        The start lies in ``window``, and the footprint may overlap ``region``.
        """
        if obscode not in self.obscodes:
            raise ValueError(f"{self.name} does not serve {obscode}")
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
        return self._starting_in(unique_exposures(exposures), window)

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
    """Drop repeats of the same (exposure_id, ccd).

    Repeats are expected, for example from overlapping time pieces. The
    executor uses this to combine the answers to split queries, and
    ``find_exposures`` uses it on each answer before the time window is
    applied, so that the window cannot hide a disagreeing row. A repeat
    must agree with the first row on everything that a decision uses: the
    time, the exposure time and the footprint. If it does not, raise
    ArchiveAPIError, because keeping either row would make the decision
    depend on the order of the rows.
    """
    seen: dict[tuple[str, str | None], Exposure] = {}
    for e in exposures:
        key = (e.exposure_id, e.ccd)
        first = seen.setdefault(key, e)
        if first is not e and _decides(first) != _decides(e):
            raise ArchiveAPIError(
                f"{e.archive} {e.exposure_id} (CCD {e.ccd}): two rows for the"
                " same exposure disagree on its time, exposure time or footprint"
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

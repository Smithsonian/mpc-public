"""Adapter base class and the errors adapters raise.

Adapters report what an archive says. They never decide verdicts. On any
failure they raise an error. An empty list means only "the archive answered
and holds nothing here". An empty list can reject real data. So an adapter
must never return an empty list in place of an error.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar, Literal, Protocol

from archcheck import config
from archcheck.models import Exposure, Footprint, SkyRegion, TimeWindow
from archcheck.timing import start_utc_mjd

__all__ = [
    "AdapterError",
    "ArchiveAPIError",
    "ArchiveAdapter",
    "CredentialError",
    "Exposure",
    "Footprint",
    "Http",
    "ResultTruncated",
    "SkyRegion",
    "SourceUnavailable",
    "TimeWindow",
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


class Http(Protocol):
    """The part of an adapter's HTTP client that the core uses.

    The executor counts the requests that each adapter sends. Each adapter
    has its own client, which may contact only the adapter's allowed hosts.
    """

    n_requests: int
    allowed_hosts: frozenset[str] | None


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

    def __init__(self, http: Http | None = None, credential: str | None = None) -> None:
        """Create the adapter with its own HTTP client.

        The shared HTTP client comes with the first real adapters. Until then
        a client must be given.
        """
        if http is None:
            raise ValueError(f"{self.name}: give the adapter an HTTP client")
        if self.planned_window_days() <= 0:
            raise ValueError(
                f"{self.name}: max_window_days must be longer than the time"
                " added to the end of each query window (query_lead_days)"
            )
        self.http = http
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

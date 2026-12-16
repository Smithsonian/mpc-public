"""Adapter for CADC's Solar System Object Image Search (SSOIS): DECam (W84), fallback only.

Archive documentation: https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/en/ssois/
Endpoint used:        GET https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/cadcbin/ssos/fixedssos.pl
                      (the fixed-position search behind the "Comparison Images" links)
Published rate limit: none published; 1 request/s, 1 at a time.

SSOIS is an index of image metadata from many archives, including DECam.
``TELINST`` gives SSOIS's instrument name for each obscode. The index
is made from the official archives and is behind them. On 2026-12-09, its
DECam data at COSMOS ended 2026-01-05. So SSOIS is a fallback. It can confirm
an observation while the official archive is unreachable. If it finds
nothing, this never counts.

Conventions (checked live on 2026-12-09, see the cassette README):

* The search takes ``pos=RA,Dec`` and ``telinst``. It returns every image from
  that instrument that contains the position, for all dates. It ignores
  ``epoch1``/``epoch2``. The base class applies the time window, as it does
  for every adapter. This is the window limit, not filtering of matches. The answer is bounded by
  position, instrument and ``max_rows_per_query``. A deep field such as
  COSMOS gives ~25,000 rows (6.8 MB).
* ``Date/Time`` is the exposure MID-time in UTC, truncated to whole seconds.
  For example, a mid-time of 07:58:24.506 is given as 07:58:24. The adapter
  declares MID / UTC, and ``time_resolution_s = 1``. So the core confirms only
  if the reported time matches every true mid-time from 07:58:24.0 to
  07:58:25.0. A confirmation can be lost. A wrong time can never be
  confirmed, and SSOIS can never cause a rejection.
* ``Exptime`` is in seconds. For DECam, ``Image`` is "<file name> <md5>" and
  ``Datalink`` points back to the NOIRLab archive.
* SSOIS is not used for CFHT MegaCam (568). Its MegaCam mid-times are up to
  2 s earlier than the raw-header mid-times, which the whole-second rule
  above does not allow for (TODO.md).
* SSOIS tests containment itself and gives no footprint. So each image is
  reported as a circle of zero radius at the queried position. This means
  "this image contains this point". ``max_region_deg`` is almost zero, so the
  executor sends one query for each reported position. The executor uses each
  answer only for the observations it was asked about (review N1). So an image
  can only confirm the position that SSOIS says it contains, and not a nearby
  position through the core's edge margin. This circle is a work-around: see
  TODO.md, "separate records for each kind of archive answer" (review D11).
  The coverage level is ``field``: SSOIS gives no sign that it tests the
  position against each CCD rather than the whole field.
* An empty answer is only the header line. A malformed request gets an empty
  body.

Because SSOIS ignores dates, its answer for one position is the same for every
night. So the adapter keeps recent answers in memory, keyed on obscode and
position: at most ``CACHE_SIZE`` answers, each for at most ``CACHE_SECONDS``.
Only successful answers are kept. This is safe for a fallback: an old answer
can only miss a newer image, which loses a confirmation but never rejects.
The core keeps no cache, because the authoritative answer can reject.

The ``userephem`` search would accept a time window. But it returned empty
bodies for every ephemeris format we tried. Its section of the documentation
no longer exists.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence
from pathlib import PurePosixPath
from typing import ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    Footprint,
    HttpClient,
    SkyRegion,
    TimeWindow,
)

FIXED_URL = "https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/cadcbin/ssos/fixedssos.pl"
TELINST = {"W84": "CTIO-4m/DECam"}
HEADER = (
    "Image",
    "Date/Time",
    "Filter",
    "Exptime",
    "Image_target",
    "Telescope/Instrument",
    "Datalink",
)
# A deep field gives about 25,000 rows (6.8 MB of text), so keep few answers.
CACHE_SIZE = 16
CACHE_SECONDS = 3600.0


class CadcSsoisAdapter(ArchiveAdapter):
    """Images that contain a position, from CADC SSOIS (derived index, fallback only)."""

    name: ClassVar[str] = "cadc_ssois"
    obscodes: ClassVar[frozenset[str]] = frozenset(TELINST)
    time_scale = "UTC"
    time_convention = "MID"

    max_rows_per_query: ClassVar[int] = 100_000
    # One position per query: only positions within 1e-6 deg (3.6 mas) share one.
    max_region_deg: ClassVar[float] = 1e-6
    max_exptime_s: ClassVar[float] = 1800.0  # the longest DECam exposures are 1600 s
    # SSOIS truncates the mid-time to whole seconds, so allow 1 s more.
    window_slack_s: ClassVar[float] = 1.0
    allowed_hosts: ClassVar[frozenset[str]] = frozenset(
        {"www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca"}
    )

    def __init__(
        self, http: HttpClient | None = None, credential: str | None = None
    ) -> None:
        """Create the adapter with an empty answer cache."""
        super().__init__(http, credential)
        # (obscode, ra, dec) -> (time stored, rows); the oldest use is first.
        self._cache: OrderedDict[
            tuple[str, float, float], tuple[float, list[dict[str, str]]]
        ] = OrderedDict()

    def find_exposures(
        self,
        obscode: str,
        window: TimeWindow,
        region: SkyRegion,
        ids: Sequence[str] = (),
    ) -> list[Exposure]:
        """As the base class, but an answer with a bad row is not kept."""
        try:
            return super().find_exposures(obscode, window, region, ids)
        except ArchiveAPIError:
            # The rows are checked after the answer is cached. Forget it, so
            # that the next call asks SSOIS again.
            self._cache.pop((obscode, region.ra_deg, region.dec_deg), None)
            raise

    def build_params(self, obscode: str, region: SkyRegion) -> dict[str, str]:
        """Return the query parameters for one position.

        This method is public so that tests can check them.
        """
        return {
            "pos": f"{region.ra_deg!r},{region.dec_deg!r}",
            "telinst": TELINST[obscode],
        }

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, str]]:
        key = (obscode, region.ra_deg, region.dec_deg)
        now = self.http.clock()
        hit = self._cache.get(key)
        if hit is not None and now - hit[0] < CACHE_SECONDS:
            self._cache.move_to_end(key)
            return list(hit[1])
        text = self.http.request_text(
            "GET", FIXED_URL, params=self.build_params(obscode, region)
        )
        rows = _parse_tsv(text)
        self._cache[key] = (now, rows)
        self._cache.move_to_end(key)
        while len(self._cache) > CACHE_SIZE:
            self._cache.popitem(last=False)
        return list(rows)

    def _exposure(
        self, row: dict[str, str], obscode: str, region: SkyRegion
    ) -> Exposure:
        if row["Telescope/Instrument"] != TELINST[obscode]:
            # The server applies the instrument filter. A row for another
            # instrument means the server has changed.
            raise ArchiveAPIError(f"SSOIS returned {row['Telescope/Instrument']!r}")
        parts = row["Image"].split()
        if not parts or not row["Date/Time"]:
            raise ArchiveAPIError(f"SSOIS row missing image or time: {row}")
        try:
            exptime = float(row["Exptime"])
        except ValueError as exc:
            raise ArchiveAPIError(f"SSOIS row has a bad Exptime: {row}") from exc
        fname = PurePosixPath(parts[0]).name
        return self.exposure(
            exposure_id=fname.split(".fits", 1)[0],
            time_native=row["Date/Time"].replace(" ", "T"),
            exptime_s=exptime,
            time_resolution_s=1.0,
            coverage_level="field",
            # A work-around for a footprint SSOIS does not give (module docstring).
            footprint=Footprint(
                kind="circle", center=(region.ra_deg, region.dec_deg), radius_deg=0.0
            ),
            extra={
                "file_name": fname,
                "md5sum": parts[1] if len(parts) > 1 else None,
                "datalink": row["Datalink"],
                "filter": row["Filter"],
                "image_target": row["Image_target"],
            },
        )


def _parse_tsv(text: str) -> list[dict[str, str]]:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise ArchiveAPIError(
            "SSOIS returned an empty body (malformed request or failure)"
        )
    header = tuple(lines[0].split("\t"))
    if header != HEADER:
        raise ArchiveAPIError(f"SSOIS header changed: {header}")
    rows = []
    for line in lines[1:]:
        cells = line.split("\t")
        if len(cells) != len(HEADER):
            raise ArchiveAPIError(f"SSOIS row has {len(cells)} fields: {line[:120]!r}")
        rows.append(dict(zip(HEADER, cells, strict=True)))
    return rows

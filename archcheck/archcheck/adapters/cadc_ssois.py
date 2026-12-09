"""Adapter for CADC's Solar System Object Image Search (SSOIS): DECam (W84), fallback only.

Archive documentation: https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/en/ssois/
Endpoint used:        GET https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/cadcbin/ssos/fixedssos.pl
                      (the fixed-position search behind the "Comparison Images" links)
Published rate limit: none published; 1 request/s, 1 at a time.

SSOIS is an index of image metadata from many archives, including DECam. The
index is made from the NOIRLab Astro Data Archive and is behind it. On
2026-12-09, its DECam data at COSMOS ended 2026-01-05. So SSOIS is a
fallback. It can confirm an observation while the official archive is
unreachable. If it finds nothing, this never counts.

Conventions (checked live on 2026-12-09, see the cassette README):

* The search takes ``pos=RA,Dec`` and ``telinst``. It returns every image from
  that instrument that contains the position, for all dates. It ignores
  ``epoch1``/``epoch2``, so this adapter applies the time window itself. This
  is the window limit, not filtering of matches. The answer is bounded by
  position, instrument and ``max_rows_per_query``. A deep field such as
  COSMOS gives ~25,000 rows (6.8 MB).
* ``Date/Time`` is the exposure MID-time in UTC, truncated to whole seconds.
  For example, a mid-time of 07:58:24.506 is given as 07:58:24. The adapter
  declares MID / UTC. Because of the truncation, a confirmation can be lost at
  the 1 s time tolerance. It can never cause a rejection.
* ``Exptime`` is in seconds. ``Image`` is "<file name> <md5>". ``Datalink``
  points back to the NOIRLab archive.
* SSOIS tests containment itself and gives no footprint. So each image is
  reported as a circle of zero radius at the queried position. This means
  "this image contains this point". The core then applies its edge margin
  around that point. For this reason, groups are kept within
  ``max_region_deg``, which is smaller than the default margin.
* An empty answer is only the header line. A malformed request gets an empty
  body.

The ``userephem`` search would accept a time window. But it returned empty
bodies for every ephemeris format we tried. Its section of the documentation
no longer exists.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import ClassVar

from astropy.time import Time

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Coverage,
    Exposure,
    ResultTruncated,
    SkyRegion,
    TimeWindow,
)
from archcheck.models import Footprint

FIXED_URL = "https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/cadcbin/ssos/fixedssos.pl"
TELINST = "CTIO-4m/DECam"
HEADER = (
    "Image",
    "Date/Time",
    "Filter",
    "Exptime",
    "Image_target",
    "Telescope/Instrument",
    "Datalink",
)
SECONDS_PER_DAY = 86_400.0


class CadcSsoisAdapter(ArchiveAdapter):
    """DECam images that contain a position, from CADC SSOIS (derived index, fallback only)."""

    name: ClassVar[str] = "cadc_ssois"
    obscodes: ClassVar[frozenset[str]] = frozenset({"W84"})

    time_scale: ClassVar[str] = "UTC"
    time_convention: ClassVar[str] = "MID"
    exptime_unit: ClassVar[str] = "s"
    footprint_precision: ClassVar[str] = "server"  # SSOIS tests containment itself

    rate_limit_per_s: ClassVar[float] = 1.0
    max_concurrency: ClassVar[int] = 1
    max_rows_per_query: ClassVar[int] = 100_000
    max_window_days: ClassVar[float] = 1.0
    # SSOIS answers for one point. Keep each group well inside the 10-arcsec
    # edge margin around that point (diameter 0.005 deg = 18 arcsec).
    max_region_deg: ClassVar[float] = 0.005
    max_exptime_s: ClassVar[float] = 1200.0

    requires_credential: ClassVar[bool] = False
    allowed_hosts: ClassVar[frozenset[str]] = frozenset(
        {"www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca"}
    )

    def coverage(self, obscode: str) -> Coverage:
        """DECam from 2012. The index is behind the archive, but if it finds nothing, this never counts."""
        return Coverage(start="2012-09-01", end=None)

    def build_params(self, region: SkyRegion) -> dict[str, str]:
        """Return the query parameters for one position.

        This method is public so that tests can check them.
        """
        return {"pos": f"{region.ra_deg!r},{region.dec_deg!r}", "telinst": TELINST}

    def find_exposures(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[Exposure]:
        """Return every DECam image that contains the region's centre and starts in ``window``."""
        if obscode not in self.obscodes:
            raise ValueError(f"{self.name} does not serve {obscode}")
        text = self.http.request_text(
            "GET", FIXED_URL, params=self.build_params(region)
        )
        rows = _parse_tsv(text)
        if len(rows) >= self.max_rows_per_query:
            raise ResultTruncated(
                f"{len(rows)} rows hit the limit of {self.max_rows_per_query}"
            )
        out = []
        for row in rows:
            exp = _exposure(self.name, row, region)
            if _start_in_window(exp, window):
                out.append(exp)
        return out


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


def _exposure(adapter: str, row: dict[str, str], region: SkyRegion) -> Exposure:
    if row["Telescope/Instrument"] != TELINST:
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
    return Exposure(
        archive=adapter,
        exposure_id=fname.split(".fits", 1)[0],
        time_native=row["Date/Time"].replace(" ", "T"),
        time_scale="UTC",
        time_convention="MID",
        exptime_s=exptime,
        footprint=Footprint(
            kind="circle", center=(region.ra_deg, region.dec_deg), radius_deg=0.0
        ),
        extra={
            "file_name": fname,
            "md5sum": parts[1] if len(parts) > 1 else None,
            "datalink": row["Datalink"],
            "filter": row["Filter"],
            "image_target": row["Image_target"],
            "time_precision_s": 1.0,
        },
    )


def _start_in_window(exposure: Exposure, window: TimeWindow) -> bool:
    """Return True if the exposure may start in ``window``.

    This allows for the truncated mid-time.
    """
    try:
        mid = float(Time(exposure.time_native, format="isot", scale="utc").mjd)
    except ValueError as exc:
        raise ArchiveAPIError(
            f"SSOIS time unreadable: {exposure.time_native!r}"
        ) from exc
    start = mid - exposure.exptime_s / 2.0 / SECONDS_PER_DAY
    slack = (
        1.0 / SECONDS_PER_DAY
    )  # mid-time is truncated to whole seconds, so widen by 1 s
    return window.start_mjd - slack <= start <= window.end_mjd + slack

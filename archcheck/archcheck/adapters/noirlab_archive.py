"""Adapter for the NOIRLab Astro Data Archive: DECam (W84), authoritative.

Archive documentation: https://astroarchive.noirlab.edu/api/docs/
Endpoint used:        POST https://astroarchive.noirlab.edu/api/adv_search/find/?rectype=file
Field docs:           https://astroarchive.noirlab.edu/api/adv_search/fadoc/
Published rate limit: none published; 1 request/s, 1 at a time.

Conventions (checked against the live archive on 2026-12-09, see the cassette README):

* For a raw single-exposure file, ``dateobs_min`` is the header DATE-OBS. For
  DECam this is the time the shutter opened, in UTC (header TIMESYS = UTC). It
  is returned with a ``Z`` suffix. The adapter declares START / UTC.
* ``dateobs_center`` is the mid-time and ``dateobs_max`` the end
  (``dateobs_min + exposure``).
* ``exposure`` is the exposure time in seconds (header EXPTIME).
* For a raw file, ``ra_center`` / ``dec_center`` are the pointing centre. The
  footprint is the DECam field as a circle of radius ``FOV_RADIUS_DEG``
  (footprint_precision = "exposure"). Footprints at CCD level, from HDU
  records, are a later step.

Two unusual server behaviours shape the query. Both were found live on
2026-12-09:

* ``dateobs_min`` can only be searched as a string. So the server refuses a
  range on it (HTTP 400, ``BADQUERY``). Instead, the query searches a range on
  ``dateobs_center``, which is a real datetime field. The window is wide
  enough to hold the mid-time of every exposure whose start lies in the
  requested window. Then the adapter leaves out rows whose start falls
  outside the requested window. This applies the window that the server
  cannot apply. It is not filtering of matches.
* A timestamp without a time zone is read as Tucson local time (UTC-7). The
  search then answers with the wrong rows or with no rows, and gives no
  warning. So every timestamp that is sent has an explicit ``Z``.

The query asks for raw object exposures in that window. The pointing must lie
within the region, made larger by the field radius. So the query returns
every exposure whose field could touch the region.
"""

from __future__ import annotations

import math
from pathlib import PurePosixPath
from typing import Any, ClassVar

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

BASE_URL = "https://astroarchive.noirlab.edu"
FIND_PATH = "/api/adv_search/find/"
FOV_RADIUS_DEG = 1.1
# Longest exposure that the mid-time search allows for. The search extends
# beyond the window by half of this length. So it cannot miss an exposure of up
# to this length whose start lies in the window. The value is larger than DECam
# needs, on purpose.
LONGEST_EXPTIME_S = 3600.0

OUTFIELDS = [
    "md5sum",
    "archive_filename",
    "instrument",
    "proc_type",
    "obs_type",
    "dateobs_min",
    "exposure",
    "ra_center",
    "dec_center",
    "release_date",
    "proposal",
    "caldat",
]


class NoirlabArchiveAdapter(ArchiveAdapter):
    """Raw DECam exposures from the NOIRLab Astro Data Archive file metadata search."""

    name: ClassVar[str] = "noirlab_archive"
    obscodes: ClassVar[frozenset[str]] = frozenset({"W84"})

    time_scale: ClassVar[str] = "UTC"
    time_convention: ClassVar[str] = "START"
    exptime_unit: ClassVar[str] = "s"
    footprint_precision: ClassVar[str] = "exposure"

    rate_limit_per_s: ClassVar[float] = 1.0
    max_concurrency: ClassVar[int] = 1
    max_rows_per_query: ClassVar[int] = 5_000
    max_window_days: ClassVar[float] = 1.0
    max_region_deg: ClassVar[float] = 6.0
    max_exptime_s: ClassVar[float] = 1200.0

    requires_credential: ClassVar[bool] = False
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"astroarchive.noirlab.edu"})

    def coverage(self, obscode: str) -> Coverage:
        """DECam science operations began September 2012."""
        return Coverage(start="2012-09-01", end=None)

    def build_query(self, window: TimeWindow, region: SkyRegion) -> dict[str, Any]:
        """Return the JSON body for one bounded search.

        This method is public so that tests can check the bounds.
        """
        # If an exposure starts in [start, end], its mid-time lies in
        # [start, end + exptime / 2].
        c0 = _utc_iso(window.start_mjd)
        c1 = _utc_iso(window.end_mjd + LONGEST_EXPTIME_S / 2.0 / 86400.0)
        reach = region.radius_deg + FOV_RADIUS_DEG
        dec_lo = max(-90.0, region.dec_deg - reach)
        dec_hi = min(90.0, region.dec_deg + reach)
        search: list[list[Any]] = [
            ["instrument", "decam"],
            ["proc_type", "raw"],
            ["obs_type", "object"],
            ["dateobs_center", c0, c1],
            ["dec_center", dec_lo, dec_hi],
        ]
        if max(abs(dec_lo), abs(dec_hi)) < 89.0:
            half_width = reach / math.cos(math.radians(max(abs(dec_lo), abs(dec_hi))))
            ra_lo, ra_hi = region.ra_deg - half_width, region.ra_deg + half_width
            if half_width < 180.0 and ra_lo >= 0.0 and ra_hi <= 360.0:
                search.append(["ra_center", ra_lo, ra_hi])
            # Ranges that wrap past RA 0/360 get no RA limit. The query is still
            # bounded by time, declination and the row limit.
        return {"outfields": OUTFIELDS, "search": search}

    def find_exposures(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[Exposure]:
        """Return every raw DECam exposure that starts in ``window`` and whose field may touch ``region``."""
        if obscode not in self.obscodes:
            raise ValueError(f"{self.name} does not serve {obscode}")
        body = self.build_query(window, region)
        params = {"rectype": "file", "limit": self.max_rows_per_query, "format": "json"}
        data = self.http.request_json(
            "POST", BASE_URL + FIND_PATH, params=params, json_body=body
        )
        rows = _rows(data)
        if len(rows) >= self.max_rows_per_query:
            raise ResultTruncated(
                f"{len(rows)} rows hit the limit of {self.max_rows_per_query}"
            )
        exposures = [self._exposure(r) for r in rows]
        return [e for e in exposures if _start_in_window(e, window)]

    def _exposure(self, row: dict[str, Any]) -> Exposure:
        start = row.get("dateobs_min")
        exptime = row.get("exposure")
        ra, dec = row.get("ra_center"), row.get("dec_center")
        fname = row.get("archive_filename") or ""
        if start is None or exptime is None or ra is None or dec is None or not fname:
            # Never drop a row without telling anyone. A dropped exposure could
            # reject real data.
            raise ArchiveAPIError(
                f"row missing time, exposure, pointing or filename: {row.get('md5sum')}"
            )
        stem = PurePosixPath(str(fname)).name.split(".fits")[0]
        return Exposure(
            archive=self.name,
            exposure_id=stem,
            time_native=_strip_utc_suffix(str(start)),
            time_scale="UTC",
            time_convention="START",
            exptime_s=float(exptime),
            footprint=Footprint(
                kind="circle", center=(float(ra), float(dec)), radius_deg=FOV_RADIUS_DEG
            ),
            extra={
                "md5sum": row.get("md5sum"),
                "archive_filename": fname,
                "release_date": row.get("release_date"),
                "proposal": row.get("proposal"),
                "caldat": row.get("caldat"),
            },
        )


def _rows(data: Any) -> list[dict[str, Any]]:
    """Check the response shape.

    The response must be a list. Its first item holds HEADER. Then there is one
    dict per row.
    """
    if (
        not isinstance(data, list)
        or not data
        or not isinstance(data[0], dict)
        or "HEADER" not in data[0]
    ):
        raise ArchiveAPIError("unexpected response shape from adv_search/find")
    header = data[0]["HEADER"]
    names = {k.split(":", 1)[-1] for k in header}
    missing = {
        "dateobs_min",
        "exposure",
        "ra_center",
        "dec_center",
        "archive_filename",
    } - names
    if missing:
        raise ArchiveAPIError(
            f"response lacks fields {sorted(missing)}; schema may have changed"
        )
    rows = []
    for raw in data[1:]:
        if not isinstance(raw, dict):
            raise ArchiveAPIError("row is not an object")
        rows.append({k.split(":", 1)[-1]: v for k, v in raw.items()})
    return rows


def _utc_iso(mjd: float) -> str:
    """Return an ISO timestamp with an explicit UTC zone.

    The archive reads a timestamp without a zone as UTC-7.
    """
    return str(Time(mjd, format="mjd", scale="utc").isot) + "Z"


def _start_in_window(exposure: Exposure, window: TimeWindow) -> bool:
    try:
        mjd = float(Time(exposure.time_native, format="isot", scale="utc").mjd)
    except ValueError as exc:
        raise ArchiveAPIError(
            f"unreadable dateobs_min {exposure.time_native!r} for {exposure.exposure_id}"
        ) from exc
    return window.start_mjd <= mjd <= window.end_mjd


def _strip_utc_suffix(value: str) -> str:
    for suffix in ("+00:00", "Z"):
        if value.endswith(suffix):
            return value[: -len(suffix)]
    return value

"""Adapter for the NOIRLab Astro Data Archive: DECam (W84), authoritative.

Archive documentation: https://astroarchive.noirlab.edu/api/docs/
Endpoint used:        POST https://astroarchive.noirlab.edu/api/adv_search/find/?rectype=file
Field docs:           https://astroarchive.noirlab.edu/api/adv_search/fadoc/
Published rate limit: none published; 1 request/s, 1 at a time.

Conventions (to be confirmed against the live archive, see HANDOFF.md):

* ``dateobs_min`` of a raw single-exposure file is the header DATE-OBS, which for
  DECam is the shutter-open time in UTC. Declared START / UTC.
* ``exposure`` is the exposure time in seconds.
* ``ra_center`` / ``dec_center`` of a raw file are the pointing centre. The
  footprint is the DECam field as a circle of radius ``FOV_RADIUS_DEG``
  (footprint_precision = "exposure"). CCD-level footprints from HDU records
  are a later step.

The query asks for raw object exposures whose start lies in the window and
whose pointing lies within the region grown by the field radius, so every
exposure whose field could touch the region is returned.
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
        """The JSON body for one bounded search (public so tests can check bounds)."""
        t0 = Time(window.start_mjd, format="mjd", scale="utc").isot
        t1 = Time(window.end_mjd, format="mjd", scale="utc").isot
        reach = region.radius_deg + FOV_RADIUS_DEG
        dec_lo = max(-90.0, region.dec_deg - reach)
        dec_hi = min(90.0, region.dec_deg + reach)
        search: list[list[Any]] = [
            ["instrument", "decam"],
            ["proc_type", "raw"],
            ["obs_type", "object"],
            ["dateobs_min", t0, t1],
            ["dec_center", dec_lo, dec_hi],
        ]
        if max(abs(dec_lo), abs(dec_hi)) < 89.0:
            half_width = reach / math.cos(math.radians(max(abs(dec_lo), abs(dec_hi))))
            ra_lo, ra_hi = region.ra_deg - half_width, region.ra_deg + half_width
            if half_width < 180.0 and ra_lo >= 0.0 and ra_hi <= 360.0:
                search.append(["ra_center", ra_lo, ra_hi])
            # Ranges that wrap RA 0/360 are left unconstrained in RA; the query is
            # still bounded by time, declination and the row limit.
        return {"outfields": OUTFIELDS, "search": search}

    def find_exposures(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[Exposure]:
        """Return every raw DECam exposure starting in ``window`` whose field may touch ``region``."""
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
        return [self._exposure(r) for r in rows]

    def _exposure(self, row: dict[str, Any]) -> Exposure:
        start = row.get("dateobs_min")
        exptime = row.get("exposure")
        ra, dec = row.get("ra_center"), row.get("dec_center")
        fname = row.get("archive_filename") or ""
        if start is None or exptime is None or ra is None or dec is None or not fname:
            # Never drop a row silently: a dropped exposure could reject real data.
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
    """Validate the response shape: a list whose first item holds HEADER, then one dict per row."""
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


def _strip_utc_suffix(value: str) -> str:
    for suffix in ("+00:00", "Z"):
        if value.endswith(suffix):
            return value[: -len(suffix)]
    return value

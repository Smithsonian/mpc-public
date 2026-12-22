"""Adapter for Hubble ACS/WFC and WFC3/UVIS exposures at MAST (250), authoritative.

PROTOTYPE. Written by Benn Johnson (HSTCheck) for the archcheck design. It is
not part of archcheck and has not been reviewed by the MPC.

Archive documentation: https://mast.stsci.edu/vo-tap/
Endpoint used:        GET https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync (TAP, ADQL, VOTable)
Table:                ivoa.obscore
Published rate limit: none published; 1 request/s, 1 at a time.

MAST (the Mikulski Archive for Space Telescopes) is the official archive of
the Hubble Space Telescope. Observatory code 250 is Hubble alone, so MAST
holds every exposure that can be reported under 250.

What the live service showed (2026-12-20; see the cassette README):

* Each calibrated exposure (``_flt`` or ``_flc`` file, calibration level 2)
  has its 9-character name as ``obs_id``, for example ``jffv42k6q``. Rows
  whose ``obs_id`` starts with ``hst_`` are Hubble Advanced Products. They
  repeat the same exposures under longer names, so the query leaves them out.
  Associations (``jffv42010``) are calibration level 3 and are left out too.
* ``t_min`` is the exposure start as an MJD. It agrees with the ``EXPSTART``
  header keyword of the ``_flc`` file to 2 ms or better. ``EXPSTART`` is UTC,
  so the adapter declares START, UTC and MJD format. ``t_exptime`` equals the
  ``EXPTIME`` keyword, in seconds.
* The same row comes back once for each file of the exposure, so the query
  uses ``SELECT DISTINCT``.
* ``s_region`` holds one ``POLYGON`` for each CCD (2 for a full ACS/WFC or
  WFC3/UVIS frame). The adapter returns the convex outline of all of them.
  The outline includes the gap between the CCDs, so a position in the gap
  counts as covered. That is a field-level check (``level = "field"``). Any
  other kind of region is an API error.
* The service refuses ``INTERSECTS`` ("Unsupported ADQL feature"). So the
  query selects on the field centre (``s_ra``, ``s_dec``) inside a box. The box
  is the region made larger by ``FIELD_REACH_DEG``, which is more than the
  distance from the centre to the farthest corner of any ACS/WFC or
  WFC3/UVIS frame. So every exposure whose field touches the region is
  returned.
* MAST ends every answer to a query without ``TOP`` with a second
  ``QUERY_STATUS`` of ``OVERFLOW``, even an answer with no rows. With ``TOP``
  in the query, it says ``OVERFLOW`` only when its own limit of 100,000 rows
  is reached. So the query asks for ``TOP max_rows_per_query`` rows, and the
  row limit is also sent as ``MAXREC``. A cut at ``TOP`` is not reported by
  MAST, but the base class raises ``ResultTruncated`` when the answer has
  ``max_rows_per_query`` rows.
* Hubble exposures last up to about 3000 s, so ``max_exptime_s`` is 3600 s.
"""

from __future__ import annotations

import math
from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    Footprint,
    SkyRegion,
    TimeWindow,
    corners_to_footprint,
    radec_box,
)
from archcheck.adapters.tap import tap_query

TAP_URL = "https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync"
COLUMNS = (
    "obs_id",
    "instrument_name",
    "t_min",
    "t_max",
    "t_exptime",
    "s_region",
    "target_name",
)
INSTRUMENTS = ("ACS/WFC", "WFC3/UVIS")
# The farthest corner of an ACS/WFC frame is about 0.04 degrees from its
# centre (WFC3/UVIS: about 0.032). 0.1 degrees leaves room for subarrays
# whose centre is not the frame centre.
FIELD_REACH_DEG = 0.1


class MastHstAdapter(ArchiveAdapter):
    """Calibrated Hubble ACS/WFC and WFC3/UVIS exposures from MAST's ObsCore table through TAP."""

    name: ClassVar[str] = "mast_hst"
    obscodes: ClassVar[frozenset[str]] = frozenset({"250"})
    time_scale = "UTC"
    time_convention = "START"
    time_format = "mjd"

    max_rows_per_query: ClassVar[int] = 2_000
    max_region_deg: ClassVar[float] = 1.0
    max_exptime_s: ClassVar[float] = 3600.0
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"mast.stsci.edu"})

    def build_query(self, window: TimeWindow, region: SkyRegion) -> str:
        """Return the ADQL for one bounded search (public so tests can check the bounds)."""
        box = radec_box(region, FIELD_REACH_DEG)
        where = [
            "obs_collection = 'HST'",
            "dataproduct_type = 'image'",
            "calib_level = 2",
            "instrument_name IN (" + ", ".join(f"'{i}'" for i in INSTRUMENTS) + ")",
            "obs_id NOT LIKE 'hst%'",
            f"t_min BETWEEN {window.start_mjd!r} AND {window.end_mjd!r}",
            *box.adql("s_ra", "s_dec"),
        ]
        return (
            f"SELECT DISTINCT TOP {self.max_rows_per_query} "
            + ", ".join(COLUMNS)
            + " FROM ivoa.obscore WHERE "
            + " AND ".join(where)
        )

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        return tap_query(
            self.http,
            TAP_URL,
            self.build_query(window, region),
            columns=COLUMNS,
            max_rows=self.max_rows_per_query,
            service="MAST TAP",
        )

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        obs_id = row["obs_id"]
        if not obs_id:
            raise ArchiveAPIError("MAST row has no obs_id")
        try:
            start = float(row["t_min"])  # a VOTable double
            exptime = float(row["t_exptime"])
        except (TypeError, ValueError) as exc:
            # Never drop a row without telling anyone. A dropped exposure could reject real data.
            raise ArchiveAPIError(
                f"MAST row {obs_id} has a missing or bad time"
            ) from exc
        if not math.isfinite(start) or not 0.0 <= exptime <= self.max_exptime_s:
            # A longer exposure would fall outside the planned window.
            raise ArchiveAPIError(
                f"MAST row {obs_id} has exposure time {exptime} s, outside"
                f" 0 to {self.max_exptime_s} s"
            )
        return self.exposure(
            exposure_id=obs_id,
            time_native=repr(start),  # the MJD as a float, unconverted
            exptime_s=exptime,
            coverage=self.area(_outline(obs_id, row["s_region"] or "")),
            extra={
                "instrument": row["instrument_name"],
                "target_name": row["target_name"],
                "t_max": row["t_max"],
            },
        )


def _outline(obs_id: str, text: str) -> Footprint:
    """The convex outline of every POLYGON in an ``s_region`` string."""
    parts = text.split()
    if not parts:
        raise ArchiveAPIError(f"MAST row {obs_id} has no region")
    corners: list[tuple[float, float]] = []
    numbers: list[float] = []
    for word in [*parts, "POLYGON"]:  # the extra word ends the last polygon
        if word.upper() == "POLYGON":
            if len(numbers) % 2:
                raise ArchiveAPIError(f"MAST row {obs_id} has an odd number of values")
            corners += list(zip(numbers[0::2], numbers[1::2], strict=True))
            numbers = []
            continue
        try:
            numbers.append(float(word))
        except ValueError as exc:
            raise ArchiveAPIError(
                f"MAST row {obs_id} has an unreadable region: {text[:80]!r}"
            ) from exc
    if parts[0].upper() != "POLYGON" or len(corners) < 3:
        raise ArchiveAPIError(
            f"MAST row {obs_id} has an unreadable region: {text[:80]!r}"
        )
    if not all(math.isfinite(v) for c in corners for v in c):
        raise ArchiveAPIError(
            f"MAST row {obs_id} has a region value that is not a number"
        )
    hull = _convex_hull(corners)
    return corners_to_footprint([v for c in hull for v in c])


def _convex_hull(corners: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Convex hull (Andrew's monotone chain) of points on a small patch of sky.

    RA is taken relative to the first corner, so a field that crosses RA 0/360
    stays in one piece, and scaled by cos(Dec), so the patch is close to flat.
    """
    ra0 = corners[0][0]
    cos_dec = math.cos(math.radians(sum(d for _, d in corners) / len(corners)))
    flat = sorted(
        {(((ra - ra0 + 180.0) % 360.0 - 180.0) * cos_dec, dec) for ra, dec in corners}
    )

    def cross(
        o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]
    ) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    upper: list[tuple[float, float]] = []
    for p in flat:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(flat):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    hull = lower[:-1] + upper[:-1]
    if len(hull) < 3:
        raise ArchiveAPIError("a region with no area")
    return [(x / cos_dec + ra0, dec) for x, dec in hull]

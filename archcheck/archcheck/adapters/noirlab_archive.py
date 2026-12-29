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
  footprint is the whole DECam field, as a circle of radius
  ``FOV_RADIUS_DEG``. Footprints at CCD level, from HDU records, are a later
  step.

Two unusual server behaviours shape the query. Both were found live on
2026-12-09:

* ``dateobs_min`` can only be searched as a string. So the server refuses a
  range on it (HTTP 400, ``BADQUERY``). Instead, the query searches a range on
  ``dateobs_center``, which is a real datetime field. The window is wide
  enough to hold the mid-time of every exposure whose start lies in the
  requested window. Then the base class leaves out rows whose start falls
  outside the planned window, as it does for every adapter. This applies the
  window that the server cannot apply. It is not filtering of matches.
* A timestamp without a time zone is read as Tucson local time (UTC-7). The
  search then answers with the wrong rows or with no rows, and gives no
  warning. So every timestamp that is sent has an explicit ``Z``.

The query asks for raw object exposures in that window. The pointing must lie
within the region, made larger by the field radius. So the query returns
every exposure whose field could touch the region.

This is the authoritative source, so its answer can reject. So the adapter
checks the answer strictly, and any doubt is an ArchiveAPIError:

* The answer must state its row limit (``PARAMETERS.limit``). An answer that
  reaches that limit, or our own, is cut off (``ResultTruncated``).
* Each field comes twice, as ``name`` and ``file:name``. The two must agree.
* Each row must be a raw DECam object exposure. The start must be a full UTC
  timestamp: astropy reads a date alone as midnight, which would move the
  exposure out of the window. The exposure time must be a number from 0 to
  ``max_exptime_s``. RA and Dec must be in range.
"""

from __future__ import annotations

import math
import re
from pathlib import PurePosixPath
from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    Footprint,
    ResultTruncated,
    SkyRegion,
    TimeWindow,
    radec_box,
)

BASE_URL = "https://astroarchive.noirlab.edu"
FIND_PATH = "/api/adv_search/find/"
FOV_RADIUS_DEG = 1.1
NEEDED = (
    "dateobs_min",
    "exposure",
    "ra_center",
    "dec_center",
    "archive_filename",
    "instrument",
    "proc_type",
    "obs_type",
)
# The values that the query asks for. A row with other values is refused.
EXPECTED = {"instrument": "decam", "proc_type": "raw", "obs_type": "object"}
# A full UTC timestamp, as the archive writes it: 2014-04-28T07:58:04.506088Z
FULL_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|\+00:00)")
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
    time_scale = "UTC"
    time_convention = "START"

    max_rows_per_query: ClassVar[int] = 5_000
    max_region_deg: ClassVar[float] = 6.0
    # The longest exposure that the planner and the mid-time search allow for.
    # The longest raw DECam science exposures are 1600 s (16 longer than
    # 1200 s, 2013 to 2026; review of #122, 2026-12-14).
    max_exptime_s: ClassVar[float] = 1800.0
    # A first ("cold") query can take 60 s or more; repeated ones take < 1 s.
    timeout_s: ClassVar[float] = 180.0
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"astroarchive.noirlab.edu"})

    def build_query(self, window: TimeWindow, region: SkyRegion) -> dict[str, Any]:
        """Return the JSON body for one bounded search.

        This method is public so that tests can check the bounds.
        """
        # If an exposure starts in [start, end], its mid-time lies in
        # [start, end + exptime / 2]. Every timestamp ends in "Z", because
        # the archive reads a timestamp without a zone as UTC-7.
        # The times are written to the millisecond. Widen each end by 1 ms so
        # that the rounding can never make the search narrower.
        pad = 0.001 / 86400.0
        latest_mid = window.end_mjd + self.max_exptime_s / 2.0 / 86400.0
        c0 = self.utc_isot(window.start_mjd - pad) + "Z"
        c1 = self.utc_isot(latest_mid + pad) + "Z"
        box = radec_box(region, FOV_RADIUS_DEG)
        search: list[list[Any]] = [
            ["instrument", "decam"],
            ["proc_type", "raw"],
            ["obs_type", "object"],
            ["dateobs_center", c0, c1],
            ["dec_center", box.dec_lo, box.dec_hi],
        ]
        # The search takes one RA range. A box that crosses RA 0/360 gets no RA
        # limit. The query is still bounded by time, Dec and the row limit.
        if len(box.ra_ranges) == 1:
            search.append(["ra_center", *box.ra_ranges[0]])
        return {"outfields": OUTFIELDS, "search": search}

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        params = {"rectype": "file", "limit": self.max_rows_per_query, "format": "json"}
        body = self.build_query(window, region)
        data = self.http.request_json(
            "POST", BASE_URL + FIND_PATH, params=params, json_body=body
        )
        rows, limit = _rows(data)
        if len(rows) >= limit:
            # The base class checks our own limit. The server may use a lower one.
            raise ResultTruncated(f"NOIRLab answer reached its row limit of {limit}")
        return rows

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        start = row.get("dateobs_min")
        exptime = row.get("exposure")
        ra, dec = row.get("ra_center"), row.get("dec_center")
        fname = row.get("archive_filename") or ""
        md5 = row.get("md5sum")
        if start is None or exptime is None or ra is None or dec is None or not fname:
            # Never drop a row without telling anyone. A dropped exposure could
            # reject real data.
            raise ArchiveAPIError(
                f"row missing time, exposure, pointing or filename: {md5}"
            )
        for field, value in EXPECTED.items():
            if row.get(field) != value:
                raise ArchiveAPIError(
                    f"row {md5} has {field} {row.get(field)!r}, not {value!r}"
                )
        if not isinstance(start, str) or not FULL_TIMESTAMP.fullmatch(start):
            raise ArchiveAPIError(
                f"row {md5} has a start time that is not a full UTC timestamp: {start!r}"
            )
        if not _number(exptime) or not 0.0 <= exptime <= self.max_exptime_s:
            raise ArchiveAPIError(f"row {md5} has a bad exposure time: {exptime!r}")
        if not (
            _number(ra) and _number(dec) and 0.0 <= ra < 360.0 and -90.0 <= dec <= 90.0
        ):
            raise ArchiveAPIError(f"row {md5} has a bad pointing: {ra!r}, {dec!r}")
        return self.exposure(
            exposure_id=PurePosixPath(str(fname)).name.split(".fits")[0],
            time_native=start.removesuffix("Z").removesuffix("+00:00"),
            exptime_s=float(exptime),
            coverage=self.area(
                Footprint(
                    kind="circle",
                    center=(float(ra), float(dec)),
                    radius_deg=FOV_RADIUS_DEG,
                ),
                level="field",
            ),
            extra={
                "md5sum": row.get("md5sum"),
                "archive_filename": fname,
                "release_date": row.get("release_date"),
                "proposal": row.get("proposal"),
                "caldat": row.get("caldat"),
            },
        )


def _number(value: Any) -> bool:
    """True for a finite int or float. A bool is not a number here."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _rows(data: Any) -> tuple[list[dict[str, Any]], int]:
    """Check the response shape. Return the rows and the server's row limit.

    The response must be a list. Its first item holds HEADER and PARAMETERS.
    Then there is one dict per row.
    """
    if (
        not isinstance(data, list)
        or not data
        or not isinstance(data[0], dict)
        or "HEADER" not in data[0]
    ):
        raise ArchiveAPIError("unexpected response shape from adv_search/find")
    names = {k.split(":", 1)[-1] for k in data[0]["HEADER"]}
    missing = sorted(set(NEEDED) - names)
    if missing:
        raise ArchiveAPIError(
            f"response lacks fields {missing}; schema may have changed"
        )
    params = data[0].get("PARAMETERS")
    limit = params.get("limit") if isinstance(params, dict) else None
    if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
        raise ArchiveAPIError(
            "the answer does not state its row limit, so it may be incomplete"
        )
    rows = []
    for raw in data[1:]:
        if not isinstance(raw, dict):
            raise ArchiveAPIError("row is not an object")
        row: dict[str, Any] = {}
        for k, v in raw.items():
            name = k.split(":", 1)[-1]
            if name in row and row[name] != v:
                raise ArchiveAPIError(
                    f"row {raw.get('md5sum')}: {name} and file:{name} disagree"
                )
            row[name] = v
        rows.append(row)
    return rows, limit

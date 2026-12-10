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
  outside the requested window (``server_applies_window = False``). This
  applies the window that the server cannot apply. It is not filtering of
  matches.
* A timestamp without a time zone is read as Tucson local time (UTC-7). The
  search then answers with the wrong rows or with no rows, and gives no
  warning. So every timestamp that is sent has an explicit ``Z``.

The query asks for raw object exposures in that window. The pointing must lie
within the region, made larger by the field radius. So the query returns
every exposure whose field could touch the region.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    Footprint,
    SkyRegion,
    TimeWindow,
    radec_box,
)

BASE_URL = "https://astroarchive.noirlab.edu"
FIND_PATH = "/api/adv_search/find/"
FOV_RADIUS_DEG = 1.1
NEEDED = ("dateobs_min", "exposure", "ra_center", "dec_center", "archive_filename")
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
    max_exptime_s: ClassVar[float] = 1200.0
    server_applies_window: ClassVar[bool] = False
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"astroarchive.noirlab.edu"})

    def build_query(self, window: TimeWindow, region: SkyRegion) -> dict[str, Any]:
        """Return the JSON body for one bounded search.

        This method is public so that tests can check the bounds.
        """
        # If an exposure starts in [start, end], its mid-time lies in
        # [start, end + exptime / 2]. Every timestamp ends in "Z", because
        # the archive reads a timestamp without a zone as UTC-7.
        c0 = self.utc_isot(window.start_mjd) + "Z"
        c1 = self.utc_isot(window.end_mjd + self.max_exptime_s / 2.0 / 86400.0) + "Z"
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
        return _rows(data)

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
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
        return self.exposure(
            exposure_id=PurePosixPath(str(fname)).name.split(".fits")[0],
            time_native=str(start).removesuffix("Z").removesuffix("+00:00"),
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
    names = {k.split(":", 1)[-1] for k in data[0]["HEADER"]}
    missing = sorted(set(NEEDED) - names)
    if missing:
        raise ArchiveAPIError(
            f"response lacks fields {missing}; schema may have changed"
        )
    rows = []
    for raw in data[1:]:
        if not isinstance(raw, dict):
            raise ArchiveAPIError("row is not an object")
        rows.append({k.split(":", 1)[-1]: v for k, v in raw.items()})
    return rows

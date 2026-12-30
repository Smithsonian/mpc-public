"""Adapter for ZTF exposures at IRSA (I41), authoritative.

Archive documentation: https://irsa.ipac.caltech.edu/docs/program_interface/ztf_api.html
Endpoint used:        GET https://irsa.ipac.caltech.edu/ibe/search/ztf/products/sci
Published rate limit: none published; 1 request/s, 1 at a time.

IRSA is the official archive of ZTF. Each row is one CCD quadrant of one
science exposure, with its four corners. ZTF has 16 CCDs of 4 quadrants.

Conventions (checked live on 2026-12-29; see ``docs/ztf/README.md``):

* IRSA gives three start times for one exposure, all in UTC. ``obsjd`` is
  the earliest. ``obsdate`` is 0 to 1.1 s later. ``SHUTOPEN``, the time when
  the shutter opened, is only in the image header, and is 0.5 to 0.65 s later
  than ``obsdate``. The adapter gives ``obsdate``. A submitter may use any
  of the three, so I41 has a time tolerance of 2 s (``STATION_TOLERANCES``).
  The query uses ``obsjd``, with some extra time.
* ``exptime`` is in seconds, and is 30 for most exposures.
* Many ZTF observations that the MPC published before 2020-12-22 carry the
  start of the exposure, not the middle, so they are 15 s early. The core
  reports such a time as START_TIME.
* ``POS`` and ``SIZE`` select every quadrant that overlaps a box around the
  position. ``SIZE`` is the full width in degrees.
* An empty answer is only the header line. A bad query gives HTTP 200 and an
  XML document with the error.
* IRSA publishes ZTF data in releases: the public survey about 2 months after
  the night, and the private programs about 18 months after it. An exposure
  that is not yet public is not in the answer. Since September 2021, some
  exposures seem never to be released. So the registry lets this source reject
  only for older dates.
* I41 is also the code of the Palomar Transient Factory (PTF, until 2017). PTF
  is in other tables at IRSA, so it is not checked.
"""

from __future__ import annotations

import csv
import re
from typing import ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    SkyRegion,
    TimeWindow,
    corners_to_footprint,
)

SEARCH_URL = "https://irsa.ipac.caltech.edu/ibe/search/ztf/products/sci"
MJD_TO_JD = 2400000.5
# obsdate is up to 1.1 s later than obsjd.
OBSJD_SLACK_DAYS = 2.0 / 86400.0
CORNERS = ("ra1", "dec1", "ra2", "dec2", "ra3", "dec3", "ra4", "dec4")
COLUMNS = (
    "field",
    "ccdid",
    "qid",
    "filtercode",
    "expid",
    "obsdate",
    "exptime",
    "imgtype",
    "infobits",
    *CORNERS,
)
# For example 2020-01-07 11:02:17.273+00
OBSDATE = re.compile(r"(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}(?:\.\d+)?)\+00")


class IrsaZtfAdapter(ArchiveAdapter):
    """Science exposures of ZTF, one row for each CCD quadrant, from IRSA."""

    name: ClassVar[str] = "irsa_ztf"
    obscodes: ClassVar[frozenset[str]] = frozenset({"I41"})
    time_scale = "UTC"
    time_convention = "START"

    # Each exposure has 64 quadrants, and a night has up to about 1000 exposures.
    # One region of 3 degrees is much less than that.
    max_rows_per_query: ClassVar[int] = 20_000
    max_exptime_s: ClassVar[float] = 600.0
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"irsa.ipac.caltech.edu"})

    def build_params(self, window: TimeWindow, region: SkyRegion) -> dict[str, str]:
        """Return the query parameters. This method is public so that tests can check them."""
        lo = window.start_mjd + MJD_TO_JD - OBSJD_SLACK_DAYS
        hi = window.end_mjd + MJD_TO_JD + OBSJD_SLACK_DAYS
        return {
            "POS": f"{region.ra_deg!r},{region.dec_deg!r}",
            # Never zero: with no SIZE, a position just outside a quadrant, but
            # within the edge margin, would not be found.
            "SIZE": repr(2.0 * region.radius_deg + 0.02),
            "INTERSECT": "OVERLAPS",
            "WHERE": f"obsjd>={lo:.6f} AND obsjd<={hi:.6f}",
            "COLUMNS": ",".join(COLUMNS),
            "ct": "csv",
        }

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, str]]:
        text = self.http.request_text(
            "GET", SEARCH_URL, params=self.build_params(window, region)
        )
        lines = text.splitlines()
        header = lines[0].split(",") if lines else []
        missing = [c for c in COLUMNS if c not in header]
        if missing:
            # An error message has no header line.
            raise ArchiveAPIError(f"IRSA answer has no column {missing[0]!r}")
        rows = list(csv.DictReader(lines, strict=True))
        for row in rows:
            if None in row or None in row.values():
                raise ArchiveAPIError("IRSA row has the wrong number of fields")
        return rows

    def _exposure(
        self, row: dict[str, str], obscode: str, region: SkyRegion
    ) -> Exposure:
        if row["imgtype"] != "object":
            raise ArchiveAPIError(f"IRSA returned an image of type {row['imgtype']!r}")
        start = OBSDATE.fullmatch(row["obsdate"])
        if start is None or not row["expid"]:
            raise ArchiveAPIError(f"IRSA row has a bad obsdate or expid: {row}")
        try:
            exptime = float(row["exptime"])
        except ValueError as exc:
            raise ArchiveAPIError(f"IRSA row has a bad exptime: {row}") from exc
        if not 0.0 < exptime <= self.max_exptime_s:
            raise ArchiveAPIError(f"IRSA exposure time {exptime} s is out of range")
        return self.exposure(
            exposure_id=row["expid"],
            ccd=f"c{int(row['ccdid']):02d}q{int(row['qid'])}",
            time_native=f"{start[1]}T{start[2]}",
            exptime_s=exptime,
            coverage=self.area(
                corners_to_footprint([_number(row, c) for c in CORNERS]),
                level="detector",
            ),
            extra={
                "field": row["field"],
                "filter": row["filtercode"],
                # A quality flag. It is kept for people, and decides nothing.
                "infobits": row["infobits"],
            },
        )


def _number(row: dict[str, str], column: str) -> float:
    try:
        return float(row[column])
    except ValueError as exc:
        raise ArchiveAPIError(f"IRSA row has a bad {column}: {row[column]!r}") from exc

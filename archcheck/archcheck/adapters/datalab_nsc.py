"""Adapter for NOIRLab Data Lab's NSC DR2 image table through TAP: DECam (W84), fallback only.

Archive documentation: https://datalab.noirlab.edu/nscdr2/index.php
Endpoint used:        GET https://datalab.noirlab.edu/tap/sync (TAP, ADQL, CSV)
Table:                ivoa_nsc_dr2.siav1 (one row per CCD per product)
Published rate limit: none published; 1 request/s, 1 at a time.

The NOIRLab Source Catalog DR2 is an index of calibrated (InstCal) DECam CCD
images. It is a copy made from the NOIRLab Astro Data Archive, and it is
updated later than the archive. So it is registered as a fallback. It can
confirm an observation while the official archive is unreachable. If it finds
nothing, this never counts.

Why TAP and not the SIA endpoint (``/sia/nsc_dr2``)? Both read the same
table. But on 2026-12-09 the SIA endpoint matched only CCDs whose centre lay
within about SIZE/2 of the position. Then it failed for hours with "Cannot
connect to database", while TAP kept answering. TAP also returns the corners
of each CCD and accepts a time limit. So the query is bounded in time, sky and
rows.

Conventions (checked live on 2026-12-09, see the cassette README):

* ``date_obs`` is the header DATE-OBS, the exposure start in UTC. ``mjd_obs``
  is the same instant as an MJD. It is indexed, and the adapter uses it for
  the window. The adapter declares START / UTC.
* ``exptime`` is in seconds.
* ``ra1, dec1 ... ra4, dec4`` are the CCD's corners in order. They are the
  footprint (footprint_precision = "ccd").
* ``access_url`` is a cutout URL for that CCD, kept for Part B.
* Errors come back as HTTP 200 with a VOTable whose QUERY_STATUS is ERROR,
  even when CSV was asked for.
"""

from __future__ import annotations

import csv
import io
import math
import re
from typing import ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Coverage,
    Exposure,
    ResultTruncated,
    SkyRegion,
    SourceUnavailable,
    TimeWindow,
)
from archcheck.models import Footprint

TAP_URL = "https://datalab.noirlab.edu/tap/sync"
TABLE = "ivoa_nsc_dr2.siav1"
# Distance from a CCD centre to its corners, with room to spare.
CCD_REACH_DEG = 0.2  # > DECam CCD half-diagonal (0.167 deg)
CORNERS = ("ra1", "dec1", "ra2", "dec2", "ra3", "dec3", "ra4", "dec4")
COLUMNS = ("access_url", "s_ra", "s_dec", *CORNERS, "date_obs", "exptime", "prodtype")


class DatalabNscAdapter(ArchiveAdapter):
    """DECam CCD images from the NSC DR2 table through Data Lab TAP (fallback only)."""

    name: ClassVar[str] = "datalab_nsc"
    obscodes: ClassVar[frozenset[str]] = frozenset({"W84"})

    time_scale: ClassVar[str] = "UTC"
    time_convention: ClassVar[str] = "START"
    exptime_unit: ClassVar[str] = "s"
    footprint_precision: ClassVar[str] = "ccd"

    rate_limit_per_s: ClassVar[float] = 1.0
    max_concurrency: ClassVar[int] = 1
    max_rows_per_query: ClassVar[int] = 5_000
    max_window_days: ClassVar[float] = 1.0
    max_region_deg: ClassVar[float] = 1.0
    max_exptime_s: ClassVar[float] = 1200.0

    requires_credential: ClassVar[bool] = False
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"datalab.noirlab.edu"})

    def coverage(self, obscode: str) -> Coverage:
        """NSC DR2 covers public DECam data from 2012 to its cut-off date.

        If it finds nothing after that date, this never counts.
        """
        return Coverage(start="2012-09-01", end=None)

    def build_query(self, window: TimeWindow, region: SkyRegion) -> str:
        """Return the ADQL for one bounded search.

        This method is public so that tests can check the bounds. ADQL is the
        SQL-like query language used by TAP services.

        The query selects CCD images that start in ``window``. The centre of each
        CCD must lie within the region, made larger by ``CCD_REACH_DEG``. So the
        query returns every CCD that could touch the region.
        """
        reach = region.radius_deg + CCD_REACH_DEG
        dec_lo = max(-90.0, region.dec_deg - reach)
        dec_hi = min(90.0, region.dec_deg + reach)
        where = [
            "prodtype = 'image'",
            f"mjd_obs BETWEEN {window.start_mjd!r} AND {window.end_mjd!r}",
            f"s_dec BETWEEN {dec_lo!r} AND {dec_hi!r}",
        ]
        if max(abs(dec_lo), abs(dec_hi)) < 89.0:
            half = reach / math.cos(math.radians(max(abs(dec_lo), abs(dec_hi))))
            lo, hi = region.ra_deg - half, region.ra_deg + half
            if lo < 0.0:
                where.append(f"(s_ra >= {lo + 360.0!r} OR s_ra <= {hi!r})")
            elif hi > 360.0:
                where.append(f"(s_ra >= {lo!r} OR s_ra <= {hi - 360.0!r})")
            else:
                where.append(f"s_ra BETWEEN {lo!r} AND {hi!r}")
        return f"SELECT {', '.join(COLUMNS)} FROM {TABLE} WHERE {' AND '.join(where)}"

    def find_exposures(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[Exposure]:
        """Return every NSC CCD image that starts in ``window`` and may touch ``region``."""
        if obscode not in self.obscodes:
            raise ValueError(f"{self.name} does not serve {obscode}")
        params = {
            "REQUEST": "doQuery",
            "LANG": "ADQL",
            "FORMAT": "csv",
            "MAXREC": self.max_rows_per_query,
            "QUERY": self.build_query(window, region),
        }
        text = self.http.request_text("GET", TAP_URL, params=params)
        rows = _parse_csv(text)
        if len(rows) >= self.max_rows_per_query:
            raise ResultTruncated(f"{len(rows)} rows hit MAXREC")
        return [_exposure(self.name, row) for row in rows]


def _parse_csv(text: str) -> list[dict[str, str]]:
    stripped = text.lstrip()
    if stripped.startswith("<"):
        _raise_votable_error(stripped)
    reader = csv.DictReader(io.StringIO(text))
    missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ArchiveAPIError(
            f"NSC TAP answer lacks {missing}; schema may have changed"
        )
    return list(reader)


def _raise_votable_error(text: str) -> None:
    m = re.search(r'name="QUERY_STATUS"\s+value="(\w+)"\s*>([^<]*)<', text)
    if m is None:
        raise ArchiveAPIError(f"NSC TAP answered with markup, not CSV: {text[:120]!r}")
    message = m.group(2).strip()
    if "connect to database" in message.lower():
        raise SourceUnavailable(f"NSC TAP: {message}")
    raise ArchiveAPIError(f"NSC TAP query status {m.group(1)}: {message}")


def _exposure(adapter: str, row: dict[str, str]) -> Exposure:
    url = row["access_url"]
    if row["prodtype"] != "image":
        raise ArchiveAPIError(f"NSC TAP returned a non-image row: {url[:120]}")
    if not (row["date_obs"] and row["exptime"] and url):
        raise ArchiveAPIError(f"NSC row missing time, exposure or URL: {url[:120]}")
    try:
        exptime = float(row["exptime"])
        corners = [float(row[c]) for c in CORNERS]
    except (TypeError, ValueError) as exc:
        # Never drop a row without telling anyone. Raise an error, so that the
        # fallback counts as failed.
        raise ArchiveAPIError(
            f"NSC row has a missing or non-numeric value: {url[:120]}"
        ) from exc
    ref = url.split("siaRef=", 1)[-1].split("&", 1)[0]
    stem = ref.split(".fits", 1)[0]
    extn = url.split("extn=", 1)[1].split("&", 1)[0] if "extn=" in url else None
    vertices = tuple((corners[i] % 360.0, corners[i + 1]) for i in range(0, 8, 2))
    return Exposure(
        archive=adapter,
        exposure_id=stem,
        ccd=extn,
        time_native=row["date_obs"],
        time_scale="UTC",
        time_convention="START",
        exptime_s=exptime,
        footprint=Footprint(kind="polygon", vertices=vertices),
        extra={"cutout_url": url, "image_url": url.split("&POS=", 1)[0]},
    )

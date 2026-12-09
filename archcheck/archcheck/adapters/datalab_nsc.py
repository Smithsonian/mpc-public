"""Adapter for NOIRLab Data Lab's NSC DR2 SIA service: DECam (W84), fallback only.

Archive documentation: https://datalab.noirlab.edu/nscdr2/index.php
Endpoint used:        GET https://datalab.noirlab.edu/sia/nsc_dr2 (SIA v1, VOTable)
Published rate limit: none published; 1 request/s, 1 at a time.

The NOIRLab Source Catalog DR2 indexes calibrated (InstCal) DECam CCD images.
It is a derived copy of the NOIRLab Astro Data Archive and lags it, so it is
registered as a fallback: it can confirm an observation while the official
archive is unreachable, and its misses never count.

Conventions (from a response recorded by the Asteroid Institute's ``cutouts``
package, see ``tests/adapters/cassettes/datalab_nsc/README.md``):

* ``date_obs`` is the header DATE-OBS, the exposure start in UTC
  (``mjd_obs`` is the same instant as an MJD). Declared START / UTC.
* ``exptime`` is seconds, sent as a string.
* One row per CCD per product; only ``prodtype == "image"`` rows are used.
* ``s_ra`` / ``s_dec`` are the CCD centre; ``s_region`` is empty. The footprint
  is a box aligned with RA/Dec, ``CCD_HALF_RA_DEG`` by ``CCD_HALF_DEC_DEG``,
  slightly smaller than a DECam CCD (0.149 x 0.299 deg, long axis east-west),
  so a fallback can never confirm a position the CCD did not cover.
* ``access_url`` is a cutout URL for that CCD, kept for Part B.

SIA v1 has no time constraint, so the query is bounded by a small sky box and
MAXREC, and rows outside the time window are dropped (that is the window
bound, not match filtering).

How the live service reads SIZE (measured 2026-12-09, see the cassette README):
it returns the CCDs whose box contains POS, but only among CCDs whose *centre*
lies within SIZE/2 of POS. A box sized to the region alone (20 arcsec) finds
nothing unless POS sits on a CCD centre. SIZE is therefore padded by
``CCD_REACH_DEG``, more than a DECam CCD's half-diagonal (0.167 deg), so every
CCD that could contain POS is a candidate. Only POS is tested, so for a group
with a non-zero radius a CCD that covers another member but not POS is not
returned; that costs a confirmation, never a rejection, since fallback misses
do not count. The service also answers ``QUERY_STATUS=ERROR`` with "Cannot
connect to database" now and then; that is raised as SourceUnavailable.
"""

from __future__ import annotations

import io
import math
from typing import ClassVar
from xml.parsers.expat import ExpatError

from astropy.io.votable import parse
from astropy.io.votable.exceptions import VOTableSpecError
from astropy.time import Time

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

SIA_URL = "https://datalab.noirlab.edu/sia/nsc_dr2"
CCD_HALF_RA_DEG = 0.145  # along-sky half-width, east-west (long axis)
CCD_HALF_DEC_DEG = 0.070  # half-height, north-south
CCD_REACH_DEG = 0.2  # > DECam CCD half-diagonal (0.167 deg); pads the SIA SIZE
REQUIRED = ("access_url", "s_ra", "s_dec", "exptime", "date_obs", "prodtype")


class DatalabNscAdapter(ArchiveAdapter):
    """DECam CCD images from the NSC DR2 SIA service (derived copy, fallback only)."""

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
    max_region_deg: ClassVar[float] = 0.1  # region diameter; SIZE adds the CCD reach
    max_exptime_s: ClassVar[float] = 1200.0

    requires_credential: ClassVar[bool] = False
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"datalab.noirlab.edu"})

    def coverage(self, obscode: str) -> Coverage:
        """NSC DR2 covers public DECam data from 2012 to its cut-off; misses beyond it never count."""
        return Coverage(start="2012-09-01", end=None)

    def build_params(self, region: SkyRegion) -> dict[str, str | int]:
        """SIA v1 query parameters for one sky box (public so tests can check bounds)."""
        side = 2.0 * (region.radius_deg + CCD_REACH_DEG + 10.0 / 3600.0)
        return {
            "POS": f"{region.ra_deg},{region.dec_deg}",
            "SIZE": f"{side},{side}",
            "FORMAT": "ALL",
            "INTERSECT": "OVERLAPS",
            "MAXREC": self.max_rows_per_query,
        }

    def find_exposures(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[Exposure]:
        """Return every NSC CCD image overlapping ``region`` whose start is in ``window``."""
        if obscode not in self.obscodes:
            raise ValueError(f"{self.name} does not serve {obscode}")
        text = self.http.request_text("GET", SIA_URL, params=self.build_params(region))
        rows = _parse_votable(text)
        if len(rows) >= self.max_rows_per_query:
            raise ResultTruncated(f"{len(rows)} rows hit MAXREC")
        out = []
        for row in rows:
            if row["prodtype"] != "image":
                continue
            exp = _exposure(self.name, row)
            mjd = float(Time(exp.time_native, scale="utc").mjd)
            if window.start_mjd <= mjd <= window.end_mjd:
                out.append(exp)
        return out


def _parse_votable(text: str) -> list[dict[str, str]]:
    try:
        vot = parse(io.BytesIO(text.encode("utf-8")), verify="ignore")
    except (ValueError, ExpatError, VOTableSpecError, IndexError) as exc:
        raise ArchiveAPIError(f"unreadable VOTable from NSC SIA: {exc}") from exc
    for resource in vot.resources:
        for info in resource.infos:
            if info.name == "QUERY_STATUS" and info.value != "OK":
                message = (info.content or "").strip()
                if "connect to database" in message.lower():
                    raise SourceUnavailable(f"NSC SIA: {message}")
                raise ArchiveAPIError(f"NSC SIA query status {info.value}: {message}")
    tables = list(vot.iter_tables())
    if not tables:
        raise ArchiveAPIError("NSC SIA returned no table")
    table = tables[0].to_table()
    missing = [c for c in REQUIRED if c not in table.colnames]
    if missing:
        raise ArchiveAPIError(
            f"NSC SIA response lacks {missing}; schema may have changed"
        )
    rows = []
    for r in table:
        rows.append({c: _plain(r[c]) for c in REQUIRED})
    return rows


def _plain(value: object) -> str:
    if hasattr(value, "mask") and bool(value.mask):
        return ""
    if isinstance(value, bytes):
        return value.decode()
    return str(value)


def _exposure(adapter: str, row: dict[str, str]) -> Exposure:
    url = row["access_url"]
    if not (
        row["date_obs"] and row["exptime"] and row["s_ra"] and row["s_dec"] and url
    ):
        raise ArchiveAPIError(f"NSC row missing time, exposure or centre: {url[:120]}")
    try:
        ra, dec, exptime = (
            float(row["s_ra"]),
            float(row["s_dec"]),
            float(row["exptime"]),
        )
    except ValueError as exc:
        raise ArchiveAPIError(f"NSC row has a non-numeric value: {url[:120]}") from exc
    ref = url.split("siaRef=", 1)[-1].split("&", 1)[0]
    stem = ref.split(".fits", 1)[0]
    extn = url.split("extn=", 1)[1].split("&", 1)[0] if "extn=" in url else None
    return Exposure(
        archive=adapter,
        exposure_id=stem,
        ccd=extn,
        time_native=row["date_obs"],
        time_scale="UTC",
        time_convention="START",
        exptime_s=exptime,
        footprint=_ccd_box(ra, dec),
        extra={"cutout_url": url, "image_url": url.split("&POS=", 1)[0]},
    )


def _ccd_box(ra: float, dec: float) -> Footprint:
    dra = CCD_HALF_RA_DEG / max(math.cos(math.radians(dec)), 1e-6)
    d = CCD_HALF_DEC_DEG
    return Footprint(
        kind="polygon",
        vertices=(
            ((ra - dra) % 360.0, dec - d),
            ((ra + dra) % 360.0, dec - d),
            ((ra + dra) % 360.0, dec + d),
            ((ra - dra) % 360.0, dec + d),
        ),
    )

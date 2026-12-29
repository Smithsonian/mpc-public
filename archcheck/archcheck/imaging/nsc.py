"""Look for a reported DECam (W84) detection in the NOIRLab Source Catalog.

A Part B step for DECam, diagnostic only: nothing here changes a verdict.
NSC DR2 (Nidever et al. 2021, AJ 161, 192) measured every source in
public DECam images up to November 2019, one row per source per image,
including sources seen only once, such as a moving object. So if the
exposure Part A matched has an NSC row at the reported position, there
was a signal there, and no pixels need fetching.

A missing row is no evidence either way. NSC keeps only sources with
S/N >= 5 that pass its own checks: it drops sources on masked pixels,
and some bright ones are missing for no known reason (B1, 29 December
2026: 30 of 51 observations had no row). So:

* MATCHED: a row in that exposure within MATCH_RADIUS_ARCSEC.
* NO_MATCH, OUT_OF_COVERAGE: NSC says nothing; the image itself must be
  measured (see ``measure_w84``).
* SourceUnavailable (raised): NSC could not be asked; the same.

Data (checked live on 29 December 2026, see
``archcheck-external-data/nsc-catalog-research``):

* Table ``nsc_dr2.meas``, through Astro Data Lab's query service with
  its anonymous token. Data Lab's TAP service is not used: it failed for
  20 minutes at a time in the same tests, and does not translate
  CONTAINS/CIRCLE for this table.
* ``mjd`` is the exposure's start (it equals ``nsc_dr2.exposure.mjd``),
  ``exposure`` the InstCal image's name (``c4d_YYMMDD_HHMMSS_ooi_r_v1``),
  ``ra``/``dec`` calibrated to Gaia DR2. ``mjd``, ``ra`` and ``dec`` are
  indexed; a box in all three answered in a median 4 s.
"""

from __future__ import annotations

import csv
import io
import math
import re
from enum import StrEnum

from astropy.time import Time
from pydantic import BaseModel, ConfigDict

from archcheck.adapters.base import (
    ArchiveAPIError,
    HttpClient,
    SourceUnavailable,
)

HOST = "datalab.noirlab.edu"
QUERY_URL = f"https://{HOST}/query/query"
# Data Lab's published token for anonymous queries.
ANONYMOUS_TOKEN = "anonymous.0.0.anon_access"
# The last DECam exposure in NSC DR2 started on 2019-11-16; later ones are
# not in it.
LAST_MJD = Time("2019-11-17T00:00:00", scale="utc").mjd
MATCH_RADIUS_ARCSEC = 1.0
SEARCH_HALF_ARCSEC = 3.0  # the box searched, so the nearest miss is reported
# NSC's mjd is the exposure start: at most this long before the mid-time
# (half the longest DECam exposure, with room to spare).
MAX_START_BEFORE_MID_DAYS = 0.01
MAX_ROWS = 1000
COLUMNS = (
    "measid",
    "objectid",
    "exposure",
    "ra",
    "dec",
    "mjd",
    "mag_auto",
    "magerr_auto",
    "filter",
)
_STEM = re.compile(r"c4d_\d{6}_\d{6}")
_EXPOSURE = re.compile(r"(c4d_\d{6}_\d{6})_ooi_[A-Za-z]+_[a-z0-9]+")
# Errors in the service's own pool, which say nothing about the query.
_BUSY = ("Timeout waiting for idle object", "pool error", "JdbcConnection")


class NscStatus(StrEnum):
    """What NSC DR2 says about a reported position in one exposure."""

    MATCHED = "matched"
    NO_MATCH = "no_match"
    OUT_OF_COVERAGE = "out_of_coverage"


class NscDetection(BaseModel):
    """One NSC DR2 measurement, and its distance from the reported position."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    measid: str
    objectid: str
    exposure: str
    ra_deg: float
    dec_deg: float
    start_mjd: float
    mag_auto: float | None
    magerr_auto: float | None
    band: str
    separation_arcsec: float


class NscCheck(BaseModel):
    """What NSC DR2 says about one reported position in one exposure."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    status: NscStatus
    stem: str
    ra_deg: float
    dec_deg: float
    mid_utc: str
    match_radius_arcsec: float = MATCH_RADIUS_ARCSEC
    # The nearest row in the exposure within the search box, matched or not.
    nearest: NscDetection | None = None
    rows_in_exposure: int = 0


def _client(http: HttpClient | None) -> HttpClient:
    return http or HttpClient(
        allowed_hosts=frozenset({HOST}), timeout_s=120.0, max_download_s=150.0
    )


def _separation_arcsec(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    r1, d1, r2, d2 = (math.radians(v) for v in (ra1, dec1, ra2, dec2))
    h = (
        math.sin((d2 - d1) / 2) ** 2
        + math.cos(d1) * math.cos(d2) * math.sin((r2 - r1) / 2) ** 2
    )
    return math.degrees(2 * math.asin(min(1.0, math.sqrt(h)))) * 3600


def build_query(ra_deg: float, dec_deg: float, mid_mjd: float) -> str:
    """The SQL for the box around (ra, dec), for exposures open at mid_mjd.

    Only numbers go into the text, formatted here; nothing from a report.
    """
    half = SEARCH_HALF_ARCSEC / 3600
    dra = min(half / max(math.cos(math.radians(dec_deg)), 1e-6), 180.0)
    lo, hi = ra_deg - dra, ra_deg + dra
    if lo < 0:
        ra_cut = f"(ra >= {lo + 360:.9f} OR ra <= {hi:.9f})"
    elif hi >= 360:
        ra_cut = f"(ra >= {lo:.9f} OR ra <= {hi - 360:.9f})"
    else:
        ra_cut = f"ra BETWEEN {lo:.9f} AND {hi:.9f}"
    return (
        f"SELECT {', '.join(COLUMNS)} FROM nsc_dr2.meas"
        f" WHERE mjd BETWEEN {mid_mjd - MAX_START_BEFORE_MID_DAYS:.9f}"
        f" AND {mid_mjd:.9f}"
        f" AND dec BETWEEN {max(-90.0, dec_deg - half):.9f}"
        f" AND {min(90.0, dec_deg + half):.9f}"
        f" AND {ra_cut} LIMIT {MAX_ROWS}"
    )


def _rows(text: str) -> list[dict[str, str]]:
    head = text.lstrip()[:200]
    if not head or head[0] in "<{" or head.lower().startswith("error"):
        if any(b in text for b in _BUSY):
            raise SourceUnavailable(f"NSC query service busy: {head[:120]}")
        raise ArchiveAPIError(f"NSC query service refused the query: {head[:120]}")
    reader = csv.DictReader(io.StringIO(text))
    if tuple(reader.fieldnames or ()) != COLUMNS:
        raise ArchiveAPIError(f"NSC answer has columns {reader.fieldnames}")
    rows = list(reader)
    if len(rows) >= MAX_ROWS:
        raise ArchiveAPIError("NSC answer reached its row limit")
    return rows


def _number(value: str) -> float | None:
    try:
        x = float(value)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def find_detection(
    stem: str,
    ra_deg: float,
    dec_deg: float,
    mid_utc: str,
    *,
    http: HttpClient | None = None,
) -> NscCheck:
    """Look in NSC DR2 for a detection at (ra, dec) in the exposure ``stem``.

    stem is the exposure's archive name stem (``c4d_YYMMDD_HHMMSS``, as in
    ``InstcalProducts.stem``); mid_utc its UTC mid-time. Raises
    SourceUnavailable if the service cannot be asked, and ArchiveAPIError
    if its answer cannot be trusted; neither says anything about the
    detection.
    """
    if not _STEM.fullmatch(stem):
        raise ValueError(f"not a DECam exposure stem: {stem!r}")
    if not (math.isfinite(ra_deg) and 0 <= ra_deg < 360):
        raise ValueError(f"bad RA {ra_deg!r}")
    if not (math.isfinite(dec_deg) and -90 <= dec_deg <= 90):
        raise ValueError(f"bad Dec {dec_deg!r}")
    mid_mjd = Time(mid_utc, scale="utc").mjd
    base = {"stem": stem, "ra_deg": ra_deg, "dec_deg": dec_deg, "mid_utc": mid_utc}
    if mid_mjd - MAX_START_BEFORE_MID_DAYS > LAST_MJD:
        return NscCheck(status=NscStatus.OUT_OF_COVERAGE, **base)
    text = (
        _client(http)
        .request_bytes(
            QUERY_URL,
            params={
                "sql": build_query(ra_deg, dec_deg, mid_mjd),
                "ofmt": "csv",
                "async": "false",
            },
            headers={"X-DL-AuthToken": ANONYMOUS_TOKEN},
        )
        .decode("utf-8", "replace")
    )
    found: list[NscDetection] = []
    for row in _rows(text):
        m = _EXPOSURE.fullmatch(row["exposure"])
        if not m or m[1] != stem:
            continue  # another exposure open at the same time
        ra, dec, start = (_number(row[k]) for k in ("ra", "dec", "mjd"))
        if ra is None or dec is None or start is None:
            raise ArchiveAPIError(f"NSC row {row['measid']} lacks a position or time")
        found.append(
            NscDetection(
                measid=row["measid"],
                objectid=row["objectid"],
                exposure=row["exposure"],
                ra_deg=ra,
                dec_deg=dec,
                start_mjd=start,
                mag_auto=_number(row["mag_auto"]),
                magerr_auto=_number(row["magerr_auto"]),
                band=row["filter"],
                separation_arcsec=_separation_arcsec(ra_deg, dec_deg, ra, dec),
            )
        )
    nearest = min(found, key=lambda d: d.separation_arcsec, default=None)
    matched = nearest is not None and nearest.separation_arcsec <= MATCH_RADIUS_ARCSEC
    return NscCheck(
        status=NscStatus.MATCHED if matched else NscStatus.NO_MATCH,
        nearest=nearest,
        rows_in_exposure=len(found),
        **base,
    )

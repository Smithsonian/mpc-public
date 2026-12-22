"""Locate candidate TESS full frame images (FFIs) for a small region and time window.

TESScut gives possible detectors. MIT lists the days of observation.
The public MAST bucket lists the actual filenames. All three are discovery
aids. Only the FITS header can confirm the exposure time and coverage.
An empty search does not establish that an exposure is absent.
"""

from __future__ import annotations

import csv
import math
import re
from datetime import datetime
from xml.etree import ElementTree as ET

from archcheck.adapters.base import ArchiveAPIError, HttpClient, ResultTruncated
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import tess_filename_bounds, tess_index_dates

_SECTORS = "https://mast.stsci.edu/tesscut/api/v0.1/sector"
_SCHEDULE = "https://tess.mit.edu/public/files/TESS_FFI_observation_times.csv"
_BUCKET = "https://stpubdata.s3.amazonaws.com/"
_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"
_MAX_KEYS = 100
_MAX_LISTINGS = 12
# TESScut's detector outlines end up to 8 px (about 0.05 degree) short of
# row 1 of each CCD; every other edge is within 0.5 px (validation A2,
# docs/tess-validation.md). Ask with this much extra radius. The image WCS,
# not TESScut, decides whether the position is on the CCD.
_TESSCUT_PAD_DEG = 0.1
_HOSTS = frozenset({"mast.stsci.edu", "tess.mit.edu", "stpubdata.s3.amazonaws.com"})


def tess_candidates(
    http: HttpClient, window: TimeWindow, region: SkyRegion
) -> list[str]:
    """Return sorted calibrated FFI filenames near the requested UTC starts.

    Each index request covers one detector and one hour. Refuse more than
    twelve requests, even if the sector service lists many detectors.
    """
    if not (
        math.isfinite(window.start_mjd)
        and window.start_mjd <= window.end_mjd <= window.start_mjd + 1 / 24
        and 0 <= region.ra_deg < 360
        and -90 <= region.dec_deg <= 90
        and 0 <= region.radius_deg <= 0.25
    ):
        raise ValueError(
            "TESS needs valid coordinates, a radius up to 0.25 degrees and a window up to 1 hour"
        )
    if http.allowed_hosts is None:
        http.allowed_hosts = _HOSTS
    first, last = tess_filename_bounds(window)
    hours = tess_index_dates(window)
    detectors = _detectors(http, region)
    if not detectors:
        return []
    days = {f"{year:04}{day:03}" for year, day, _ in hours}
    active = _active_days(http.request_text("GET", _SCHEDULE), days)
    listings = [
        (sector, detector, f"{year:04}/{day:03}", f"{year:04}{day:03}{hour:02}")
        for year, day, hour in hours
        for sector, detector in sorted(detectors)
        if (sector, f"{year:04}{day:03}") in active
    ]
    if len(listings) > _MAX_LISTINGS:
        raise ResultTruncated("Too many TESS detector hours for one search")
    names = []
    for sector, detector, date, stamp in listings:
        prefix = f"tess/public/ffi/s{sector}/{date}/{detector}/tess{stamp}"
        xml = http.request_text(
            "GET",
            _BUCKET,
            params={"list-type": "2", "prefix": prefix, "max-keys": _MAX_KEYS},
        )
        for key in _keys(xml, prefix):
            # S3 stores both calibrated (ffic) and raw (ffir) images.
            suffix = key.removeprefix(prefix)
            pattern = (
                rf"[0-5][0-9][0-5][0-9]-s{sector}-{detector}-[0-9]{{4}}-s_ffi[cr]\.fits"
            )
            if not re.fullmatch(pattern, suffix):
                raise ArchiveAPIError("Unexpected TESS image name or detector")
            if suffix.endswith("_ffic.fits") and first <= stamp + suffix[:4] <= last:
                names.append(key.rsplit("/", 1)[1])
    return sorted(names)


def _detectors(http: HttpClient, region: SkyRegion) -> set[tuple[str, str]]:
    """Find sector and camera-CCD pairs that may hold the region.

    The radius is the region's plus _TESSCUT_PAD_DEG, rounded up to 0.01
    degree. A larger radius can list a detector that does not hold the
    position; the header WCS then excludes it.
    """
    # round() removes float noise, so that 0.1 degree gives 10, not 11.
    radius = math.ceil(round((region.radius_deg + _TESSCUT_PAD_DEG) * 100, 6)) / 100
    params = {"ra": region.ra_deg, "dec": region.dec_deg, "radius": f"{radius:.2f}d"}
    body = http.request_json("GET", _SECTORS, params=params)
    if not isinstance(body, dict) or not isinstance(body.get("results"), list):
        raise ArchiveAPIError("Expected a TESScut sector list")
    found = set()
    for row in body["results"]:
        if not isinstance(row, dict):
            raise ArchiveAPIError("Unreadable TESScut sector row")
        sector, camera, ccd = row.get("sector"), row.get("camera"), row.get("ccd")
        if not (
            isinstance(sector, str)
            and re.fullmatch("[0-9]{4}", sector)
            and sector != "0000"
            and camera in ("1", "2", "3", "4")
            and ccd in ("1", "2", "3", "4")
            and row.get("sectorName") == f"tess-s{sector}-{camera}-{ccd}"
        ):
            raise ArchiveAPIError("Invalid TESScut sector or detector")
        found.add((sector, f"{camera}-{ccd}"))
    return found


def _active_days(text: str, days: set[str]) -> set[tuple[str, str]]:
    """Keep entire UTC days because the schedule and FFI clocks can differ."""
    rows = csv.reader(text.splitlines(), strict=True)
    active = set()
    try:
        if next(rows, None) != ["Sector", "Orbit", "Start Time", "End Time"]:
            raise ArchiveAPIError("Unexpected MIT TESS schedule columns")
        for row in rows:
            if len(row) == 1 and row[0].startswith("#"):
                continue
            sector, orbit, start, end = row
            if not 1 <= int(sector) <= 9999 or int(orbit) < 1:
                raise ValueError("Invalid sector or orbit")
            # MIT lists the end of orbit 60 as 1971. Search through the
            # first day of the next sector. A file still needs a FITS check.
            if row == ["26", "60", "2020-06-22 14:59:16", "1971-12-31 00:00:00"]:
                end = "2020-07-05 18:39:16"
            lo, hi = (datetime.strptime(s, "%Y-%m-%d %H:%M:%S") for s in (start, end))
            if lo > hi:
                raise ValueError("Reversed interval")
            for day in days:
                if lo.strftime("%Y%j") <= day <= hi.strftime("%Y%j"):
                    active.add((f"{int(sector):04}", day))
    except (ValueError, csv.Error) as exc:
        raise ArchiveAPIError(f"Invalid MIT TESS schedule row {rows.line_num}") from exc
    return active


def _keys(xml: str, prefix: str) -> list[str]:
    """Require a complete S3 ListObjectsV2 response for this prefix."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ArchiveAPIError("Unreadable TESS bucket listing") from exc
    if root.findtext(_NS + "IsTruncated") == "true":
        raise ResultTruncated("TESS bucket listing is incomplete")
    entries = root.findall(_NS + "Contents")
    if len(entries) >= _MAX_KEYS:
        raise ResultTruncated("TESS bucket listing reached the key limit")
    expected = {
        "Name": "stpubdata",
        "Prefix": prefix,
        "MaxKeys": str(_MAX_KEYS),
        "KeyCount": str(len(entries)),
        "IsTruncated": "false",
    }
    if root.tag != _NS + "ListBucketResult" or any(
        [node.text for node in root.findall(_NS + field)] != [value]
        for field, value in expected.items()
    ):
        raise ArchiveAPIError("Inconsistent TESS bucket listing")
    keys = [item.findtext(_NS + "Key", "") for item in entries]
    if len(set(keys)) != len(keys) or any(
        len(item.findall(_NS + "Key")) != 1 or not key.startswith(prefix)
        for item, key in zip(entries, keys, strict=True)
    ):
        raise ArchiveAPIError("Invalid or repeated TESS bucket key")
    return keys

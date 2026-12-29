"""Adapter for the MAST Mission Search API: Roman Wide Field Instrument (289), authoritative.

Archive documentation: https://outerspace.stsci.edu/spaces/Roman/pages/473858402/APIs
Endpoint used:        POST https://mast.stsci.edu/search/roman_wfi/api/v0.1/search
Field definitions:    https://github.com/spacetelescope/rad (latest/meta/exposure.yaml,
                      latest/meta/wcsinfo.yaml, latest/enums/exposure_type.yaml)
Published rate limit: none published; 1 request/s, 1 at a time.

Written from STScI's documentation, the Roman schemas (``rad``) and the
``astroquery`` source, then checked against the live service on 2026-12-12
(see the cassette README). The registry entry stays ``testing`` until the
MPC has decided what the reported time means for Roman (TODO.md).

What the search returns: one row for each detector of each exposure (a
"Detector" dataset). The Wide Field Instrument has 18 detectors, WFI01 to
WFI18. Each row has the exposure start time, the exposure time and the
outline of that detector on the sky.

Conventions (checked live on 2026-12-12):

* ``exposure_start_time`` is "the UTC time at the beginning of an exposure",
  as an ISO 8601 string with seven decimals and no time zone, for example
  ``2026-09-30T16:20:28.4910000``. The adapter declares START / UTC.
* ``exposure_end_time`` is "the UTC time at the end of an exposure".
* There is no mid-time column. ``exposure_time`` is NOT end - start,
  although its description says "between the start of the first reset/read
  and end of the last read". On every row checked (4,320 rows of program
  1083), end - start = exposure_time + 3.162 s, which is one detector read
  (``exposure_frame_time``, 3.16247 s). So the length given to the core is
  exposure_time + exposure_frame_time: the core then takes the mid-time as
  the middle of start and end. (Adapters never convert times, so the
  adapter adds the two lengths rather than subtracting the two times.) One file's own
  metadata explains it: ``exposure_time`` is 93 science reads of 3.16247 s,
  and start_time is the start of the reset read before them. So other
  reasonable mid-times (the middle of the science reads; start +
  exposure_time / 2) are 1.581 s from the middle of start and end. Which one
  the MPC requires is not yet decided. Until then obscode 289 has a 2 s time
  tolerance (``archcheck/config.py``), which lets each pass. README.md
  rule 17 explains why, what it costs, and how to undo it.
  ``exposure_time`` and the end time are kept in ``extra``.
* ``s_region`` is the detector's outline, written ``POLYGON ICRS  ra1 dec1
  ra2 dec2 ...`` (with two spaces) in degrees. A detector is 7.5 arcmin on
  a side.

How the query is built, and why:

* The search takes one sky position with a radius (a cone) and conditions on
  columns. A range is written ``low..high`` and includes both ends (checked).
* The service tests the cone against each detector's outline, not its
  centre (checked). The cone is still made larger by ``DETECTOR_REACH_DEG``,
  the distance from a detector's centre to its corner, as a margin. The core
  then tests the real outline.
* The time range is sent in whole seconds and made ``WINDOW_PAD_S`` wider at
  each end. (The service also reads fractions of a second.) The base class
  then applies the exact window, as it does for every adapter. This applies
  the window. It is not filtering of matches.
* The service IGNORES a condition on a column it does not know, and answers
  HTTP 200 with no message (checked). So if the time column were renamed,
  the answer would hold rows from any date. The adapter checks that every
  row starts inside the range it sent, and raises if one does not.
* The kind of row is checked here, not in the query. Mosaics ("skycell"
  datasets, whose start time is that of their first exposure) and exposures
  that are not images (spectra, darks, flats, which also carry a sky
  outline) are out of scope and are left out. The service lists the
  categories "detector", "skycell", "microlensing" and "spectra". A kind
  that this adapter does not know raises an error. A wrong value in a
  condition would give an empty answer, and an empty answer can reject real
  data.
* The service has no sign for a cut-off answer. So the adapter checks three
  things: the number of rows against the limit it sent, against the limit the
  service says it used (``search_params.limit``), and against
  ``totalResults``.

No token is needed: Roman data have no exclusive-access period.
"""

from __future__ import annotations

import re
from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    Footprint,
    ResultTruncated,
    SkyRegion,
    TimeWindow,
    corners_to_footprint,
)

SEARCH_URL = "https://mast.stsci.edu/search/roman_wfi/api/v0.1/search"
# Frame names that may follow POLYGON. Any other word is not a frame, so it is
# read as a number and fails (for example "nan" or "inf").
FRAMES = frozenset({"ICRS", "FK5", "J2000"})
# From a detector's centre to its corner: 4088 pixels of 0.11 arcsec on a
# side give a half-diagonal of 318 arcsec (0.088 deg).
DETECTOR_REACH_DEG = 0.09
# Seconds added at each end of the time range that is sent.
WINDOW_PAD_S = 2.0
COLUMNS = [
    "fileSetName",
    "detector",
    "exposure_start_time",
    "exposure_time",
    "s_region",
    "exposure_type",
    "dataset_category",
    "exposure_end_time",
    "exposure_frame_time",
]
# Dataset categories that hold no single image. "microlensing" and "spectra"
# are listed by the service; none was seen in an answer on 2026-12-12.
OTHER_CATEGORIES = frozenset({"skycell", "microlensing", "spectra"})
# Exposure types in the Roman schema (enums/exposure_type). Only images are
# in scope.
IMAGE_TYPE = "WFI_IMAGE"
OTHER_TYPES = frozenset(
    {"WFI_SPECTRAL", "WFI_IM_DARK", "WFI_SP_DARK", "WFI_FLAT", "WFI_LOLO", "WFI_WFSC"}
)
# A dataset ID such as r0108301001001001001_0001_wfi01_f146: the visit, the
# exposure number, then the detector and the filter.
_DATASET_ID = re.compile(r"^(r\d{19}_\d{4})_wfi\d{2}_")


class MastRomanWfiAdapter(ArchiveAdapter):
    """Single Roman WFI imaging exposures, one row per detector, from MAST."""

    name: ClassVar[str] = "mast_roman_wfi"
    obscodes: ClassVar[frozenset[str]] = frozenset({"289"})
    time_scale = "UTC"
    time_convention = "START"

    max_rows_per_query: ClassVar[int] = 5_000
    # The cone that is sent has a radius of at most 0.4 + 0.09 deg. That is
    # inside the 30 arcmin that astroquery allows for this service.
    max_region_deg: ClassVar[float] = 0.8
    # The longest imaging exposure is about 1000 s.
    max_exptime_s: ClassVar[float] = 1200.0
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"mast.stsci.edu"})

    def build_query(self, window: TimeWindow, region: SkyRegion) -> dict[str, Any]:
        """Return the JSON body for one bounded search.

        This method is public so that tests can check the bounds.
        """
        pad = WINDOW_PAD_S / 86400.0
        t0 = _whole_seconds(self.utc_isot(window.start_mjd - pad))
        t1 = _whole_seconds(self.utc_isot(window.end_mjd + pad))
        return {
            "target": [f"{region.ra_deg!r} {region.dec_deg!r}"],
            "radius": (region.radius_deg + DETECTOR_REACH_DEG) * 3600.0,
            "radius_units": "arcseconds",
            "limit": self.max_rows_per_query,
            "offset": 0,
            # False asks the service to count every matching row
            # (totalResults). The count shows a cut-off answer.
            "skip_count": False,
            "select_cols": COLUMNS,
            "conditions": [{"exposure_start_time": f"{t0}..{t1}"}],
        }

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        body = self.build_query(window, region)
        data = self.http.request_json("POST", SEARCH_URL, json_body=body)
        rows = _rows(data, self.max_rows_per_query)
        (sent,) = body["conditions"]
        _check_range(rows, sent["exposure_start_time"])
        return [row for row in rows if _is_single_image(row)]

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        dataset = row.get("fileSetName")
        detector = row.get("detector")
        start = row.get("exposure_start_time")
        end = row.get("exposure_end_time")
        exptime = row.get("exposure_time")
        outline = row.get("s_region")
        if not dataset or not detector or not start or not end or not outline:
            # Never drop a row without telling anyone. A dropped exposure could
            # reject real data.
            raise ArchiveAPIError(
                f"row missing dataset ID, detector, time or outline: {dataset!r}"
            )
        match = _DATASET_ID.match(str(dataset))
        try:
            # One read longer than exposure_time: see the module docstring.
            seconds = float(row["exposure_time"]) + float(row["exposure_frame_time"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ArchiveAPIError(
                f"{dataset}: exposure time {exptime!r} or read time "
                f"{row.get('exposure_frame_time')!r} is not a number"
            ) from exc
        if not 0.0 < seconds <= self.max_exptime_s:
            raise ArchiveAPIError(
                f"{dataset}: exposure length {seconds} s is not possible"
            )
        return self.exposure(
            exposure_id=match.group(1) if match else str(dataset),
            ccd=str(detector),
            time_native=str(start).removesuffix("Z"),
            exptime_s=seconds,
            coverage=self.area(parse_s_region(str(outline)), level="detector"),
            extra={
                "fileSetName": dataset,
                "exposure_type": row.get("exposure_type"),
                "exposure_end_time": end,
                "exposure_time": exptime,
                "exposure_frame_time": row.get("exposure_frame_time"),
            },
        )


def parse_s_region(text: str) -> Footprint:
    """Turn ``POLYGON ICRS ra1 dec1 ra2 dec2 ...`` into a polygon footprint.

    The frame name (one of ``FRAMES``) may be absent. Any other shape, or a
    word after ``POLYGON`` that is neither a frame name nor a number, raises
    ArchiveAPIError.
    """
    words = text.split()
    if not words or words[0].upper() != "POLYGON":
        raise ArchiveAPIError(f"outline is not a polygon: {text[:60]!r}")
    numbers = words[1:]
    if numbers and numbers[0].upper() in FRAMES:
        numbers = numbers[1:]
    try:
        values = [float(n) for n in numbers]
    except ValueError as exc:
        raise ArchiveAPIError(
            f"outline has a value that is not a number: {text[:60]!r}"
        ) from exc
    return corners_to_footprint(values)


def _whole_seconds(isot: str) -> str:
    """Write ``2026-10-24T06:00:10.244`` as ``2026-10-24 06:00:10``."""
    return isot.split(".", 1)[0].replace("T", " ")


def _rows(data: Any, limit: int) -> list[dict[str, Any]]:
    """Check the shape of the answer, and that it was not cut off."""
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ArchiveAPIError("unexpected response shape from the Roman WFI search")
    total = data.get("totalResults")
    if isinstance(total, bool) or not isinstance(total, int):
        raise ArchiveAPIError(
            "the Roman WFI search answer has no totalResults; schema may have changed"
        )
    if any(not isinstance(row, dict) for row in data["results"]):
        raise ArchiveAPIError("row is not an object")
    rows: list[dict[str, Any]] = data["results"]
    # The limit that the service says it used. It may be lower than ours.
    params = data.get("search_params")
    used = params.get("limit") if isinstance(params, dict) else None
    if isinstance(used, bool) or not isinstance(used, int):
        used = limit
    if len(rows) >= min(limit, used) or total > len(rows):
        raise ResultTruncated(
            f"{len(rows)} rows of {total}, with a limit of {min(limit, used)}"
        )
    missing = sorted({c for c in COLUMNS for row in rows if c not in row})
    if missing:
        raise ArchiveAPIError(
            f"response lacks fields {missing}; schema may have changed"
        )
    return rows


def _check_range(rows: list[dict[str, Any]], sent: str) -> None:
    """Raise if a row starts outside the range sent: the service ignored it."""
    low, high = (s.replace(" ", "T") for s in sent.split(".."))
    for row in rows:
        start = str(row.get("exposure_start_time") or "")[:19]
        if start and not low <= start <= high:
            raise ArchiveAPIError(
                f"row {row.get('fileSetName')!r} starts at {start}, outside the "
                f"range sent ({sent}): the service did not apply the time condition"
            )


def _is_single_image(row: dict[str, Any]) -> bool:
    """True for one detector of one imaging exposure. Raise for a kind we do not know."""
    category = str(row["dataset_category"]).lower()
    if category in OTHER_CATEGORIES:
        return False  # a mosaic, or not an image: out of scope
    if category != "detector":
        raise ArchiveAPIError(
            f"unknown dataset_category {row['dataset_category']!r} in {row.get('fileSetName')!r}"
        )
    kind = row["exposure_type"]
    if kind == IMAGE_TYPE:
        return True
    if kind in OTHER_TYPES:
        return False  # a spectrum, dark or flat: out of scope
    raise ArchiveAPIError(
        f"unknown exposure_type {kind!r} in {row.get('fileSetName')!r}"
    )

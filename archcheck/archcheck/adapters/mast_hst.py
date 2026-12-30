"""Adapter for Hubble ACS/WFC and WFC3/UVIS exposures at MAST (250), authoritative.

Written by Benn Johnson (HSTCheck).

Archive documentation: https://mast.stsci.edu/vo-tap/
Endpoint used:        GET https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync (TAP, ADQL, VOTable)
Table:                ivoa.obscore
Published rate limit: none published; 1 request/s, 1 at a time.

MAST (the Mikulski Archive for Space Telescopes) is the official archive of
the Hubble Space Telescope. Observatory code 250 is Hubble alone, so MAST
holds every exposure that can be reported under 250.

What the live service showed (2026-12-20 and 2026-12-22; see the cassette
README):

* Each single exposure has its 9-character name as ``obs_id``, for example
  ``jf560redq``. The name ends in a letter. Rows whose ``obs_id`` starts with
  ``hst_`` are Hubble Advanced Products. They repeat the same exposures under
  longer names, so the query leaves them out.
* A single exposure can have calibration level 2 or 3. Level 3 does NOT mean
  that it is a group: of the single exposures sampled on 2026-12-29 (one month
  in every two years), 28% had level 3, for example ``id5905bsq``. Associations
  (groups of exposures, with the summed exposure time) are level 3 too. Their
  names end in ``0``. So the query asks for both levels and leaves out names
  that end in ``0``. No exposure was found at both levels. The adapter raises
  ArchiveAPIError for a name that does not end in a letter, because a group's
  start time and summed exposure time would give a wrong mid-time.
* ``t_min`` is the exposure start as an MJD. It agrees with the ``EXPSTART``
  header keyword of the ``_flc`` file to 2 ms or better. ``EXPSTART`` is UTC,
  so the adapter declares START, UTC and MJD format. ``t_exptime`` equals the
  ``EXPTIME`` keyword, in seconds. The adapter checks that MAST declares
  these units (``d`` and ``s``).
* The same row comes back once for each file of the exposure, so the query
  uses ``SELECT DISTINCT``.
* ``s_region`` holds one ``POLYGON`` for each CCD. The adapter returns one
  Exposure for each polygon, at ``level = "detector"``, so a position in the
  gap between the CCDs is not covered. ``ccd`` is the polygon's position in
  ``s_region`` ("1" or "2"). It is not a chip name. In one ACS/WFC exposure
  (``jf560redq``) polygon 1 is the chip with ``CCDCHIP = 1`` (``SCI,2`` in
  the ``_flc`` file) and polygon 2 is ``CCDCHIP = 2`` (``SCI,1``). Only one
  exposure was checked, so the adapter does not rely on this.
* For WFC3/UVIS, MAST gives ONE polygon for each exposure, even for a full
  frame with two CCDs. In ``idj554c5q`` (2018, full frame, both CCDs in the
  ``_flc`` file) the polygon is the chip with ``CCDCHIP = 2`` (``SCI,1``).
  Every one of 858 WFC3/UVIS exposures sampled (2016 to 2023) had one
  polygon. Every one of 400 ACS/WFC exposures had two. So a position on the
  other WFC3/UVIS CCD is reported as not covered. That is safe while 250
  cannot reject (``covers_all_telescopes = false``), but it must be solved
  before 250 may reject (``TODO.md``, section 2).
* A polygon may start with a frame name (``POLYGON ICRS ra1 dec1 ...``). The
  frame name is skipped.
* The query is bounded by time and the row limit, not by the sky (the
  exception in ``AGENTS.md`` rule 7). Hubble is one spacecraft, so few
  exposures start in any window: on 2026-12-22, windows of 1 hour held 1 to
  8 of them, and windows of 1 day 31 to 110, each answered in about 1 s.
  The core then checks every CCD outline against each observation. A sky
  condition would have to use ``s_ra``, ``s_dec`` (the service refuses
  ``INTERSECTS``), and that is not always the centre of the field: for the
  parallel exposure ``jfcpaoatq`` it is the prime target, IC 1613, 0.23
  degrees from the farthest CCD corner. Since the sky region does not change
  the query, ``max_region_deg`` is 360, so one query serves every
  observation in a time run, wherever it is.
* Calibration frames (darks, biases, lamp flats) are in the table too, with
  the position and outline of wherever Hubble pointed. They hold no image of
  the sky, so they must never confirm an observation. ObsCore has no column
  that marks them, so the query leaves them out by ``target_name``
  (``CALIBRATION_TARGETS``; about 32,000 exposures on 2026-12-22). In MAST's
  CAOM table ``dbo.allpointing``, the exposures with ``intenttype =
  'calibration'`` have five of these names (``BIAS``, ``DARK``, ``DARK-NM``,
  ``DEUTERIUM``, ``TUNGSTEN``) and no others, and no exposure with one of the
  six names has ``intenttype = 'science'``. ``EARTH-CALIB`` (Earth flats) was
  found in ``ivoa.obscore`` only. Those counts are for level 2. At level 3
  (2026-12-29) the calibration names are ``BIAS``, ``DARK``, ``DARK-NM``, ``EARTH-CALIB``,
  ``TUNGSTEN``, and also ``DARK-EARTH-CALIB`` and ``NONE``. ``NONE`` is used for 28
  calibration exposures and for 18 science ones. Leaving it out can miss those
  18, but never confirms a wrong observation. ``ANY`` is not a calibration target: it is
  a pure-parallel exposure of the sky.
* No row has a NULL or empty ``target_name`` (2026-12-22). ``NOT IN`` leaves
  a NULL one out, which can only miss an exposure, never confirm a wrong
  one. An empty one would pass ``NOT IN``, so the adapter raises
  ArchiveAPIError for a row with no ``target_name``.
* MAST ends every answer to a query without ``TOP`` with a second
  ``QUERY_STATUS`` of ``OVERFLOW``, even an answer with no rows. With ``TOP``
  in the query, it says ``OVERFLOW`` only when its own limit of 100,000 rows
  is reached. A cut at ``TOP`` is not reported by MAST. So the query asks for
  ``TOP`` half of ``max_rows_per_query`` rows (each exposure can become two
  Exposures, one per CCD), sends the same value as ``MAXREC``, and raises
  ``ResultTruncated`` itself when the answer reaches it.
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
    ResultTruncated,
    SkyRegion,
    TimeWindow,
    corners_to_footprint,
)
from archcheck.adapters.tap import tap_query

TAP_URL = "https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync"
# Frame names that may follow POLYGON. Any other word is not a frame, so it is
# read as a number and fails (for example "nan" or "inf").
FRAMES = frozenset({"ICRS", "FK5", "J2000"})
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
# target_name of calibration frames, which hold no image of the sky
# (checked on MAST, 2026-12-22). "ANY" (pure parallels) is sky, so it stays.
CALIBRATION_TARGETS = (
    "BIAS",
    "DARK",
    "DARK-EARTH-CALIB",
    "DARK-NM",
    "DEUTERIUM",
    "EARTH-CALIB",
    "NONE",
    "TUNGSTEN",
)
# Units that MAST declares for the time columns (checked live, 2026-12-20).
UNITS = {"t_min": "d", "t_exptime": "s"}
# At most this many polygons (CCDs) in one s_region.
MAX_POLYGONS = 2


class MastHstAdapter(ArchiveAdapter):
    """Calibrated Hubble ACS/WFC and WFC3/UVIS exposures from MAST's ObsCore table through TAP."""

    name: ClassVar[str] = "mast_hst"
    obscodes: ClassVar[frozenset[str]] = frozenset({"250"})
    time_scale = "UTC"
    time_convention = "START"
    time_format = "mjd"

    max_rows_per_query: ClassVar[int] = 2_000
    # The query has no sky condition, so the planner need not split by sky.
    max_region_deg: ClassVar[float] = 360.0
    max_exptime_s: ClassVar[float] = 3600.0
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"mast.stsci.edu"})

    @property
    def top(self) -> int:
        """The row limit sent to MAST.

        It is half the base class's limit, so that two CCD rows per exposure
        can never reach it.
        """
        return self.max_rows_per_query // 2

    def build_query(self, window: TimeWindow, region: SkyRegion) -> str:
        """Return the ADQL for one bounded search (public so tests can check the bounds)."""
        # No sky condition: see the module docstring. ``region`` is not used.
        where = [
            "obs_collection = 'HST'",
            "dataproduct_type = 'image'",
            "calib_level IN (2, 3)",
            "instrument_name IN (" + ", ".join(f"'{i}'" for i in INSTRUMENTS) + ")",
            "obs_id NOT LIKE 'hst%'",
            "obs_id NOT LIKE '%0'",  # associations
            "target_name NOT IN ("
            + ", ".join(f"'{t}'" for t in CALIBRATION_TARGETS)
            + ")",
            f"t_min BETWEEN {window.start_mjd!r} AND {window.end_mjd!r}",
        ]
        return (
            f"SELECT DISTINCT TOP {self.top} "
            + ", ".join(COLUMNS)
            + " FROM ivoa.obscore WHERE "
            + " AND ".join(where)
        )

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        rows = tap_query(
            self.http,
            TAP_URL,
            self.build_query(window, region),
            columns=COLUMNS,
            max_rows=self.top,
            service="MAST TAP",
            units=UNITS,
        )
        if len(rows) >= self.top:
            # MAST does not report a cut at TOP, so count the rows here,
            # before they become one row per CCD.
            raise ResultTruncated(f"{len(rows)} rows reached the limit of {self.top}")
        return [
            {**row, "ccd": str(n), "polygon": polygon}
            for row in rows
            for n, polygon in enumerate(
                split_polygons(str(row["obs_id"]), row["s_region"] or ""), start=1
            )
        ]

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        obs_id = row["obs_id"]
        if not obs_id:
            raise ArchiveAPIError("MAST row has no obs_id")
        if not str(obs_id)[-1].isalpha():
            # A group of exposures. Its start and summed exposure time give a
            # wrong mid-time. The query leaves these out.
            raise ArchiveAPIError(f"MAST row {obs_id} is not a single exposure")
        target = str(row["target_name"] or "").strip().upper()
        if not target:
            # Without a name, a calibration frame cannot be told from the sky.
            raise ArchiveAPIError(f"MAST row {obs_id} has no target_name")
        if target in CALIBRATION_TARGETS:
            # The query leaves these out, so this means it did not work.
            raise ArchiveAPIError(
                f"MAST row {obs_id} is a calibration frame ({target})"
            )
        try:
            start = float(row["t_min"])  # a VOTable double
            exptime = float(row["t_exptime"])
        except (TypeError, ValueError) as exc:
            # Never drop a row without telling anyone. A dropped exposure could reject real data.
            raise ArchiveAPIError(
                f"MAST row {obs_id} has a missing or bad time"
            ) from exc
        if not math.isfinite(start):
            raise ArchiveAPIError(
                f"MAST row {obs_id}: start time is not a finite number"
            )
        if not 0.0 < exptime <= self.max_exptime_s:
            # A longer exposure would fall outside the planned window.
            raise ArchiveAPIError(
                f"MAST row {obs_id} has exposure time {exptime} s, outside"
                f" 0 (not included) to {self.max_exptime_s} s"
            )
        return self.exposure(
            exposure_id=obs_id,
            ccd=row["ccd"],
            time_native=repr(start),  # the MJD as a float, unconverted
            exptime_s=exptime,
            coverage=self.area(
                polygon_footprint(obs_id, row["polygon"]), level="detector"
            ),
            extra={
                "instrument": row["instrument_name"],
                "target_name": row["target_name"],
                "t_max": row["t_max"],
            },
        )


def split_polygons(obs_id: str, text: str) -> list[str]:
    """Split an ``s_region`` string into its ``POLYGON`` parts.

    A row with no polygon, more than ``MAX_POLYGONS`` polygons, or text before
    the first polygon raises ArchiveAPIError.
    """
    words = text.split()
    if not words or words[0].upper() != "POLYGON":
        raise ArchiveAPIError(
            f"MAST row {obs_id} has no polygon in its region: {text[:80]!r}"
        )
    parts: list[list[str]] = []
    for word in words:
        if word.upper() == "POLYGON":
            parts.append([word])
        else:
            parts[-1].append(word)
    if len(parts) > MAX_POLYGONS:
        raise ArchiveAPIError(
            f"MAST row {obs_id} has {len(parts)} polygons; at most"
            f" {MAX_POLYGONS} (one per CCD) are expected"
        )
    return [" ".join(p) for p in parts]


def polygon_footprint(obs_id: str, text: str) -> Footprint:
    """Turn one ``POLYGON [frame] ra1 dec1 ra2 dec2 ...`` into a footprint.

    A frame name after ``POLYGON`` (one of ``FRAMES``) is skipped. An odd
    number of values, a value that is not a number, or fewer than 3 corners
    raises ArchiveAPIError.
    """
    values = text.split()[1:]
    if values and values[0].upper() in FRAMES:
        values = values[1:]
    if len(values) % 2:
        raise ArchiveAPIError(f"MAST row {obs_id} has an odd number of values")
    try:
        numbers = [float(v) for v in values]
    except ValueError as exc:
        raise ArchiveAPIError(
            f"MAST row {obs_id} has an unreadable region: {text[:80]!r}"
        ) from exc
    if not all(math.isfinite(v) for v in numbers):
        raise ArchiveAPIError(
            f"MAST row {obs_id} has a region value that is not a number"
        )
    if len({(a, b) for a, b in zip(numbers[0::2], numbers[1::2], strict=True)}) < 3:
        raise ArchiveAPIError(
            f"MAST row {obs_id} has a polygon with fewer than 3 corners"
        )
    return corners_to_footprint(numbers)

"""Adapter for Rubin Data Preview 2 (DP2) through the Rubin Science Platform TAP service: LSSTCam (X05).

Archive documentation: https://dp2.lsst.io/ and the schema at
                       https://sdm-schemas.lsst.io/dp2.html
Endpoint used:        GET https://data.lsst.cloud/api/tap/sync (TAP, ADQL)
Table:                dp2.VisitDetector (one row per detector per visit)
Published rate limit: per account, 1000 TAP requests a minute and 12
                      queries at once (account quota page, 2026-12-09). This
                      adapter sends 1 request a second, one at a time.

DP2 is not public. Only people with Rubin data rights can read it, so every
request needs a token: the Rubin Science Platform token, read as the
credential named ``rubin`` (``credential_name``), as for the PPDB. It is sent
only to ``data.lsst.cloud``.

ON HOLD, AND MAYBE NOT NEEDED. Its registry entry has status ``testing``.
If Rubin confirms that ``pDP2-DS`` IDs name DP2 detections that can be looked
up, a lookup by ID (like ``rubin_ppdb``) would replace this adapter. If DP2
data are rarely submitted, no DP2 check may be needed at all. See TODO.md.

DP2 holds a selection of LSSTCam visits from 2025-04-25 to 2026-01-07. It is
not a list of every LSSTCam exposure. So it is only the right archive for
observations that the submitter says come from DP2. The registry selects it
by obscode X05, date, and an obsSubID pattern (a placeholder for now).

What the live service showed on 2026-12-09:

* The table has a row for every detector of every visit. ``obsStartMJD`` is the
  start of the exposure and ``expMidptMJD`` the middle, both MJD in TAI,
  accurate to 10 ms. The middle equals start + ``expTime``/2 to within 20 ns.
  All detectors of a visit have the same times as the visit.
* ``DiaSource.midpointMjdTai`` equals the visit's ``expMidptMJD`` exactly. So a
  submitter who converts it from TAI to UTC reports the correct mid-time.
* ``ra``, ``dec`` give the detector centre. ``llcra, llcdec`` ... ``lrcra,
  lrcdec`` give its four corners; they are the footprint of each detector.
* About 0.9% of detectors (46,518 of 5.15 million) have times but no centre and
  no corners, because their astrometric fit (WCS) failed. DP2 has no
  DiaSources on them. The position condition in the query leaves them out, so
  they are never returned.
* The service ignores ``FORMAT=csv`` for these tables and always answers with
  a VOTable in BINARY2 encoding. astropy reads it.
* A bad query gives HTTP 400 with a VOTable error. A missing or wrong token
  gives HTTP 401 with an HTML page.
* Every query takes about 3.5 s, even a very small one.

Times are returned unchanged: MJD in TAI, exposure start. The query window
is sent as it is: the base class ends it late enough for a TAI column.
"""

from __future__ import annotations

import math
from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    SkyRegion,
    TimeWindow,
    corners_to_footprint,
    radec_box,
)
from archcheck.adapters.tap import tap_query

TAP_URL = "https://data.lsst.cloud/api/tap/sync"
TABLE = "dp2.VisitDetector"
# Distance from a detector's centre to its farthest corner, with a margin.
# LSSTCam detectors are about 0.23 degrees square (half-diagonal 0.16 degrees).
DETECTOR_REACH_DEG = 0.2
CORNERS = (
    "llcra",
    "llcdec",
    "ulcra",
    "ulcdec",
    "urcra",
    "urcdec",
    "lrcra",
    "lrcdec",
)
COLUMNS = ("visitId", "detector", "obsStartMJD", "expTime", "ra", "dec", *CORNERS)


class RubinDp2Adapter(ArchiveAdapter):
    """LSSTCam detector images in Rubin Data Preview 2 (needs a Rubin token)."""

    name: ClassVar[str] = "rubin_dp2"
    credential_name: ClassVar[str] = "rubin"  # the same token as the PPDB
    obscodes: ClassVar[frozenset[str]] = frozenset({"X05"})
    time_scale = "TAI"
    time_convention = "START"
    time_format = "mjd"

    max_rows_per_query: ClassVar[int] = 5_000
    max_region_deg: ClassVar[float] = 1.0
    max_exptime_s: ClassVar[float] = 120.0
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"data.lsst.cloud"})

    def build_query(self, window: TimeWindow, region: SkyRegion) -> str:
        """Return the ADQL for one bounded search (public so tests can check the bounds).

        It selects detectors whose exposure starts in ``window`` and whose
        centre lies within the region plus one detector's reach. So every
        detector that could touch the region is returned. The table is in
        TAI. The window is sent as it is (AGENTS.md rule 3).
        """
        where = [
            f"obsStartMJD BETWEEN {window.start_mjd!r} AND {window.end_mjd!r}",
            *radec_box(region, DETECTOR_REACH_DEG).adql("ra", "dec"),
        ]
        return f"SELECT {', '.join(COLUMNS)} FROM {TABLE} WHERE {' AND '.join(where)}"

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        return tap_query(
            self.http,
            TAP_URL,
            self.build_query(window, region),
            columns=COLUMNS,
            max_rows=self.max_rows_per_query,
            service="DP2 TAP",
            headers={"Authorization": f"Bearer {self.credential()}"},
        )

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        ref = f"visit {row['visitId']} detector {row['detector']}"
        values = [row["obsStartMJD"], row["expTime"], *(row[c] for c in CORNERS)]
        if any(v is None or (isinstance(v, float) and math.isnan(v)) for v in values):
            # Never drop a row silently: raise so this source counts as failed.
            raise ArchiveAPIError(f"DP2 row has a missing time or corner: {ref}")
        return self.exposure(
            exposure_id=str(row["visitId"]),
            ccd=str(row["detector"]),
            time_native=repr(float(row["obsStartMJD"])),
            exptime_s=float(row["expTime"]),
            coverage=self.area(
                corners_to_footprint([row[c] for c in CORNERS]), level="detector"
            ),
            extra={"visit": int(row["visitId"]), "detector": int(row["detector"])},
        )

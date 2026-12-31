"""Adapter for ZTF alerts at the Fink broker (I41). It can only confirm.

Archive documentation: https://api.ztf.fink-portal.org
Endpoint used:        POST https://api.ztf.fink-portal.org/api/v1/conesearch
Published rate limit: none published; 1 request/s, 1 at a time.

ZTF sends an alert for each source that it detects in a difference image.
Fink keeps the public alerts since 2019-11-01, needs no login, and adds each
night within about a day. So it holds detections long before IRSA publishes
the exposure. Each row is a real detection by ZTF's own software.

Why an empty answer means nothing (checked live on 2026-12-29; see
``docs/ztf/README.md``):

* Only sources that pass ZTF's and Fink's quality cuts have an alert. Many good
  observations of faint asteroids have none.
* The search returns one row for each ZTF object, not for each detection. Its date
  range applies to the FIRST detection of that object. So a detection on top of
  an older source is not found.
* Without a date range, the search also misses some detections, and gives no
  warning. So this adapter always sends one.

So an empty answer never rejects. As the authoritative source for recent dates, an
alert that starts at the reported time gives REJECT / START_TIME.

Conventions:

* ``i:jd`` is the START of the exposure, in UTC, as a Julian date (ZTF alert
  schema: "Observation Julian date at start of exposure").
* Fink does not give the exposure time. The public ZTF survey uses 30 s, so
  this adapter uses 30 s.
* ``i:candid`` is the ID of the detection. Without its last 10 digits, it is
  IRSA's ``expid``.
* The adapter asks for detections within ``MATCH_RADIUS_ARCSEC`` of each reported
  position, so each query is for one position, and gives point coverage there.
"""

from __future__ import annotations

from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    SkyRegion,
    TimeWindow,
)

CONE_URL = "https://api.ztf.fink-portal.org/api/v1/conesearch"
MJD_TO_JD = 2400000.5
MATCH_RADIUS_ARCSEC = 2.0
EXPTIME_S = 30.0
COLUMNS = ("i:candid", "i:jd", "i:ra", "i:dec", "i:objectId")


class FinkZtfAdapter(ArchiveAdapter):
    """Public ZTF alerts within 2 arcsec of a position, from the Fink broker."""

    name: ClassVar[str] = "fink_ztf"
    obscodes: ClassVar[frozenset[str]] = frozenset({"I41"})
    time_scale = "UTC"
    time_convention = "START"
    time_format = "mjd"
    route = "position_lookup"

    max_rows_per_query: ClassVar[int] = 1_000
    # One position per query, as for cadc_ssois.
    max_region_deg: ClassVar[float] = 1e-6
    max_exptime_s: ClassVar[float] = 60.0
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"api.ztf.fink-portal.org"})

    def build_body(self, window: TimeWindow, region: SkyRegion) -> dict[str, str]:
        """Return the query. This method is public so that tests can check it."""
        return {
            "ra": repr(region.ra_deg),
            "dec": repr(region.dec_deg),
            "radius": repr(MATCH_RADIUS_ARCSEC),
            "startdate": f"{window.start_mjd + MJD_TO_JD:.6f}",
            "stopdate": f"{window.end_mjd + MJD_TO_JD:.6f}",
            "n": str(self.max_rows_per_query),
            "columns": ",".join(COLUMNS),
            "output-format": "json",
        }

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        data = self.http.request_json(
            "POST", CONE_URL, json_body=self.build_body(window, region)
        )
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ArchiveAPIError("Fink did not return a list of alerts")
        return data

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        # Fink leaves out a column that it does not know, and gives no error.
        missing = [c for c in COLUMNS if row.get(c) is None]
        if missing:
            raise ArchiveAPIError(f"Fink alert has no {missing[0]}")
        try:
            candid, jd = int(row["i:candid"]), float(row["i:jd"])
        except (TypeError, ValueError) as exc:
            raise ArchiveAPIError(f"Fink alert has a bad candid or jd: {row}") from exc
        return self.exposure(
            exposure_id=str(candid // 10**10),
            time_native=repr(jd - MJD_TO_JD),
            exptime_s=EXPTIME_S,
            coverage=self.point(region.ra_deg, region.dec_deg, level="detector"),
            extra={
                "candid": str(candid),
                "objectId": row["i:objectId"],
                "alert_ra_deg": row["i:ra"],
                "alert_dec_deg": row["i:dec"],
            },
        )

"""Adapter for CFHT MegaCam exposures at the Canadian Astronomy Data Centre (568), authoritative.

Archive documentation: https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/en/doc/tap/
Endpoint used:        GET https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/argus/sync (TAP, ADQL, VOTable)
Tables:               caom2.Observation joined to caom2.Plane
Published rate limit: none published; 1 request/s, 1 at a time.

CADC (the Canadian Astronomy Data Centre) is CFHT's archive. So it is the
official source for MegaCam (on the MegaPrime instrument). Each raw exposure
(calibration level 1) is one Observation with one Plane.

What the live service showed on 2026-12-09 (see the cassette README):

* ``time_bounds_lower`` and ``time_bounds_upper`` are MJDs. Their difference
  equals ``time_exposure``, in seconds. The adapter declares START, UTC and MJD
  format. This is NOT YET CHECKED against the raw image headers, because
  CADC's file service was down. See DESIGN.md. Until it is checked, the
  source is registered as ``shadow``.
* ``time_bounds_lower`` is sometimes given to only five decimals of a day,
  that is 0.86 s.
* ``position_bounds`` is the outline of the whole mosaic, written
  ``polygon ra1 dec1 ra2 dec2 ...``. It is the footprint of the whole
  exposure. The gaps between chips are not included.
* Science exposures have ``intent = 'science'`` and ``type = 'OBJECT'``.
* ``dataRelease`` is the date when the images become public. It is kept in
  ``extra``.

The query asks for raw science exposures that start in the window and whose
outline meets a circle around the region. So every exposure whose field
touches the region is returned.
"""

from __future__ import annotations

from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    Footprint,
    SkyRegion,
    TimeWindow,
    corners_to_footprint,
)
from archcheck.adapters.tap import tap_query

TAP_URL = "https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/argus/sync"
COLUMNS = (
    "observationID",
    "productID",
    "time_bounds_lower",
    "time_exposure",
    "position_bounds",
    "dataRelease",
    "proposal_id",
)
MIN_RADIUS_DEG = 1.0 / 3600.0  # INTERSECTS needs a circle of non-zero size


class CadcCfhtAdapter(ArchiveAdapter):
    """Raw CFHT MegaCam exposures from CADC's CAOM tables through TAP."""

    name: ClassVar[str] = "cadc_cfht"
    obscodes: ClassVar[frozenset[str]] = frozenset({"568"})
    time_scale = "UTC"
    time_convention = "START"
    time_format = "mjd"

    max_rows_per_query: ClassVar[int] = 5_000
    max_region_deg: ClassVar[float] = 6.0
    max_exptime_s: ClassVar[float] = 1800.0
    allowed_hosts: ClassVar[frozenset[str]] = frozenset(
        {"ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca"}
    )

    def build_query(self, window: TimeWindow, region: SkyRegion) -> str:
        """Return the ADQL for one bounded search (public so tests can check the bounds)."""
        radius = max(region.radius_deg, MIN_RADIUS_DEG)
        return (
            "SELECT o.observationID, p.productID, p.time_bounds_lower, p.time_exposure, "
            "p.position_bounds, p.dataRelease, o.proposal_id "
            "FROM caom2.Observation o JOIN caom2.Plane p ON p.obsID = o.obsID "
            "WHERE o.collection = 'CFHT' AND o.instrument_name = 'MegaPrime' "
            "AND o.intent = 'science' AND o.type = 'OBJECT' AND p.calibrationLevel = 1 "
            f"AND p.time_bounds_lower BETWEEN {window.start_mjd!r} AND {window.end_mjd!r} "
            f"AND INTERSECTS(CIRCLE('ICRS', {region.ra_deg!r}, {region.dec_deg!r}, "
            f"{radius!r}), p.position_bounds) = 1"
        )

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        return tap_query(
            self.http,
            TAP_URL,
            self.build_query(window, region),
            columns=COLUMNS,
            max_rows=self.max_rows_per_query,
            service="CADC TAP",
        )

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        obs_id = row["observationID"]
        try:
            start = float(row["time_bounds_lower"])  # a VOTable double
            exptime = float(row["time_exposure"])
        except (TypeError, ValueError) as exc:
            # Never drop a row without telling anyone. A dropped exposure could reject real data.
            raise ArchiveAPIError(
                f"CADC row {obs_id} has a missing or bad time"
            ) from exc
        return self.exposure(
            exposure_id=row["productID"] or obs_id,
            time_native=repr(start),  # MJD, written exactly as received
            exptime_s=exptime,
            footprint=_polygon(obs_id, row["position_bounds"] or ""),
            extra={
                "observation_id": obs_id,
                "data_release": row["dataRelease"],
                "proposal_id": row["proposal_id"],
            },
        )


def _polygon(obs_id: str, text: str) -> Footprint:
    parts = text.split()
    if not parts or parts[0].lower() != "polygon":
        raise ArchiveAPIError(
            f"CADC row {obs_id} has an unreadable outline: {text[:80]!r}"
        )
    try:
        values = [float(v) for v in parts[1:]]
    except ValueError as exc:
        raise ArchiveAPIError(f"CADC row {obs_id} has a non-numeric outline") from exc
    return corners_to_footprint(values)

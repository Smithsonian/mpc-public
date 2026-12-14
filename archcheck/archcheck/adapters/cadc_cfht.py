"""Adapter for CFHT MegaCam exposures at the Canadian Astronomy Data Centre (T14), authoritative.

Archive documentation: https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/en/doc/tap/
Endpoint used:        GET https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/argus/sync (TAP, ADQL, VOTable)
Tables:               caom2.Observation joined to caom2.Plane
Published rate limit: none published; 1 request/s, 1 at a time.

CADC (the Canadian Astronomy Data Centre) is CFHT's archive. So it is the
official source for MegaCam (on the MegaPrime instrument). Each raw exposure
(calibration level 1) is one Observation with one Plane.

What the live service showed (2026-12-09; see the cassette README):

* ``time_bounds_lower`` and ``time_bounds_upper`` are MJDs. Their difference
  equals ``time_exposure``, in seconds. The adapter declares START, UTC and MJD
  format. This was checked on 2026-12-14 against the raw headers of
  1605920o, 1605921o and 1605958o: ``TIMESYS = 'UTC'``, ``time_bounds_lower``
  equals ``MJD-OBS`` ("at start of observation") and ``time_exposure`` equals
  ``EXPTIME``. TAP writes ``MJD-OBS = 56309.5486600`` as ``56309.54866``: the
  missing digits are trailing zeros, not lost precision.
* ``position_bounds`` is the outline of the whole mosaic, written
  ``polygon ra1 dec1 ra2 dec2 ...``. The outline includes the gaps between
  chips, so a position in a gap counts as covered. That is a field-level
  check (``coverage_level = "field"``). Any other kind of outline is an API
  error, so the result is UNVERIFIED.
* Sky images have ``type = 'OBJECT'``. Many are marked ``intent =
  'calibration'`` (standard-star fields, for example). They are real images
  of the sky, so the query does not filter on ``intent``. Flats and biases
  have other types and are left out.
* ``dataRelease`` is the date when the images become public. It is kept in
  ``extra``.
* Raw exposures last up to at least 1984 s (2582316o), so ``max_exptime_s``
  is 3600 s.

The query asks for raw sky exposures that start in the window and whose
outline meets a circle around the region. So every exposure whose field
touches the region is returned.

T14 is the obscode of CFHT alone, so this source can reject (README rule 2).
Only MegaCam is asked for, so a T14 observation from WIRCam or SITELLE gets
REJECT; this known limit is in the README and TODO.md.
CFHT observations reported under 568, the older code for all of Maunakea, are
refused by the MPC before archcheck is called (README rule 12). There is no
fallback: SSOIS mid-times for MegaCam are up to 2 s earlier than the
header mid-times, so it could confirm a wrong time (TODO.md).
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
# The units the code relies on, as the VOTable states them.
UNITS = {"time_bounds_lower": "d", "time_exposure": "s"}
MIN_RADIUS_DEG = 1.0 / 3600.0  # INTERSECTS needs a circle of non-zero size


class CadcCfhtAdapter(ArchiveAdapter):
    """Raw CFHT MegaCam sky exposures from CADC's CAOM tables through TAP."""

    name: ClassVar[str] = "cadc_cfht"
    obscodes: ClassVar[frozenset[str]] = frozenset({"T14"})
    time_scale = "UTC"
    time_convention = "START"
    time_format = "mjd"

    max_rows_per_query: ClassVar[int] = 5_000
    max_region_deg: ClassVar[float] = 6.0
    max_exptime_s: ClassVar[float] = 3600.0  # 2582316o lasted 1984 s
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
            "AND o.type = 'OBJECT' AND p.calibrationLevel = 1 "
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
            units=UNITS,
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
        if not 0.0 < exptime <= self.max_exptime_s:
            # A longer exposure would fall outside the planned window. A zero
            # one would make its start, middle and end the same time, so a
            # start time would match as a mid-time.
            raise ArchiveAPIError(
                f"CADC row {obs_id} has exposure time {exptime} s. Expected a"
                f" positive value up to {self.max_exptime_s} s."
            )
        if not row["productID"]:
            raise ArchiveAPIError(f"CADC row {obs_id} has no productID")
        return self.exposure(
            exposure_id=row["productID"],
            time_native=repr(start),  # the MJD as a float, unconverted
            exptime_s=exptime,
            coverage=self.area(_polygon(obs_id, row["position_bounds"] or "")),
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

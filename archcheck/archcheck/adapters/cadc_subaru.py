"""Adapter for Subaru HSC exposures at the Canadian Astronomy Data Centre (T09), fallback only.

Archive documentation: https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/en/doc/tap/
Endpoint used:        GET https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/argus/sync (TAP, ADQL, VOTable)
Tables:               caom2.Observation joined to caom2.Plane, collection SUBARU
Published rate limit: none published; 1 request/s, 1 at a time.

The official archive of the Subaru Telescope is SMOKA, in Japan
(``smoka_hsc``). CADC holds a copy of a part of SMOKA's list of exposures. So
this source is a fallback: it can confirm, and it never rejects.

What the live service showed (2026-12-30; see the cassette README and
``docs/subaru/README.md``):

* The copy ends. It has 28,322 rows for Hyper Suprime-Cam (HSC), from
  2014-03-25 to 2016-06-02, and was last changed on 2018-04-24. Some exposures
  inside these dates are missing, for example at the COSMOS field.
* ``time_bounds_lower`` is the start of the exposure as an MJD in UTC. For 99 of
  99 exposures of 2015-05-20 it equals the start time in SMOKA's list. The
  start in SMOKA's list is the raw header's ``UT-STR``.
* ``time_exposure`` is the exposure time in seconds.
* ``position_bounds`` is a square around the telescope pointing, 0.88 degrees to
  each side. It is not the outline of the camera: its corners are 1.25 degrees
  from the centre, where HSC has no CCD. So the adapter takes only the centre
  of the square, and uses the measured field circle (``hsc_field``).
* ``productID`` is SMOKA's name of the exposure, for example ``HSCA030244XX``.
  "XX" stands for the number of the CCD file.
* Sky images have ``type`` OBJECT or STANDARD_STAR. Focus, flat, dark and bias
  frames have other types and are left out by the query. So a new type would not be
  noticed, and neither would a row without ``position_bounds``. The copy has not
  changed since 2018, and a fallback only confirms. Frames whose target is called TEST are
  left out too, and so are frames with an exposure time of 0 s. ``smoka_hsc`` uses
  the same rules.

SSOIS, another service at CADC, lists newer HSC exposures. It is not used for
T09, because its HSC times are wrong by up to 59 s
(``docs/subaru/README.md``).

Only HSC is asked for. Older Subaru cameras, for example Suprime-Cam, are not
checked.
"""

from __future__ import annotations

import math
from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    ResultTruncated,
    SkyRegion,
    TimeWindow,
)
from archcheck.adapters.hsc_field import FIELD_RADIUS_DEG, field_footprint
from archcheck.adapters.tap import tap_query

TAP_URL = "https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/argus/sync"
COLUMNS = (
    "observationID",
    "productID",
    "time_bounds_lower",
    "time_exposure",
    "position_bounds",
    "target_name",
)
# The units the code relies on, as the VOTable states them.
UNITS = {"time_bounds_lower": "d", "time_exposure": "s"}
# CADC's square reaches 0.882 degrees from the pointing, and the field circle
# reaches 0.90. So the search circle is larger by the difference, and a little
# more. Without this, an exposure at the edge of the circle would not be found.
SQUARE_HALF_WIDTH_DEG = 0.88
SEARCH_PAD_DEG = FIELD_RADIUS_DEG - SQUARE_HALF_WIDTH_DEG + 0.005
# The shape of the square, in degrees: from the centre to a corner (1.248), and
# from a corner to the next one (1.764).
CORNER_DISTANCE_DEG = (1.24, 1.26)
SIDE_LENGTH_DEG = (1.755, 1.775)


class CadcSubaruAdapter(ArchiveAdapter):
    """HSC sky exposures from CADC's copy of SMOKA's list, through TAP."""

    name: ClassVar[str] = "cadc_subaru"
    obscodes: ClassVar[frozenset[str]] = frozenset({"T09"})
    time_scale = "UTC"
    time_convention = "START"
    time_format = "mjd"

    max_rows_per_query: ClassVar[int] = 5_000
    max_region_deg: ClassVar[float] = 3.0
    max_exptime_s: ClassVar[float] = 3600.0
    allowed_hosts: ClassVar[frozenset[str]] = frozenset(
        {"ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca"}
    )

    def build_query(self, window: TimeWindow, region: SkyRegion) -> str:
        """Return the ADQL for one bounded search (public so tests can check the bounds)."""
        return (
            "SELECT o.observationID, p.productID, p.time_bounds_lower, p.time_exposure, "
            "p.position_bounds, o.target_name "
            "FROM caom2.Observation o JOIN caom2.Plane p ON p.obsID = o.obsID "
            "WHERE o.collection = 'SUBARU' AND o.instrument_name = 'HSC' "
            "AND o.type IN ('OBJECT', 'STANDARD_STAR') "
            "AND (o.target_name IS NULL OR o.target_name <> 'TEST') "
            f"AND p.time_bounds_lower BETWEEN {window.start_mjd!r} AND {window.end_mjd!r} "
            f"AND INTERSECTS(CIRCLE('ICRS', {region.ra_deg!r}, {region.dec_deg!r}, "
            f"{region.radius_deg + SEARCH_PAD_DEG!r}), p.position_bounds) = 1"
        )

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        rows = tap_query(
            self.http,
            TAP_URL,
            self.build_query(window, region),
            columns=COLUMNS,
            max_rows=self.max_rows_per_query,
            service="CADC TAP",
            units=UNITS,
        )
        # Count before any row is left out. The base class counts again, but it would
        # not see that a full answer lost a row here.
        if len(rows) >= self.max_rows_per_query:
            raise ResultTruncated(
                f"{len(rows)} rows reached the limit of {self.max_rows_per_query}"
            )
        # No image was taken in 0 s. A missing value (None) stays, and is an error.
        return [row for row in rows if row["time_exposure"] != 0]

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        name = row["productID"]
        if not name:
            raise ArchiveAPIError(f"CADC row {row['observationID']} has no productID")
        try:
            start = float(row["time_bounds_lower"])
            exptime = float(row["time_exposure"])
        except (TypeError, ValueError) as exc:
            raise ArchiveAPIError(f"CADC row {name} has a missing or bad time") from exc
        if not 0.0 < exptime <= self.max_exptime_s:
            raise ArchiveAPIError(
                f"CADC row {name} has exposure time {exptime} s. Expected a"
                f" positive value up to {self.max_exptime_s} s."
            )
        return self.exposure(
            exposure_id=name,
            time_native=repr(start),  # the MJD as a float, unconverted
            exptime_s=exptime,
            coverage=self.area(
                field_footprint(*_centre(name, row["position_bounds"] or ""))
            ),
            extra={
                "observation_id": row["observationID"],
                "target_name": row["target_name"],
            },
        )


def _centre(name: str, text: str) -> tuple[float, float]:
    """Return the centre of CADC's square, which is the telescope pointing."""
    parts = text.split()
    if len(parts) != 9 or parts[0].lower() != "polygon":
        raise ArchiveAPIError(
            f"CADC row {name} has an outline that is not a square: {text[:80]!r}"
        )
    try:
        values = [math.radians(float(v)) for v in parts[1:]]
    except ValueError as exc:
        raise ArchiveAPIError(f"CADC row {name} has a non-numeric outline") from exc
    corners = [
        (math.cos(d) * math.cos(a), math.cos(d) * math.sin(a), math.sin(d))
        for a, d in zip(values[::2], values[1::2], strict=True)
    ]
    total = [sum(c[i] for c in corners) for i in range(3)]
    length = math.sqrt(sum(t * t for t in total))
    if not length > 0.0:  # also true for NaN
        raise ArchiveAPIError(f"CADC row {name} has an unusable outline")
    centre = (total[0] / length, total[1] / length, total[2] / length)
    # If the shape changed, its centre may not be the pointing any more, and the
    # search may miss exposures.
    for i, corner in enumerate(corners):
        for limits, other in (
            (CORNER_DISTANCE_DEG, centre),
            (SIDE_LENGTH_DEG, corners[i - 1]),
        ):
            distance = _angle_deg(corner, other)
            if not limits[0] <= distance <= limits[1]:
                raise ArchiveAPIError(
                    f"CADC row {name} has an outline that is not the usual square"
                    f" ({distance:.3f} degrees, expected {limits[0]} to {limits[1]})"
                )
    x, y, z = centre
    return math.degrees(math.atan2(y, x)) % 360.0, math.degrees(math.asin(z))


def _angle_deg(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    dot = sum(p * q for p, q in zip(a, b, strict=True))
    return math.degrees(math.acos(min(1.0, max(-1.0, dot))))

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
* **CADC's start time is wrong from 2017-01-01.** MegaCam got a faster readout
  on that day, and since then ``MJD-OBS`` (so also ``time_bounds_lower``) is
  about 2 to 3 s before the shutter opens. CFHT's event log says "start off by
  up to 6 secs". From about June 2017, the raw header gives the real times in
  ``SHUTOPEN`` and ``SHUTCLOS`` (UTC). So for each exposure from 2017 on, the
  adapter reads the start of the raw file (11.5 kB) and uses these times. The
  old time is kept as ``wrong_time``. If there are no shutter times (early
  2017), or the file is not public yet, the time is marked as unreliable
  (``time_error_s``). See the cassette README (2026-12-28).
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

import re
from datetime import datetime
from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    CredentialError,
    Exposure,
    Footprint,
    SkyRegion,
    TimeWindow,
    corners_to_footprint,
)
from archcheck.adapters.tap import tap_query
from archcheck.models import WrongTime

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
FILE_URL = "https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/data/pub/CFHT/"
# From this MJD (2017-01-01), MJD-OBS is before the real start.
WRONG_START_SINCE_MJD = 57754.0
MAX_START_ERROR_S = 6.0  # CFHT's event log: "start off by up to 6 secs"
# The header cards that are needed lie in the first 5 kB of the raw file.
HEADER_BYTES = 11_520
OLD_TIME_NOTE = (
    "it matches a time calculated from MJD-OBS, which is 2 to 3 s too early for MegaCam"
    " since 2017. Use the mean of SHUTOPEN and SHUTCLOS in the raw header"
)
NO_SHUTTER_NOTE = (
    "CFHT's start time for this exposure can be wrong by several seconds, and"
    " its header has no shutter times"
)
NO_HEADER_NOTE = (
    "CFHT's start time for this exposure can be wrong by several seconds, and"
    " its raw file, which holds the shutter times, is not public yet"
)
ISO_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+")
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
        # CADC redirects each file download to one of its storage sites. Three
        # are in its registry (.../reg/resource-caps, "minoc"). The last was seen
        # on 2026-12-28. A new one gives an API error that names it.
        {
            "ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca",
            "ws-cadc.canfar.net",
            "ws-uv.canfar.net",
            "ws-sf.canfar.net",
            "cadc-east-01.canfar.net",
        }
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Create the adapter. It remembers the shutter times that it has read."""
        super().__init__(*args, **kwargs)
        self._shutter: dict[str, tuple[str, float] | str] = {}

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
        times: dict[str, Any] = {
            "time_native": repr(start),  # the MJD as a float, unconverted
            "exptime_s": exptime,
        }
        if start >= WRONG_START_SINCE_MJD:
            shutter = self._shutter_times(row["productID"])
            if isinstance(shutter, str):
                times |= {"time_error_s": MAX_START_ERROR_S, "time_note": shutter}
            else:
                old = WrongTime(
                    time_native=repr(start),
                    time_format="mjd",
                    exptime_s=exptime,
                    note=OLD_TIME_NOTE,
                )
                times = {
                    "time_native": shutter[0],
                    "time_format": "isot",
                    "exptime_s": shutter[1],
                    "wrong_time": old,
                }
        return self.exposure(
            exposure_id=row["productID"],
            **times,
            coverage=self.area(_polygon(obs_id, row["position_bounds"] or "")),
            extra={
                "observation_id": obs_id,
                "data_release": row["dataRelease"],
                "proposal_id": row["proposal_id"],
            },
        )

    def _shutter_times(self, product_id: str) -> tuple[str, float] | str:
        """The opening time (UTC) and open duration in seconds, or why there are none.

        Every other failure is not caught, so it is reported like any other
        outage or API error.
        """
        if product_id not in self._shutter:
            try:
                header = self.http.request_text(
                    "GET",
                    f"{FILE_URL}{product_id}.fits.fz",
                    headers={"Range": f"bytes=0-{HEADER_BYTES - 1}"},
                )
            except CredentialError:  # HTTP 401: the file is not public
                return NO_HEADER_NOTE
            self._shutter[product_id] = _read_shutter(product_id, header)
        return self._shutter[product_id]


def _read_shutter(product_id: str, header: str) -> tuple[str, float] | str:
    cards = {
        c[:8].strip(): c[10:].split("/")[0].strip(" '")
        for c in (header[i : i + 80] for i in range(0, HEADER_BYTES, 80))
        if c[8:10] == "= "
    }
    if cards.get("FILENAME") != product_id:
        raise ArchiveAPIError(f"CADC sent no usable header for {product_id}")
    opened, closed = cards.get("SHUTOPEN", ""), cards.get("SHUTCLOS", "")
    if not (ISO_TIME.fullmatch(opened) and ISO_TIME.fullmatch(closed)):
        return NO_SHUTTER_NOTE  # early 2017: both are 0.0000
    try:
        span = datetime.fromisoformat(closed) - datetime.fromisoformat(opened)
        measured = float(cards.get("EXPTIME", "nan"))
    except ValueError:
        return NO_SHUTTER_NOTE
    # Stale or mixed-up shutter times must not be used.
    if not abs(span.total_seconds() - measured) <= 1.0:
        return NO_SHUTTER_NOTE
    return opened, span.total_seconds()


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

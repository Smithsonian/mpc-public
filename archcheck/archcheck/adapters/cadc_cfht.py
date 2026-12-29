"""Adapter for CFHT exposures at the Canadian Astronomy Data Centre (T14), authoritative.

Archive documentation: https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/en/doc/tap/
Endpoint used:        GET https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/argus/sync (TAP, ADQL, VOTable)
Tables:               caom2.Observation joined to caom2.Plane
Published rate limit: none published; 1 request/s, 1 at a time.

CADC (the Canadian Astronomy Data Centre) is CFHT's archive. So it is the
official source for T14. CADC calls MegaCam ``MegaPrime``. Each raw exposure
(calibration level 1) is one Observation with one Plane.

What the live service showed for MegaCam (2026-12-09; see the cassette README):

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

Other cameras (2026-12-29; the evidence is in ``docs/cfht/README.md``):

* The query asks for every CFHT camera. T14 is the obscode of CFHT alone, so
  an exposure from any camera must stop a REJECT.
* SITELLE has shutter times too, and they are used in the same way.
* CFH12K (until 2003-01-31): the start time comes from ``DATE-OBS`` and
  ``UTC-OBS`` in the raw header, because CADC's is wrong in early 2000. Its
  registry entry can only confirm.
* Any other camera (WIRCam, for example) can neither confirm nor reject. The
  same is true if CADC gives no outline, or one that is much too small.
* CADC hides some recent exposures. From 2024-08-01, the adapter also reads
  CFHT's own nightly list. An exposure that is only on that list can neither
  confirm nor reject.

CFHT observations reported under 568, the older code for all of Maunakea, are
refused by the MPC before archcheck is called (README rule 12). There is no
fallback: SSOIS mid-times for MegaCam are up to 2 s earlier than the
header mid-times, so it could confirm a wrong time (TODO.md).
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    CredentialError,
    Exposure,
    Footprint,
    ResultTruncated,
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
    "instrument_name",
    "time_bounds_lower",
    "time_bounds_upper",
    "time_exposure",
    "position_bounds",
    "position_bounds_size",
    "dataRelease",
    "proposal_id",
)
# The units the code relies on, as the VOTable states them.
UNITS = {"time_bounds_lower": "d", "time_bounds_upper": "d", "time_exposure": "s"}
# The cameras that can be checked fully: CADC's name, and the usual name.
CAMERAS = {
    "MegaPrime": "MegaCam",
    "SITELLE": "SITELLE",
    "CFH12K MOSAIC": "CFH12K",
}
# CFHT's own public list of the exposures of each night. It names exposures that
# CADC does not show. It holds MegaCam from semester 2024B on. It gives no positions.
CFHT_LIST_URL = "https://api.cfht.hawaii.edu/op/exposures/public"
CFHT_LIST_SINCE_MJD = 60523  # 2024-08-01
# Some outlines from before 2009 are much smaller than the camera's field: for
# each camera, the smallest size that is trusted (deg, corner to corner; the usual
# sizes are 0.85 and 1.4), and a radius (deg) that holds the whole field.
SMALL_OUTLINE = {"CFH12K MOSAIC": (0.75, 0.5), "MegaPrime": (1.2, 0.8)}
SMALL_OUTLINES_UNTIL_MJD = 54900.0  # 2009-03-10
# For any other camera, a reported time this close to the exposure, before its
# start or after its end, is not rejected.
# CADC's times for some old cameras are up to 169 s wrong. MegaCam's are not.
OTHER_CAMERA_MARGIN_S = 180.0
MEGACAM_MARGIN_S = 60.0
# A WIRCam file can hold several exposures. CADC does not count the time between
# them. It was 6 s (1605992o) to 16 s (839630o).
WIRCAM_GAP_S = 20.0
FILE_URL = "https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/data/pub/CFHT/"
# From this MJD (2017-01-01), MJD-OBS is before the real start.
WRONG_START_SINCE_MJD = 57754.0
MAX_START_ERROR_S = 6.0  # CFHT's event log: "start off by up to 6 secs"
# The header cards that are needed lie in the first 5 kB of the raw file.
HEADER_BYTES = 11_520
OLD_TIME_NOTE = (
    "it matches a time calculated from MJD-OBS, which is 1 to 3 s too early for {}."
    " Use the mean of SHUTOPEN and SHUTCLOS in the raw header"
)
NO_SHUTTER_NOTE = (
    "CFHT's start time for this exposure can be wrong by several seconds, and"
    " its header has no shutter times"
)
NO_HEADER_NOTE = (
    "CFHT's start time for this exposure can be wrong by several seconds, and"
    " its raw file, which holds the shutter times, is not public yet"
)
NO_START_NOTE = (
    "CADC's start time for this exposure can be wrong by minutes, and its raw"
    " header has no usable start time"
)
MIXED_TIMES_NOTE = "CFHT's own times for this exposure do not agree with each other"
# CFH12K was used until 2003-01-31. For some of its exposures (early 2000), CADC
# gives the time when the file was made. That can be after the exposure ended.
CFH12K_LAST_MJD = 52671.0
CFH12K_MAX_START_ERROR_S = 3600.0
# CFH12K wrote dates as 2000-01-01, and for a few weeks as 2000/03/29.
DATE_CARD = re.compile(r"(\d{4})[-/](\d\d)[-/](\d\d)")
TIME_CARD = re.compile(r"(\d\d?)(:\d\d:\d\d(?:\.\d+)?)")
# SITELLE writes hours before 10 with one digit.
ISO_TIME = re.compile(r"(\d{4}-\d\d-\d\dT)(\d\d?)(:\d\d:\d\d\.\d+)")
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
    # Keep an exposure whose start at CADC may be too late (see _query).
    window_slack_s: ClassVar[float] = CFH12K_MAX_START_ERROR_S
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
            "api.cfht.hawaii.edu",
        }
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Create the adapter. It remembers the shutter times that it has read."""
        super().__init__(*args, **kwargs)
        self._shutter: dict[str, tuple[str, float] | str] = {}

    def build_query(self, window: TimeWindow, region: SkyRegion) -> str:
        """Return the ADQL for one bounded search (public so tests can check the bounds)."""
        radius = max(region.radius_deg, MIN_RADIUS_DEG)
        where = f"'ICRS', {region.ra_deg!r}, {region.dec_deg!r}"
        small = ""
        if window.start_mjd < SMALL_OUTLINES_UNTIL_MJD:
            small = "".join(
                f"OR (o.instrument_name = '{name}' AND p.position_bounds_size < {least} "
                f"AND INTERSECTS(CIRCLE({where}, {radius + whole!r}), "
                "p.position_bounds) = 1) "
                for name, (least, whole) in SMALL_OUTLINE.items()
            )
        return (
            "SELECT o.observationID, p.productID, o.instrument_name, "
            "p.time_bounds_lower, p.time_bounds_upper, p.time_exposure, "
            "p.position_bounds, p.position_bounds_size, p.dataRelease, o.proposal_id "
            "FROM caom2.Observation o JOIN caom2.Plane p ON p.obsID = o.obsID "
            "WHERE o.collection = 'CFHT' "
            "AND o.type IN ('OBJECT', 'STARING OBJECT', 'SCIENCE') "
            "AND p.calibrationLevel = 1 "
            f"AND p.time_bounds_lower BETWEEN {window.start_mjd!r} AND {window.end_mjd!r} "
            "AND (p.position_bounds IS NULL OR "
            f"{small.removeprefix('OR ') + 'OR ' if small else ''}"
            f"INTERSECTS(CIRCLE({where}, {radius!r}), p.position_bounds) = 1)"
        )

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        # CADC's start may be later than the real start.
        late = OTHER_CAMERA_MARGIN_S
        if window.start_mjd < CFH12K_LAST_MJD:
            late = CFH12K_MAX_START_ERROR_S
        search = TimeWindow(
            start_mjd=window.start_mjd, end_mjd=window.end_mjd + late / 86400.0
        )
        rows = tap_query(
            self.http,
            TAP_URL,
            self.build_query(search, region),
            columns=COLUMNS,
            max_rows=self.max_rows_per_query,
            service="CADC TAP",
            units=UNITS,
        )
        if window.end_mjd >= CFHT_LIST_SINCE_MJD:
            rows += self._not_at_cadc(window)
        return rows

    def _not_at_cadc(self, window: TimeWindow) -> list[dict[str, Any]]:
        """The exposures on CFHT's own list that CADC does not show.

        CADC hides some exposures from the public, for a year or longer. Many of
        them are from asteroid programmes. Without this check, a real
        observation from such an exposure would be rejected.
        """
        listed: dict[str, dict[str, Any]] = {}
        # CFHT names a night by the date in Hawaii when it begins. That is the
        # day before the UTC date.
        for day in range(int(window.start_mjd) - 1, int(window.end_mjd)):
            night = str(date(1858, 11, 17) + timedelta(days=day))
            answer = self.http.request_json(
                "POST", CFHT_LIST_URL, json_body={"observationNight": night}
            )
            try:
                for e in answer["exposure"]:
                    row = _listed_row(e)
                    if window.start_mjd <= row["time_bounds_lower"] <= window.end_mjd:
                        listed[row["observationID"]] = row
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                raise ArchiveAPIError(
                    f"CFHT's exposure list for {night} cannot be read"
                ) from exc
        if not listed:
            return []
        shown = tap_query(
            self.http,
            TAP_URL,
            "SELECT o.observationID FROM caom2.Observation o "
            "JOIN caom2.Plane p ON p.obsID = o.obsID WHERE o.collection = 'CFHT' "
            f"AND p.time_bounds_lower BETWEEN {window.start_mjd - 0.001!r} "
            f"AND {window.end_mjd + 0.001!r}",
            columns=("observationID",),
            max_rows=self.max_rows_per_query,
            service="CADC TAP",
        )
        if len(shown) >= self.max_rows_per_query:
            raise ResultTruncated("CADC's list of exposures reached the row limit")
        for r in shown:
            listed.pop(r["observationID"], None)
        return list(listed.values())

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        obs_id = row["observationID"]
        camera = CAMERAS.get(row["instrument_name"] or "")
        if (
            camera is None
            or not row["position_bounds"]
            or _is_small(row)
            or not (row["productID"] or "o").endswith("o")  # "x": a SITELLE test frame
        ):
            return self._cannot_check(row)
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
        if camera == "CFH12K":
            try:
                header = self._header(row["productID"], ".fits")
                begin = _read_start(row["productID"], header)
            except CredentialError:  # the file cannot be read by the public
                begin = None
            if begin is None:
                times |= {
                    "time_error_s": CFH12K_MAX_START_ERROR_S,
                    "time_note": NO_START_NOTE,
                }
            else:
                times |= {"time_native": begin, "time_format": "isot"}
        elif camera == "SITELLE" or start >= WRONG_START_SINCE_MJD:
            shutter = self._shutter_times(row["productID"])
            if isinstance(shutter, str):
                times |= {"time_error_s": MAX_START_ERROR_S, "time_note": shutter}
            elif not -1.0 <= (late := _seconds_after(start, shutter[0])) <= 10.0:
                # 2711627o (SITELLE): the shutter opened 112 s before UTC-OBS.
                times |= {
                    "time_error_s": abs(late) + MAX_START_ERROR_S,
                    "time_note": MIXED_TIMES_NOTE,
                }
            else:
                old = WrongTime(
                    time_native=repr(start),
                    time_format="mjd",
                    exptime_s=exptime,
                    note=OLD_TIME_NOTE.format(camera),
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
            extra=_extra(row),
        )

    def _cannot_check(self, row: dict[str, Any]) -> Exposure:
        """An exposure that can neither confirm nor reject an observation.

        The camera's times are not known well enough, or CADC does not say
        where the telescope pointed. An observation at that time (and at that
        place, if it is known) may be real, so it must not be rejected.
        """
        name = row["instrument_name"] or "unknown"
        try:
            start = float(row["time_bounds_lower"])
            end = float(row["time_bounds_upper"] or start)
            exptime = float(row["time_exposure"] or 0.0)
        except (TypeError, ValueError) as exc:
            raise ArchiveAPIError(
                f"CADC row {row['observationID']} has a missing or bad time"
            ) from exc
        span = max((end - start) * 86400.0, exptime)
        margin = OTHER_CAMERA_MARGIN_S
        if name in ("MegaPrime", "megacam"):  # CADC's name, and the name in CFHT's list
            margin = MEGACAM_MARGIN_S
        elif name == "CFH12K MOSAIC":
            margin = CFH12K_MAX_START_ERROR_S
        if name == "WIRCam":
            parts = max(1, round(span / exptime)) if exptime > 0 else 1
            span += parts * WIRCAM_GAP_S
        if row["position_bounds"] and _is_small(row):
            box = _polygon(row["observationID"], row["position_bounds"])
            # The small outline is in the middle of the field.
            middle = _middle(box.vertices)
            radius = SMALL_OUTLINE[name][1]
            outline = Footprint(kind="circle", center=middle, radius_deg=radius)
            note = "CADC's outline of it is too small, so the field is not known"
        elif row["position_bounds"]:
            outline = _polygon(row["observationID"], row["position_bounds"])
            note = f"archcheck cannot check the times of CFHT's camera {name} yet"
        else:
            outline = Footprint(kind="circle", center=(0.0, 0.0), radius_deg=180.0)
            note = "CADC does not say where CFHT pointed for this exposure"
            if row.get("not_at_cadc"):
                note = "CADC does not show this exposure to the public"
        exposure_id = row["productID"] or row["observationID"]
        return self.exposure(
            exposure_id=exposure_id,
            time_native=repr(start),
            exptime_s=span,
            time_error_s=span / 2.0 + margin,
            time_note=(
                f"CFHT took exposure {exposure_id} ({name}) at about the reported"
                f" time, but {note}"
            ),
            coverage=self.area(outline),
            extra=_extra(row),
        )

    def _shutter_times(self, product_id: str) -> tuple[str, float] | str:
        """The opening time (UTC) and open duration in seconds, or why there are none.

        Every other failure is not caught, so it is reported like any other
        outage or API error.
        """
        if product_id not in self._shutter:
            try:
                header = self._header(product_id, ".fits.fz")
            except CredentialError:  # HTTP 401: the file is not public
                return NO_HEADER_NOTE
            self._shutter[product_id] = _read_shutter(product_id, header)
        return self._shutter[product_id]

    def _header(self, product_id: str, suffix: str) -> str:
        """The first part of the raw file, which holds the header cards."""
        return self.http.request_text(
            "GET",
            f"{FILE_URL}{product_id}{suffix}",
            headers={"Range": f"bytes=0-{HEADER_BYTES - 1}"},
        )


def _listed_row(e: dict[str, Any]) -> dict[str, Any]:
    """Write one entry of CFHT's list as a CADC row that has no outline."""
    status = e["exposure_status"]
    # Milliseconds since 1970-01-01, in UTC. MJD 40587 is that day.
    start = 40587.0 + int(status["read_obs_date_millis"]) / 86_400_000
    # Bias frames have no exposure time.
    exptime = status["exposure_time"].get("exposure_time_ms", 0) / 1000.0
    camera = next((k[:-7] for k in status if k.endswith("_status")), "unknown camera")
    return {
        "observationID": str(e["obsid"]),
        "productID": f"{e['obsid']}o",
        "instrument_name": camera,
        "time_bounds_lower": start,
        "time_bounds_upper": start + exptime / 86400.0,
        "time_exposure": exptime,
        "position_bounds": None,
        "dataRelease": None,
        "proposal_id": e.get("prg_run_id"),
        "not_at_cadc": True,
    }


def _extra(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "observation_id": row["observationID"],
        "data_release": row["dataRelease"],
        "proposal_id": row["proposal_id"],
        "instrument": row["instrument_name"],
    }


def _is_small(row: dict[str, Any]) -> bool:
    """Is CADC's outline much smaller than the camera's field?"""
    if row["instrument_name"] not in SMALL_OUTLINE:
        return False
    try:
        size = float(row["position_bounds_size"])
    except (TypeError, ValueError):
        return True  # not known, so not trusted
    return size < SMALL_OUTLINE[row["instrument_name"]][0]


def _middle(vertices: tuple[tuple[float, float], ...]) -> tuple[float, float]:
    ra0 = vertices[0][0]
    ras = [(ra - ra0 + 180.0) % 360.0 - 180.0 for ra, _ in vertices]
    decs = [dec for _, dec in vertices]
    return (ra0 + sum(ras) / len(ras)) % 360.0, sum(decs) / len(decs)


def _seconds_after(mjd: float, isot: str) -> float:
    """How long after ``mjd`` the time ``isot`` is. Both are UTC."""
    since = datetime.fromisoformat(isot) - datetime(1858, 11, 17)
    return since.total_seconds() - mjd * 86400.0


def _read_start(product_id: str, header: str) -> str | None:
    """CFH12K's start time from DATE-OBS and UTC-OBS, or None."""
    cards = _cards(product_id, header)
    day = DATE_CARD.fullmatch(cards.get("DATE-OBS", ""))
    clock = TIME_CARD.fullmatch(cards.get("UTC-OBS", ""))
    if not day or not clock:
        return None
    return f"{day[1]}-{day[2]}-{day[3]}T{clock[1]:0>2}{clock[2]}"


def _cards(product_id: str, header: str) -> dict[str, str]:
    cards = {
        c[:8].strip(): c[10:].split(" /")[0].strip(" '")
        for c in (header[i : i + 80] for i in range(0, HEADER_BYTES, 80))
        if c[8:10] == "= "
    }
    if cards.get("FILENAME") != product_id:
        raise ArchiveAPIError(f"CADC sent no usable header for {product_id}")
    return cards


def _read_shutter(product_id: str, header: str) -> tuple[str, float] | str:
    cards = _cards(product_id, header)
    found = [ISO_TIME.fullmatch(cards.get(k, "")) for k in ("SHUTOPEN", "SHUTCLOS")]
    if not all(found):
        return NO_SHUTTER_NOTE  # early 2017: both are 0.0000
    opened, closed = (f"{m[1]}{m[2]:0>2}{m[3]}" for m in found if m)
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

"""Time-scale handling and mid-time classification.

The MPC requires reported times to be the UTC mid-time of the exposure.
Archives report times in their own time scale (UTC, TAI, TT, TDB). They also use
their own convention: the time is either the exposure start or the mid-time.
This module is the only place where these times are converted.

Matching uses TAI MJD floats. TAI has no leap seconds, so intervals
that cross a leap second are correct. For TESS images we first undo the
barycentric correction and convert the spacecraft time from TDB to UTC.

A time that does not exist, for example 09:58:99, or 23:59:60 on a day
without a leap second, is refused. astropy only warns about it, and would
read it as a later time.

A time difference equal to the tolerance counts as a match. Float MJDs are
exact to about 1 microsecond, so the comparison allows ``TOLERANCE_GUARD_S``
(10 microseconds) more.

Functions that take many times convert them in one astropy call. One astropy
``Time`` per value costs about 56 microseconds, so a loop over 25,000 rows
takes more than a second.
"""

from __future__ import annotations

import math
import re
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import numpy as np
from astropy.time import Time, TimeDelta

from archcheck.models import Exposure, TimeMatch, TimeWindow

SECONDS_PER_DAY = 86400.0
TOLERANCE_GUARD_S = 1e-5

# A complete ISO date and time. astropy fills in a missing hour, minute or
# second with zeros, and reads 09:58:4 as 09:58:04.
COMPLETE_ISO_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z?"
)


def _read_times(values: Sequence[Any], **kwargs: Any) -> Time:
    """Read ISO times with astropy.

    Raises:
        ValueError: if a time is not complete, or does not exist.
    """
    for v in values:
        if isinstance(v, str) and not COMPLETE_ISO_TIME.fullmatch(v):
            raise ValueError(f"an ISO time must be YYYY-MM-DDTHH:MM:SS[.sss]: {v!r}")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        t = Time(list(values), **kwargs)
    for w in caught:
        if "after end of day" in str(w.message):
            raise ValueError(f"a time does not exist (for example 09:58:99): {values}")
        warnings.warn_explicit(w.message, w.category, w.filename, w.lineno)
    return t


@dataclass(frozen=True)
class ExposureTimes:
    """Start and mid of one exposure, in UTC ISO and TAI MJD."""

    start_utc: str
    mid_utc: str
    start_tai_mjd: float
    mid_tai_mjd: float
    exptime_s: float


def parse_utc(value: str | float) -> float:
    """Return the MJD(UTC) of a reported UTC time: an ISO string or an MJD float."""
    return parse_utc_many([value])[0]


def parse_utc_many(values: Sequence[str | float]) -> list[float]:
    """Return the MJD(UTC) of many reported UTC times, in input order.

    Each time is an ISO 8601 string (an ADES ``obsTime`` ending in "Z" is
    fine) or an MJD float. Each kind is converted in one call. An ISO time
    must be complete, down to two digits of seconds.
    """
    if any(isinstance(v, bool | np.bool_) for v in values):
        raise ValueError("a time cannot be True or False")
    mjd: list[float] = [0.0] * len(values)
    is_mjd = [isinstance(v, float | int) for v in values]
    for want_mjd in (True, False):
        idx = [i for i, m in enumerate(is_mjd) if m is want_mjd]
        if not idx:
            continue
        picked = [values[i] for i in idx]
        t = (
            Time(np.array(picked, dtype=float), format="mjd", scale="utc")
            if want_mjd
            else _read_times(picked, scale="utc")
        )
        for i, m in zip(idx, t.mjd, strict=True):
            mjd[i] = float(m)
    return mjd


def utc_mjd_to_tai_mjd(mjd_utc: float) -> float:
    """Convert an MJD(UTC) to MJD(TAI)."""
    return float(Time(mjd_utc, format="mjd", scale="utc").tai.mjd)


def utc_mjd_to_scale(
    mjd_utc: float, scale: Literal["UTC", "TAI", "TT", "TDB"]
) -> float:
    """Convert an MJD(UTC) to an MJD in ``scale``.

    Adapters use this to send a query window in the archive's own time scale.
    """
    t = Time(mjd_utc, format="mjd", scale="utc")
    return float(getattr(t, scale.lower()).mjd)


def utc_mjd_to_isot(mjd_utc: float) -> str:
    """Write an MJD(UTC) as an ISO 8601 string, without a time zone."""
    return str(Time(mjd_utc, format="mjd", scale="utc").isot)


def tess_ffi_times(header: Mapping[str, Any]) -> tuple[float, float]:
    """Return the UTC mid-time (MJD) and elapsed seconds of one SPOC full frame image.

    Read extension 1. TSTART and TSTOP include the light travel correction
    for the reference pixel. DATE-OBS and DATE-END still include it too.
    The detector readout offset is already applied (TESS DRN 30, section 2.1).
    EXPOSURE excludes dead time, so use TELAPSE for the duration.
    """
    expected = {
        "TIMESYS": "TDB",
        "TIMEREF": "SOLARSYSTEM",
        "TASSIGN": "SPACECRAFT",
        "TIMEUNIT": "d",
        "BJDREFI": 2457000,
        "BJDREFF": 0.0,
    }
    for key, value in expected.items():
        if header.get(key) != value:
            raise ValueError(f"TESS image requires {key} = {value}")
    try:
        start, stop, correction, elapsed = (
            float(header[k]) for k in ("TSTART", "TSTOP", "BARYCORR", "TELAPSE")
        )
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError("missing or invalid TESS image time") from exc
    if not all(map(math.isfinite, (start, stop, correction, elapsed))):
        raise ValueError("non-finite TESS image time")
    # The light travel time across one astronomical unit is about 499 s.
    if abs(correction) * SECONDS_PER_DAY > 600.0:
        raise ValueError("implausible TESS BARYCORR")
    # The barycentric correction can change slightly during one cadence.
    duration = elapsed * SECONDS_PER_DAY
    span = (stop - start) * SECONDS_PER_DAY
    if start >= stop or duration <= 0 or abs(span - duration) > 1.0:
        raise ValueError("inconsistent TESS time bounds and TELAPSE")
    mid = (start + stop) / 2 - correction
    time = Time(header["BJDREFI"], mid, format="jd", scale="tdb")
    return float(time.utc.mjd), duration


def tess_filename_bounds(window: TimeWindow) -> tuple[str, str]:
    """Return inclusive UTC filename limits (YYYYDDDHHMMSS), rounded outwards.

    The filename clock can differ from the start in the header. Include a
    minute on each side, then check the actual starts using the headers.
    """
    if window.start_mjd > window.end_mjd:
        raise ValueError("reversed TESS start window")
    bounds = Time([window.start_mjd, window.end_mjd], format="mjd", scale="utc")
    padded = bounds + TimeDelta([-60, 60], format="sec")
    # Remove MJD rounding noise at exact seconds. Keep leap seconds in UTC.
    padded.precision = 6
    start, end = padded
    if not end.yday.endswith(".000000"):
        end += TimeDelta(1, format="sec")
    return start.strftime("%Y%j%H%M%S"), end.strftime("%Y%j%H%M%S")


def tess_index_dates(window: TimeWindow) -> list[tuple[int, int, int]]:
    """List UTC (year, day of year, hour) entries for the TESS filename index."""
    hour, last = (
        datetime.strptime(t[:9], "%Y%j%H").replace(tzinfo=UTC)
        for t in tess_filename_bounds(window)
    )
    entries = []
    while hour <= last:
        entries.append((hour.year, hour.timetuple().tm_yday, hour.hour))
        hour += timedelta(hours=1)
    return entries


def _start_mid_tai(exposures: Sequence[Exposure]) -> tuple[np.ndarray, np.ndarray]:
    """Return the start and mid of each exposure, as TAI MJD arrays.

    Raises:
        ValueError: if a native time cannot be read.
    """
    tai = np.empty(len(exposures))
    kinds: dict[tuple[str, str], list[int]] = {}
    for i, e in enumerate(exposures):
        if e.time_format == "btjd":
            # BTJD includes a light travel term that differs between files.
            # Retain TSTART as written, but use both endpoints for the mid-time.
            clock = e.extra.get("clock")
            if (
                not isinstance(clock, dict)
                or e.time_scale != "TDB"
                or e.time_convention != "START"
            ):
                raise ValueError("TESS BTJD needs the science header and a TDB start")
            mid, elapsed = tess_ffi_times(clock)
            if float(e.time_native) != clock["TSTART"] or elapsed != e.exptime_s:
                raise ValueError("TESS clock does not match the exposure")
            start_tai = utc_mjd_to_tai_mjd(mid) - elapsed / (2 * SECONDS_PER_DAY)
            stamp = e.exposure_id.rsplit("/", 1)[-1][4:17]
            if len(stamp) != 13 or not stamp.isdigit():
                raise ValueError("missing TESS filename timestamp")
            by_name = Time.strptime(stamp, "%Y%j%H%M%S", scale="utc")
            if abs(start_tai - by_name.tai.mjd) * SECONDS_PER_DAY > 60:
                raise ValueError(
                    "TESS start differs from filename by more than a minute"
                )
            tai[i] = start_tai
        else:
            kinds.setdefault((e.time_format, e.time_scale.lower()), []).append(i)
    for (fmt, scale), idx in kinds.items():
        values = [exposures[i].time_native for i in idx]
        if fmt == "mjd":
            t = Time(np.array(values, dtype=float), format="mjd", scale=scale)
        else:
            t = _read_times(values, format="isot", scale=scale)
        tai[idx] = t.tai.mjd
    half = np.array([e.exptime_s for e in exposures]) / 2.0 / SECONDS_PER_DAY
    is_start = np.array([e.time_convention == "START" for e in exposures], dtype=bool)
    start = np.where(is_start, tai, tai - half)
    return start, start + half


def start_utc_mjd(exposures: Sequence[Exposure]) -> np.ndarray:
    """Return the UTC start of each exposure as an MJD array.

    Raises:
        ValueError: if a native time cannot be read.
    """
    if not exposures:
        return np.empty(0)
    start_tai, _ = _start_mid_tai(exposures)
    return np.asarray(Time(start_tai, format="mjd", scale="tai").utc.mjd, dtype=float)


def exposure_times_many(exposures: Sequence[Exposure]) -> list[ExposureTimes]:
    """Convert the native times of many exposures to UTC start and mid, in one call."""
    if not exposures:
        return []
    start_tai, mid_tai = _start_mid_tai(exposures)
    start_utc = Time(start_tai, format="mjd", scale="tai").utc.isot
    mid_utc = Time(mid_tai, format="mjd", scale="tai").utc.isot
    return [
        ExposureTimes(str(s), str(m), float(st), float(mt), e.exptime_s)
        for e, s, m, st, mt in zip(
            exposures, start_utc, mid_utc, start_tai, mid_tai, strict=True
        )
    ]


def classify(
    reported_tai_mjd: float, times: ExposureTimes, tolerance_s: float
) -> tuple[TimeMatch, float]:
    """Classify a reported time against one exposure.

    Args:
        reported_tai_mjd: Reported time, converted to MJD(TAI).
        times: The exposure's start and mid.
        tolerance_s: How close counts as a match.

    Returns:
        The match type and the offset from mid-time in seconds (reported minus mid).
    """
    offset_mid = (reported_tai_mjd - times.mid_tai_mjd) * SECONDS_PER_DAY
    offset_start = (reported_tai_mjd - times.start_tai_mjd) * SECONDS_PER_DAY
    offset_end = offset_start - times.exptime_s
    limit = tolerance_s + TOLERANCE_GUARD_S
    if abs(offset_mid) <= limit:
        return TimeMatch.MID, offset_mid
    if abs(offset_start) <= limit:
        return TimeMatch.START, offset_mid
    if abs(offset_end) <= limit:
        return TimeMatch.END, offset_mid
    if 0.0 <= offset_start <= times.exptime_s:
        return TimeMatch.IN_WINDOW, offset_mid
    return TimeMatch.OUTSIDE, offset_mid


def timescale_hint(offset_from_mid_s: float, mjd_utc: float, tolerance_s: float) -> str:
    """Name the time-scale mistake that probably caused an offset, or return ''."""
    t = Time(mjd_utc, format="mjd", scale="utc")
    tai_utc = float((t.tai.mjd - t.mjd) * SECONDS_PER_DAY)
    tt_utc = tai_utc + 32.184
    for label, delta in (("TAI", tai_utc), ("TT", tt_utc)):
        if abs(offset_from_mid_s - delta) <= tolerance_s:
            return f"reported time looks like {label} rather than UTC (offset {offset_from_mid_s:+.1f} s)"
    return ""

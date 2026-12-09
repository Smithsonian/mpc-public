"""Time-scale handling and mid-time classification.

The MPC requires reported times to be the UTC mid-time of the exposure.
Archives report times in their own time scale (UTC, TAI, TT). They also use
their own convention: the time is either the exposure start or the mid-time.
This module is the only place where these times are converted.

All arithmetic uses TAI MJD floats. TAI has no leap seconds, so intervals
that cross a leap second are correct.
"""

from __future__ import annotations

from dataclasses import dataclass

from astropy.time import Time

from archcheck.models import Exposure, TimeMatch

SECONDS_PER_DAY = 86400.0


@dataclass(frozen=True)
class ExposureTimes:
    """Start and mid of one exposure, in UTC ISO and TAI MJD."""

    start_utc: str
    mid_utc: str
    start_tai_mjd: float
    mid_tai_mjd: float
    exptime_s: float


def parse_utc(value: str | float) -> tuple[str, float]:
    """Parse a reported UTC time (ISO string or MJD float).

    Returns:
        The normalised ISO string and the MJD in UTC.
    """
    t = (
        Time(value, format="mjd", scale="utc")
        if isinstance(value, float | int)
        else Time(value, scale="utc")
    )
    return t.isot, float(t.mjd)


def utc_mjd_to_tai_mjd(mjd_utc: float) -> float:
    """Convert an MJD(UTC) to MJD(TAI)."""
    return float(Time(mjd_utc, format="mjd", scale="utc").tai.mjd)


def exposure_times(exposure: Exposure) -> ExposureTimes:
    """Convert an exposure's native time to UTC start and mid."""
    t = Time(exposure.time_native, scale=exposure.time_scale.lower())
    half = exposure.exptime_s / 2.0 / SECONDS_PER_DAY
    tai = float(t.tai.mjd)
    if exposure.time_convention == "START":
        start_tai, mid_tai = tai, tai + half
    else:
        start_tai, mid_tai = tai - half, tai
    start_utc = Time(start_tai, format="mjd", scale="tai").utc.isot
    mid_utc = Time(mid_tai, format="mjd", scale="tai").utc.isot
    return ExposureTimes(start_utc, mid_utc, start_tai, mid_tai, exposure.exptime_s)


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
    if abs(offset_mid) <= tolerance_s:
        return TimeMatch.MID, offset_mid
    if abs(offset_start) <= tolerance_s:
        return TimeMatch.START, offset_mid
    if abs(offset_end) <= tolerance_s:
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

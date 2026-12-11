"""Time-scale handling and mid-time classification.

The MPC requires reported times to be the UTC mid-time of the exposure.
Archives report times in their own time scale (UTC, TAI, TT). They also use
their own convention: the time is either the exposure start or the mid-time.
This module is the only place where these times are converted.

All arithmetic uses TAI MJD floats. TAI has no leap seconds, so intervals
that cross a leap second are correct.

Functions that take many times convert them in one astropy call. One astropy
``Time`` per value costs about 56 microseconds, so a loop over 25,000 rows
takes more than a second.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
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


def parse_utc_many(values: Sequence[str | float]) -> tuple[list[str], list[float]]:
    """Parse many reported UTC times (ISO strings or MJD floats) in one call.

    Returns:
        The normalised ISO strings and the MJDs in UTC, in input order.
    """
    is_mjd = [isinstance(v, float | int) for v in values]
    iso: list[str] = [""] * len(values)
    mjd: list[float] = [0.0] * len(values)
    for want_mjd in (True, False):
        idx = [i for i, m in enumerate(is_mjd) if m is want_mjd]
        if not idx:
            continue
        picked = [values[i] for i in idx]
        t = (
            Time(np.array(picked, dtype=float), format="mjd", scale="utc")
            if want_mjd
            else Time(picked, scale="utc")
        )
        for i, s, m in zip(idx, t.isot, t.mjd, strict=True):
            iso[i], mjd[i] = str(s), float(m)
    return iso, mjd


def utc_mjd_to_tai_mjd(mjd_utc: float) -> float:
    """Convert an MJD(UTC) to MJD(TAI)."""
    return float(Time(mjd_utc, format="mjd", scale="utc").tai.mjd)


def utc_mjd_to_scale(mjd_utc: float, scale: Literal["UTC", "TAI", "TT"]) -> float:
    """Convert an MJD(UTC) to an MJD in ``scale``.

    Adapters use this to send a query window in the archive's own time scale.
    """
    t = Time(mjd_utc, format="mjd", scale="utc")
    return float(getattr(t, scale.lower()).mjd)


def utc_mjd_to_isot(mjd_utc: float) -> str:
    """Write an MJD(UTC) as an ISO 8601 string, without a time zone."""
    return str(Time(mjd_utc, format="mjd", scale="utc").isot)


def _start_mid_tai(exposures: Sequence[Exposure]) -> tuple[np.ndarray, np.ndarray]:
    """Return the start and mid of each exposure, as TAI MJD arrays.

    Raises:
        ValueError: if a native time cannot be read.
    """
    tai = np.empty(len(exposures))
    kinds: dict[tuple[str, str], list[int]] = {}
    for i, e in enumerate(exposures):
        kinds.setdefault((e.time_format, e.time_scale.lower()), []).append(i)
    for (fmt, scale), idx in kinds.items():
        values = [exposures[i].time_native for i in idx]
        if fmt == "mjd":
            t = Time(np.array(values, dtype=float), format="mjd", scale=scale)
        else:
            t = Time(values, format="isot", scale=scale)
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


def exposure_times(exposure: Exposure) -> ExposureTimes:
    """Convert one exposure's native time to UTC start and mid."""
    return exposure_times_many([exposure])[0]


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

"""Read a stamp from one Hubble _flc file at MAST, and measure a trail in it.

This is a diagnostic prototype. It changes no decision. See
docs/hst-image-plan.md.

The `_flc` file of an ACS/WFC or WFC3/UVIS exposure is calibrated and
corrected for charge transfer efficiency (CTE), but not resampled. For
each of its two CCDs it has a science image (SCI, electrons), an error
image (ERR, one standard deviation, electrons) and a data-quality image
(DQ, bit flags). MAST answers HTTP Range requests for it, so only the
headers and the rows near the position are read.

Positions use the SIP polynomial in the SCI header. The two lookup-table
corrections that the header also names are left out. On ACS/WFC exposure
jffv42k6q this moves positions by at most 0.0034 arcsec (measured on
2026-12-21; see the plan, section 2).

No time is converted here. EXPSTART, EXPEND and EXPTIME are reported as
they are in the header.
"""

import math
import warnings
from dataclasses import dataclass

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS, FITSFixedWarning, NoConvergence
from astropy.wcs.utils import proj_plane_pixel_scales
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict

from archcheck.adapters.base import MAX_RANGE_BYTES, ArchiveAPIError, HttpClient
from archcheck.footprint import angular_separation_deg
from archcheck.imaging.shape import SourceShape, measure_shape
from archcheck.imaging.trail import (
    NOMINAL_WIDTH_PX,
    REACH_WIDTHS,
    WIDTHS_PX,
    ForcedTrail,
    TrailFit,
    forced_trail,
    measure_trail,
)

MAST_HOST = "mast.stsci.edu"
FLC_URL = (
    "https://mast.stsci.edu/api/v0.1/Download/file?uri=mast:HST/product/{}_flc.fits"
)
# The instruments and detectors whose _flc files this module understands.
DETECTORS = {"ACS": "WFC", "WFC3": "UVIS"}
_WIDTH = 4096
# Rows of one CCD's image in an _flc file. WFC3/UVIS images have 2051 rows,
# found by the validation study (B1, 24 December 2026).
HEIGHTS = {"ACS": 2048, "WFC3": 2051}
_BLOCK = 2880
# DQ bits 4096 and 8192 mark pixels that differ between exposures of a visit.
# Cosmic rays get them, and so do moving objects, so they do not make a
# pixel bad. Every other bit does. To be checked against the ACS and WFC3
# data handbooks (plan, section 6).
CR_BITS = 4096 | 8192
_HEADER_KEYS_REMOVED = ("CPDIS", "CPERR", "DP1", "DP2", "D2IM", "NPOLEXT")


class HstMeasurement(BaseModel):
    """Diagnostics for one exposure. Pixel coordinates are zero-based.

    expected_x and expected_y are the reported position on the CCD.
    fitted_ra_deg and fitted_dec_deg are the centre of the best trail.
    position_angle_deg is the trail's direction on the sky, east of north,
    from 0 to 180 degrees. Times are the header values, not converted.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    exposure_id: str
    instrument: str
    detector: str
    filters: tuple[str, ...]
    ccdchip: int
    extver: int
    expstart_mjd: float
    expend_mjd: float
    exptime_s: float
    pixel_scale_arcsec: float
    expected_x: float
    expected_y: float
    fitted_ra_deg: float
    fitted_dec_deg: float
    offset_arcsec: float
    length_arcsec: float
    position_angle_deg: float
    fit: TrailFit
    shape: SourceShape


def _read(http: HttpClient, url: str, start: int, size: int) -> bytes:
    """Read size bytes from start, in pieces of at most MAX_RANGE_BYTES."""
    parts = []
    while size > 0:
        n = min(size, MAX_RANGE_BYTES)
        parts.append(http.request_range(url, start, n))
        start += n
        size -= n
    return b"".join(parts)


def _header(http: HttpClient, url: str, start: int) -> tuple[fits.Header, int]:
    """The header at start, and its length in bytes. Read 8 blocks at a time."""
    buf = b""
    while len(buf) < 64 * _BLOCK:
        buf += http.request_range(url, start + len(buf), 8 * _BLOCK)
        for i in range(0, len(buf) - 79, 80):
            card = buf[i : i + 80]
            if card.startswith(b"END") and not card[3:].strip():
                length = (i // _BLOCK + 1) * _BLOCK
                try:
                    return fits.Header.fromstring(buf[:length]), length
                except (ValueError, UnicodeDecodeError) as exc:
                    raise ArchiveAPIError(
                        f"unreadable FITS header at byte {start}"
                    ) from exc
    raise ArchiveAPIError(f"no END card in the FITS header at byte {start}")


def _data_size(h: fits.Header) -> int:
    n = abs(int(h["BITPIX"])) // 8 * int(h["NAXIS1"]) * int(h["NAXIS2"])
    return (n + _BLOCK - 1) // _BLOCK * _BLOCK


def _check_image(h: fits.Header, name: str, extver: int, height: int) -> None:
    """Refuse an extension that is not the expected full-frame image."""
    expected = {
        "XTENSION": "IMAGE",
        "EXTNAME": name,
        "EXTVER": extver,
        "BITPIX": 16 if name == "DQ" else -32,
        "NAXIS": 2,
        "NAXIS1": _WIDTH,
        "NAXIS2": height,
        "PCOUNT": 0,
        "GCOUNT": 1,
    }
    if name != "DQ":
        expected["BUNIT"] = "ELECTRONS"
    wrong = [k for k, v in expected.items() if h.get(k) != v]
    if wrong or h.get("BSCALE", 1) != 1 or h.get("BZERO", 0) not in (0, 32768):
        raise ArchiveAPIError(
            f"unexpected {name},{extver} header: {wrong or 'scaling'}"
        )
    if name != "DQ" and h.get("BZERO", 0) != 0:
        raise ArchiveAPIError(f"unexpected {name},{extver} header: scaling")
    if name == "SCI" and h.get("CCDCHIP") not in (1, 2):
        raise ArchiveAPIError(f"unexpected {name},{extver} header: CCDCHIP")


def _sky_wcs(h: fits.Header) -> WCS:
    """The SIP WCS of a SCI header, without the lookup-table corrections."""
    clean = h.copy()
    for key in list(clean.keys()):
        if key.startswith(_HEADER_KEYS_REMOVED):
            del clean[key]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FITSFixedWarning)
        try:
            return WCS(clean)
        except (ValueError, KeyError, MemoryError) as exc:
            raise ArchiveAPIError("unusable WCS in the SCI header") from exc


def _pixel(wcs: WCS, ra: float, dec: float) -> tuple[float, float] | None:
    try:
        x, y = wcs.all_world2pix([[ra, dec]], 0, quiet=False)[0]
    except NoConvergence:
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    return float(x), float(y)


def _rows(
    http: HttpClient, url: str, start: int, dtype: str, r0: int, r1: int
) -> NDArray[np.float64]:
    """Rows r0 to r1 (inclusive) of a 4096-pixel-wide image."""
    item = np.dtype(dtype).itemsize
    raw = _read(http, url, start + r0 * _WIDTH * item, (r1 - r0 + 1) * _WIDTH * item)
    return np.frombuffer(raw, dtype=dtype).reshape(r1 - r0 + 1, _WIDTH).astype(float)


@dataclass(frozen=True)
class _Opened:
    """One _flc file, its headers, and the CCD that holds a position."""

    client: HttpClient
    url: str
    obs_id: str
    instrument: str
    detector: str
    filters: tuple[str, ...]
    expstart: float
    expend: float
    exptime: float
    height: int
    extver: int
    exts: dict[str, tuple[fits.Header, int]]
    wcs: WCS
    x: float
    y: float


def _open(
    obs_id: str, ra_deg: float, dec_deg: float, http: HttpClient | None
) -> _Opened:
    """Read the headers of one _flc file and find the CCD with the position."""
    if not (len(obs_id) == 9 and obs_id.isalnum() and obs_id.islower()):
        raise ValueError("expected a 9-character lower-case exposure name")
    if not (0 <= ra_deg < 360 and -90 <= dec_deg <= 90):
        raise ValueError("expected an ICRS position in degrees")
    client = http or HttpClient(allowed_hosts=frozenset({MAST_HOST}))
    url = FLC_URL.format(obs_id)

    primary, offset = _header(client, url, 0)
    instrument = primary.get("INSTRUME")
    if (
        primary.get("SIMPLE") is not True
        or str(primary.get("ROOTNAME", "")).lower() != obs_id
        or primary.get("FILETYPE") != "SCI"
        or instrument not in DETECTORS
        or primary.get("DETECTOR") != DETECTORS[instrument]
    ):
        raise ArchiveAPIError(f"{obs_id}: not an ACS/WFC or WFC3/UVIS _flc file")
    try:
        expstart = float(primary["EXPSTART"])
        expend = float(primary["EXPEND"])
        exptime = float(primary["EXPTIME"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ArchiveAPIError(f"{obs_id}: missing exposure times") from exc
    if not all(map(math.isfinite, (expstart, expend, exptime))) or exptime <= 0:
        raise ArchiveAPIError(f"{obs_id}: unusable exposure times")
    filters = tuple(
        str(primary[k])
        for k in ("FILTER1", "FILTER2", "FILTER")
        if k in primary and not str(primary[k]).startswith("CLEAR")
    )

    height = HEIGHTS[instrument]
    # Walk SCI, ERR and DQ of each CCD until one holds the position.
    for extver in (1, 2):
        exts = {}
        for name in ("SCI", "ERR", "DQ"):
            h, length = _header(client, url, offset)
            _check_image(h, name, extver, height)
            exts[name] = (h, offset + length)
            offset += length + _data_size(h)
        wcs = _sky_wcs(exts["SCI"][0])
        xy = _pixel(wcs, ra_deg, dec_deg)
        if xy and -0.5 <= xy[0] < _WIDTH - 0.5 and -0.5 <= xy[1] < height - 0.5:
            return _Opened(
                client=client,
                url=url,
                obs_id=obs_id,
                instrument=str(instrument),
                detector=str(primary["DETECTOR"]),
                filters=filters,
                expstart=expstart,
                expend=expend,
                exptime=exptime,
                height=height,
                extver=extver,
                exts=exts,
                wcs=wcs,
                x=xy[0],
                y=xy[1],
            )
    raise ValueError(f"the position is not on either CCD of {obs_id}")


def _stamp(
    op: _Opened, half: int
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.int64], bool]:
    """Data, error and DQ of a square stamp centred on the position.

    Pixels off the CCD get DQ 1 (unusable). The last value says whether
    the stamp reaches off the CCD.
    """
    cx, cy = round(op.x), round(op.y)
    r0, r1 = max(0, cy - half), min(op.height - 1, cy + half)
    c0, c1 = max(0, cx - half), min(_WIDTH - 1, cx + half)
    size = 2 * half + 1
    data = np.zeros((size, size))
    error = np.ones((size, size))
    dq = np.full((size, size), 1, dtype=np.int64)
    ys = slice(r0 - (cy - half), r1 - (cy - half) + 1)
    xs = slice(c0 - (cx - half), c1 - (cx - half) + 1)
    client, url = op.client, op.url
    data[ys, xs] = _rows(client, url, op.exts["SCI"][1], ">f4", r0, r1)[:, c0 : c1 + 1]
    error[ys, xs] = _rows(client, url, op.exts["ERR"][1], ">f4", r0, r1)[:, c0 : c1 + 1]
    dq_h, dq_at = op.exts["DQ"]
    raw_dq = _rows(client, url, dq_at, ">i2", r0, r1)[:, c0 : c1 + 1]
    dq[ys, xs] = (raw_dq + float(dq_h.get("BZERO", 0))).astype(np.int64) & 0xFFFF
    off = (r0, r1, c0, c1) != (cy - half, cy + half, cx - half, cx + half)
    return data, error, dq, off


def measure_flc(
    obs_id: str,
    ra_deg: float,
    dec_deg: float,
    *,
    max_length_arcsec: float = 8.0,
    search_arcsec: float = 1.0,
    http: HttpClient | None = None,
) -> HstMeasurement:
    """Measure the best trail near an ICRS position in one Hubble exposure.

    obs_id is the 9-character exposure name, for example "jfcpaoatq". The
    reported position is taken as the centre of the trail, that is, the
    position at mid-exposure. No designation, orbit, ephemeris or rate of
    motion is used. This diagnostic never changes a decision.
    """
    if not (0 < max_length_arcsec <= 30 and 0 <= search_arcsec <= 5):
        raise ValueError(
            "max_length_arcsec must be in (0, 30], search_arcsec in [0, 5]"
        )
    op = _open(obs_id, ra_deg, dec_deg, http)
    wcs, x, y = op.wcs, op.x, op.y

    scale = float(np.mean(proj_plane_pixel_scales(wcs))) * 3600
    max_length_px = max_length_arcsec / scale
    search_px = search_arcsec / scale
    half = math.ceil(max_length_px / 2 + search_px + REACH_WIDTHS * max(WIDTHS_PX) + 2)
    data, error, dq, off = _stamp(op, half)
    cx, cy = round(x), round(y)

    usable = (dq & ~CR_BITS) == 0
    flagged = (dq & CR_BITS) != 0
    fit = measure_trail(
        data,
        error,
        usable,
        flagged=flagged,
        x=x - (cx - half),
        y=y - (cy - half),
        search_px=search_px,
        max_length_px=max_length_px,
    )
    shape = measure_shape(
        data,
        error,
        usable,
        x=x - (cx - half),
        y=y - (cy - half),
        background=fit.background,
    )
    if off:
        fit = fit.model_copy(update={"flags": (*fit.flags, "off_detector")})

    fx, fy = x + fit.x_offset, y + fit.y_offset
    a = math.radians(fit.angle_deg)
    ends = [
        (fx - fit.length_px / 2 * math.cos(a), fy - fit.length_px / 2 * math.sin(a)),
        (fx + fit.length_px / 2 * math.cos(a), fy + fit.length_px / 2 * math.sin(a)),
        (fx, fy),
    ]
    (ra1, dec1), (ra2, dec2), (ra, dec) = wcs.all_pix2world(ends, 0)
    if not all(map(math.isfinite, (ra1, dec1, ra2, dec2, ra, dec))):
        raise ArchiveAPIError(f"{obs_id}: unusable sky coordinates for the trail")
    east = math.radians(((ra2 - ra1 + 180) % 360) - 180) * math.cos(math.radians(dec))
    north = math.radians(dec2 - dec1)
    return HstMeasurement(
        exposure_id=obs_id,
        instrument=op.instrument,
        detector=op.detector,
        filters=op.filters,
        ccdchip=int(op.exts["SCI"][0]["CCDCHIP"]),
        extver=op.extver,
        expstart_mjd=op.expstart,
        expend_mjd=op.expend,
        exptime_s=op.exptime,
        pixel_scale_arcsec=scale,
        expected_x=x,
        expected_y=y,
        fitted_ra_deg=float(ra) % 360,
        fitted_dec_deg=float(dec),
        offset_arcsec=3600 * angular_separation_deg(ra_deg, dec_deg, ra, dec),
        length_arcsec=3600 * angular_separation_deg(ra1, dec1, ra2, dec2),
        position_angle_deg=math.degrees(math.atan2(east, north)) % 180,
        fit=fit,
        shape=shape,
    )


class HstForced(BaseModel):
    """A trail of fixed shape, fitted at a fixed position in one exposure.

    rate and rate_error are the flux and its error divided by EXPTIME, in
    electrons per second, so that exposures of different lengths compare.
    length_px and angle_deg are the trail on this exposure's detector.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    exposure_id: str
    instrument: str
    filters: tuple[str, ...]
    ccdchip: int
    expstart_mjd: float
    exptime_s: float
    x: float
    y: float
    length_px: float
    angle_deg: float
    width_px: float
    fit: ForcedTrail
    rate: float
    rate_error: float
    flags: tuple[str, ...]


def _sky_offset(
    ra: float, dec: float, pa_deg: float, dist_arcsec: float
) -> tuple[float, float]:
    """The position dist_arcsec from (ra, dec) at position angle pa_deg."""
    d, p = math.radians(dist_arcsec / 3600), math.radians(pa_deg)
    d0, r0 = math.radians(dec), math.radians(ra)
    d1 = math.asin(
        math.sin(d0) * math.cos(d) + math.cos(d0) * math.sin(d) * math.cos(p)
    )
    r1 = r0 + math.atan2(
        math.sin(p) * math.sin(d) * math.cos(d0),
        math.cos(d) - math.sin(d0) * math.sin(d1),
    )
    return math.degrees(r1) % 360, math.degrees(d1)


def forced_flc(
    obs_id: str,
    ra_deg: float,
    dec_deg: float,
    *,
    length_arcsec: float,
    position_angle_deg: float,
    width_px: float = NOMINAL_WIDTH_PX,
    http: HttpClient | None = None,
) -> HstForced:
    """Fit a trail of given sky length and direction centred at a position.

    The trail runs length_arcsec along position_angle_deg (east of north)
    through the ICRS position, which is its centre. Its pixel length and
    angle come from this exposure's WCS. There is no search, so the S/N is
    that of one fixed template. Use it in a second exposure of the same
    sky, after the object has moved on, to measure what is fixed there.
    This diagnostic never changes a decision.
    """
    if not (0 <= length_arcsec <= 30 and 0 < width_px <= 3):
        raise ValueError("length_arcsec must be in [0, 30], width_px in (0, 3]")
    op = _open(obs_id, ra_deg, dec_deg, http)
    ends = [
        _sky_offset(ra_deg, dec_deg, position_angle_deg, s * length_arcsec / 2)
        for s in (-1, 1)
    ]
    p1, p2 = (_pixel(op.wcs, ra, dec) for ra, dec in ends)
    if p1 is None or p2 is None:
        raise ArchiveAPIError(f"{obs_id}: unusable WCS at the trail's ends")
    (x1, y1), (x2, y2) = p1, p2
    length_px = math.hypot(x2 - x1, y2 - y1)
    angle = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180
    half = math.ceil(length_px / 2 + REACH_WIDTHS * max(width_px, 1.0) + 12)
    data, error, dq, off = _stamp(op, half)
    cx, cy = round(op.x), round(op.y)
    fit = forced_trail(
        data,
        error,
        (dq & ~CR_BITS) == 0,
        flagged=(dq & CR_BITS) != 0,
        x=op.x - (cx - half),
        y=op.y - (cy - half),
        length_px=length_px,
        angle_deg=angle,
        width_px=width_px,
    )
    return HstForced(
        exposure_id=obs_id,
        instrument=op.instrument,
        filters=op.filters,
        ccdchip=int(op.exts["SCI"][0]["CCDCHIP"]),
        expstart_mjd=op.expstart,
        exptime_s=op.exptime,
        x=op.x,
        y=op.y,
        length_px=length_px,
        angle_deg=angle,
        width_px=width_px,
        fit=fit,
        rate=fit.flux / op.exptime,
        rate_error=fit.flux_error / op.exptime,
        flags=(*fit.flags, "off_detector") if off else fit.flags,
    )


def rate_difference_snr(a: HstForced, b: HstForced) -> float:
    """(a.rate - b.rate) over their combined error, for two exposures."""
    return (a.rate - b.rate) / math.hypot(a.rate_error, b.rate_error)

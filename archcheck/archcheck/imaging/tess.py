"""Read and measure one unstacked calibrated TESS image at a supplied position."""

import io
import math

import numpy as np
from astropy.io import fits
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict

from archcheck.adapters.base import ArchiveAPIError, HttpClient
from archcheck.adapters.mast_tess import MastTessAdapter
from archcheck.footprint import angular_separation_deg, image_pixel
from archcheck.imaging.fit import PointSourceFit, fit_point_source
from archcheck.imaging.prf import load_prf
from archcheck.models import Exposure
from archcheck.timing import exposure_times_many

# read_ffi has checked the shape, type, units and active rectangle.
_WIDTH, _HEIGHT = 2136, 2078
_ROW_BYTES = _WIDTH * 4
_IMAGE_BYTES = ((_HEIGHT * _ROW_BYTES + 2879) // 2880) * 2880


class TessMeasurement(BaseModel):
    """Diagnostics for one image. All pixel coordinates are zero-based."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    exposure_id: str
    data_rel: int
    dquality: int
    mid_utc: str
    expected_x: float
    expected_y: float
    fitted_ra_deg: float
    fitted_dec_deg: float
    offset_arcsec: float
    fit: PointSourceFit


def _uncertainty_offset(http: HttpClient, exp: Exposure) -> int:
    """Check extension 2 against the science image before trusting its errors."""
    meta = exp.extra
    start = int(meta["science_offset"]) + _IMAGE_BYTES
    buf = io.BytesIO(http.request_range(meta["url"], start, 8 * 2880))
    try:
        h = fits.Header.fromfile(buf)
    except (OSError, EOFError, ValueError) as exc:
        raise ArchiveAPIError("unreadable TESS uncertainty header") from exc
    expected = {
        "XTENSION": "IMAGE",
        "IMAGTYPE": "uncert",
        "TELESCOP": "TESS",
        "SIMDATA": False,
        "CAMERA": meta["camera"],
        "CCD": meta["ccd"],
        "DQUALITY": meta["dquality"],
        "BUNIT": "electrons/s",
        "BITPIX": -32,
        "NAXIS": 2,
        "NAXIS1": _WIDTH,
        "NAXIS2": _HEIGHT,
        "GCOUNT": 1,
        "PCOUNT": 0,
        "TSTART": meta["clock"]["TSTART"],
        "TSTOP": meta["clock"]["TSTOP"],
    }
    if (
        any(h.get(k) != v for k, v in expected.items())
        or h.get("BSCALE", 1) != 1
        or h.get("BZERO", 0) != 0
    ):
        raise ArchiveAPIError("TESS uncertainty image differs from the science image")
    return start + buf.tell()


def _stamp(
    http: HttpClient, url: str, start: int, col: int, row: int
) -> NDArray[np.float64]:
    """One contiguous range for seven rows, keeping only seven columns."""
    raw = http.request_range(url, start + (row - 3) * _ROW_BYTES, 7 * _ROW_BYTES)
    rows = np.frombuffer(raw, dtype=">f4").reshape(7, _WIDTH)
    return rows[:, col - 3 : col + 4].astype(np.float64)


def measure_ffi(
    product: Exposure | str,
    ra_deg: float,
    dec_deg: float,
    *,
    original: bool = False,
    http: HttpClient | None = None,
) -> TessMeasurement:
    """Fit a point source at an ICRS position on one named TESS FFI.

    Supply a Part A exposure or a calibrated basename. For a basename only,
    original=True selects the original Sector 1 directory. For an Exposure,
    check that the release and science checksum still match. No target
    position goes to the archive. This diagnostic never changes a verdict.
    """
    if not (0 <= ra_deg < 360 and -90 <= dec_deg <= 90):
        raise ValueError("expected an ICRS position in degrees")
    adapter = MastTessAdapter(http)
    if isinstance(product, Exposure):
        if product.archive != adapter.name or original:
            raise ValueError("supply a TESS exposure without a release override")
        name = product.exposure_id.rsplit("/", 1)[-1]
        exp = adapter.read_ffi(name, original=product.superseded)
        if exp.exposure_id != product.exposure_id or any(
            exp.extra[k] != product.extra.get(k)
            for k in ("data_rel", "procver", "checksum")
        ):
            raise ArchiveAPIError("TESS product changed since the exposure check")
    else:
        exp = adapter.read_ffi(product, original=original)
    if exp.footprint.kind == "unknown":
        raise ArchiveAPIError(
            "this TESS image has no sky WCS, so no position can be measured"
            " in it (README.md rule 18)"
        )
    try:
        (times,) = exposure_times_many([exp])
    except ValueError as exc:
        raise ArchiveAPIError("unusable TESS image clock") from exc
    x, y = image_pixel(exp.footprint, ra_deg, dec_deg)
    col, row = round(x), round(y)
    # The edge margin for Part A cannot supply missing science pixels.
    if not (col - 3 >= 44 and col + 3 <= 2091 and row - 3 >= 0 and row + 3 <= 2047):
        raise ValueError("the full 7 by 7 stamp must lie on science pixels")
    meta = exp.extra
    client = adapter.http
    offset = _uncertainty_offset(client, exp)
    flux = _stamp(client, meta["url"], meta["science_offset"], col, row)
    error = _stamp(client, meta["url"], offset, col, row)
    if (
        not np.isfinite(flux).all()
        or not np.isfinite(error).all()
        or (error <= 0).any()
    ):
        raise ArchiveAPIError("unusable science pixels or uncertainties")
    prf = load_prf(client, meta["sector"], meta["camera"], meta["ccd"], x, y)
    fit = fit_point_source(flux, error, x_offset=x - col, y_offset=y - row, prf=prf)
    ra, dec = exp.footprint._wcs.all_pix2world(
        [[col + fit.x_offset, row + fit.y_offset]], 0
    )[0]
    if not (math.isfinite(ra) and math.isfinite(dec)):
        raise ArchiveAPIError("unusable sky coordinates for fitted point source")
    return TessMeasurement(
        exposure_id=exp.exposure_id,
        data_rel=meta["data_rel"],
        dquality=meta["dquality"],
        mid_utc=times.mid_utc,
        expected_x=x,
        expected_y=y,
        fitted_ra_deg=ra,
        fitted_dec_deg=dec,
        offset_arcsec=3600 * angular_separation_deg(ra_deg, dec_deg, ra, dec),
        fit=fit,
    )

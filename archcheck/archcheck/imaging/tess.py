"""Read and measure one unstacked calibrated TESS image at a supplied position."""

import io
import math

import numpy as np
from astropy.io import fits
from astropy.time import Time
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict

from archcheck.adapters.base import ArchiveAPIError, HttpClient
from archcheck.adapters.mast_tess import MastTessAdapter
from archcheck.footprint import angular_separation_deg, image_pixel
from archcheck.imaging.fit import PointSourceFit, fit_point_source
from archcheck.imaging.prf import load_prf
from archcheck.models import Exposure, SkyRegion, TimeWindow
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
    fp = exp.coverage.footprint
    if fp is None or fp.kind != "image":
        raise ArchiveAPIError(
            "this TESS image has no sky WCS, so no position can be measured"
            " in it (README.md rule 18)"
        )
    try:
        (times,) = exposure_times_many([exp])
    except ValueError as exc:
        raise ArchiveAPIError("unusable TESS image clock") from exc
    x, y = image_pixel(fp, ra_deg, dec_deg)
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
    ra, dec = fp._wcs.all_pix2world([[col + fit.x_offset, row + fit.y_offset]], 0)[0]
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


class TessDifference(BaseModel):
    """The forced flux at one position in two images of the same CCD.

    flux is target minus reference, in electrons per second; its error
    combines both forced-flux errors. Stars, galaxies and detector faults
    fixed on the sky cancel; a moving object counts only where it is. The
    object must have moved several pixels between the two images, or it
    partly cancels itself: choose days for the slowest motion expected.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    target: TessMeasurement
    reference: TessMeasurement
    days: float
    flux: float
    flux_error: float
    snr: float


def find_reference(
    exp: Exposure,
    ra_deg: float,
    dec_deg: float,
    *,
    mid_mjd: float,
    days: float = 1.0,
    http: HttpClient | None = None,
) -> Exposure | None:
    """The image of the same CCD whose mid-time is nearest mid_mjd + days.

    Images starting in the hour after mid_mjd + days are tried first, then
    those in the hour before mid_mjd - days. None if neither has one.
    """
    if not days > 0:
        raise ValueError("days must be positive")
    adapter = MastTessAdapter(http)
    region = SkyRegion(ra_deg=ra_deg, dec_deg=dec_deg, radius_deg=0.0)
    for start in (mid_mjd + days, mid_mjd - days - 1 / 24):
        found = adapter.find_exposures(
            "C57", TimeWindow(start_mjd=start, end_mjd=start + 1 / 24), region
        )
        same = [
            e for e in found if e.ccd == exp.ccd and e.exposure_id != exp.exposure_id
        ]
        if same:
            times = exposure_times_many(same)
            target = mid_mjd + (days if start > mid_mjd else -days)
            mids = [Time(t.mid_utc, scale="utc").mjd for t in times]
            return same[min(range(len(same)), key=lambda i: abs(mids[i] - target))]
    return None


def difference_ffi(
    target: Exposure | str,
    reference: Exposure | str,
    ra_deg: float,
    dec_deg: float,
    *,
    http: HttpClient | None = None,
) -> TessDifference:
    """Forced flux at (ra, dec) in target, minus the same in reference.

    Both images must be of the same sector, camera and CCD. This
    diagnostic never changes a verdict.
    """
    a = measure_ffi(target, ra_deg, dec_deg, http=http)
    b = measure_ffi(reference, ra_deg, dec_deg, http=http)
    if a.exposure_id == b.exposure_id:
        raise ValueError("the reference must be another image")
    if a.exposure_id.split("/")[0] != b.exposure_id.split("/")[0] or (
        a.exposure_id.split("/")[-2] != b.exposure_id.split("/")[-2]
    ):
        raise ValueError("the reference must be of the same sector, camera and CCD")
    flux = a.fit.forced_flux - b.fit.forced_flux
    error = math.hypot(a.fit.forced_flux_error, b.fit.forced_flux_error)
    days = Time(b.mid_utc, scale="utc").mjd - Time(a.mid_utc, scale="utc").mjd
    return TessDifference(
        target=a,
        reference=b,
        days=days,
        flux=flux,
        flux_error=error,
        snr=flux / error,
    )

"""Fit one point source and a tilted background in a single TESS cadence."""

import math
import warnings

import numpy as np
from astropy.modeling.fitting import TRFLSQFitter
from astropy.modeling.models import Planar2D
from numpy.typing import ArrayLike, NDArray
from photutils.psf import ImagePSF
from pydantic import BaseModel, ConfigDict

from archcheck.imaging.prf import PrfModel


class PointSourceFit(BaseModel):
    """Measurements in detector pixels and electrons per second.

    The fitted x and y offsets are measured from the stamp centre.
    offset_px is the distance from the reported position. The forced flux
    is fitted exactly at the reported position, without a search.

    Errors and signal-to-noise ratios assume a fixed centroid, an exact
    PRF and independent pixel errors. They are not scaled by chi-square. The search favours positive noise.
    Neither ratio gives a calibrated probability of a detection.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    x_offset: float
    y_offset: float
    offset_px: float
    flux: float
    flux_error: float
    snr: float
    forced_flux: float
    forced_flux_error: float
    background: float
    chi2: float
    reduced_chi2: float
    prf_files: tuple[str, ...]
    flags: tuple[str, ...]


# The free fit may move the source up to this far from the reported
# position along each axis, in pixels. The first stage tries positions on a
# grid with this step, then a least-squares fit refines the best one.
_REACH = 1.0
_STEP = 0.25


class _Linear:
    """Weighted least squares for a PRF of fixed position plus a plane.

    Dividing by the pixel errors gives ordinary least squares. The plane is
    projected out once, so each trial position costs one template.
    """

    def __init__(
        self, data: NDArray[np.float64], sigma: NDArray[np.float64], psf: ImagePSF
    ) -> None:
        y, x = (np.indices((7, 7)) - 3).reshape(2, 49)
        self.x, self.y, self.sigma, self.psf = x, y, sigma.ravel(), psf
        self.values = data.ravel() / self.sigma
        self.plane = np.column_stack((np.ones(49), x, y)) / self.sigma.reshape(-1, 1)
        self.q, _ = np.linalg.qr(self.plane)
        self.residual = self.values - self.q @ (self.q.T @ self.values)

    def template(self, px: float, py: float) -> NDArray[np.float64]:
        """The PRF for a source at (px, py), interpolated by photutils."""
        t = self.psf.evaluate(self.x, self.y, 1.0, px, py)
        return np.asarray(t, dtype=float) / self.sigma

    def measure(self, px: float, py: float) -> tuple[float, float, float]:
        """Return the flux, its error and the S/N at one position."""
        t = self.template(px, py)
        source = t - self.q @ (self.q.T @ t)
        norm = float(np.linalg.norm(source))
        if not math.isfinite(norm) or norm <= 49 * np.finfo(float).eps * np.linalg.norm(
            t
        ):
            raise ValueError("cannot distinguish the PRF from the local background")
        snr = float(self.residual @ source) / norm
        return snr / norm, 1 / norm, snr

    def chi2(self, px: float, py: float, amplitude: float) -> tuple[float, float]:
        """Return chi-square and the plane's constant term after the source."""
        remaining = self.values - amplitude * self.template(px, py)
        bg = np.linalg.lstsq(self.plane, remaining, rcond=None)[0]
        return float(np.sum((remaining - self.plane @ bg) ** 2)), float(bg[0])


def _refine(
    data: NDArray[np.float64],
    sigma: NDArray[np.float64],
    psf: ImagePSF,
    start: tuple[float, float, float],
    centre: tuple[float, float],
) -> tuple[float, float]:
    """Fit the position continuously with astropy, from a starting point."""
    px, py, amplitude = start
    model = ImagePSF(
        psf.data, oversampling=psf.oversampling, flux=amplitude, x_0=px, y_0=py
    ) + Planar2D(slope_x=0.0, slope_y=0.0, intercept=float(np.median(data)))
    model.x_0_0.bounds = (centre[0] - _REACH, centre[0] + _REACH)
    model.y_0_0.bounds = (centre[1] - _REACH, centre[1] + _REACH)
    y, x = np.indices((7, 7)) - 3
    with warnings.catch_warnings():
        # A failure to converge is caught below by comparing the S/N.
        warnings.simplefilter("ignore")
        fit = TRFLSQFitter()(
            model, x.ravel(), y.ravel(), data.ravel(), weights=1 / sigma.ravel()
        )
    return float(fit.x_0_0.value), float(fit.y_0_0.value)


def fit_point_source(
    flux: ArrayLike,
    error: ArrayLike,
    *,
    x_offset: float,
    y_offset: float,
    prf: PrfModel,
) -> PointSourceFit:
    """Fit a TESS PRF to 7 by 7 pixels with per-pixel standard errors.

    The supplied offsets are the reported column and row minus the
    centre pixel's column and row. The source may move up to one pixel in
    each direction from the reported position. photutils interpolates the
    PRF between its samples, and astropy fits the position continuously.
    The flux and its error are then the exact weighted least-squares values
    at the fitted position.
    """
    if np.ma.is_masked(flux) or np.ma.is_masked(error):
        raise ValueError("cannot fit a stamp with masked pixels")
    data, sigma = np.asarray(flux, dtype=float), np.asarray(error, dtype=float)
    if data.shape != (7, 7) or sigma.shape != (7, 7):
        raise ValueError("flux and error must each have shape (7, 7)")
    if (
        not np.isfinite(data).all()
        or not np.isfinite(sigma).all()
        or (sigma <= 0).any()
    ):
        raise ValueError("pixels must be finite and errors must be finite and positive")
    if not (abs(x_offset) <= 0.5 and abs(y_offset) <= 0.5):
        raise ValueError("reported position must be in the centre pixel")
    if prf.samples.shape != (117, 117) or not np.isfinite(prf.samples).all():
        raise ValueError("invalid PRF grid")

    # The PRF has its centre at sample 58, so photutils' default origin.
    psf = ImagePSF(prf.samples, oversampling=9)
    lin = _Linear(data, sigma, psf)
    forced_flux, forced_error, forced_snr = lin.measure(x_offset, y_offset)

    # Stage one: the best positive S/N on a coarse grid. Stage two: refine.
    steps = np.arange(-_REACH, _REACH + _STEP / 2, _STEP)
    trials = [(x_offset + dx, y_offset + dy) for dy in steps for dx in steps]
    snrs = [lin.measure(px, py)[2] for px, py in trials]
    flags = []
    best = int(np.argmax(snrs))
    if snrs[best] <= 0:
        fx, fy = x_offset, y_offset
        amplitude, amplitude_error, snr = forced_flux, forced_error, forced_snr
        flags.append("nonpositive_flux")
    else:
        fx, fy = trials[best]
        start = (fx, fy, lin.measure(fx, fy)[0])
        rx, ry = _refine(data, sigma, psf, start, (x_offset, y_offset))
        if lin.measure(rx, ry)[2] >= snrs[best]:
            fx, fy = rx, ry
        amplitude, amplitude_error, snr = lin.measure(fx, fy)
        if max(abs(fx - x_offset), abs(fy - y_offset)) >= _REACH - 1e-6:
            flags.append("search_boundary")
    chi2, background = lin.chi2(fx, fy, amplitude)
    # Three plane terms and one amplitude, plus two fitted coordinates.
    n_parameters = 4 if "nonpositive_flux" in flags else 6
    return PointSourceFit(
        x_offset=fx,
        y_offset=fy,
        offset_px=math.hypot(fx - x_offset, fy - y_offset),
        flux=amplitude,
        flux_error=amplitude_error,
        snr=snr,
        forced_flux=forced_flux,
        forced_flux_error=forced_error,
        background=background,
        chi2=chi2,
        reduced_chi2=chi2 / (49 - n_parameters),
        prf_files=prf.files,
        flags=tuple(flags),
    )

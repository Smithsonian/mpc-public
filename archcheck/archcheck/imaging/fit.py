"""Fit one point source and a tilted background in a single TESS cadence."""

import math

import numpy as np
from numpy.typing import ArrayLike
from pydantic import BaseModel, ConfigDict

from archcheck.imaging.prf import PrfModel


class PointSourceFit(BaseModel):
    """Measurements in detector pixels and electrons per second.

    The fitted x and y offsets are measured from the stamp centre.
    offset_px is the distance from the reported position. The forced flux
    uses the grid point nearest the reported position, without a search.

    Errors and signal-to-noise ratios assume a fixed centroid, an exact
    PRF and independent pixel errors. The search favours positive noise.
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
    centre pixel's column and row. Search up to one pixel in each direction
    from the nearest PRF grid point in steps of one ninth of a pixel.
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

    # The model has its centre at sample 58. A source shifted to the right
    # illuminates each detector pixel with the PRF sample to its left.
    y, x = (np.indices((7, 7)) - 3).reshape(2, 49)
    dy, dx = (np.indices((19, 19)) - 9).reshape(2, -1)
    sx, sy = dx + round(x_offset * 9), dy + round(y_offset * 9)
    candidates = prf.samples[58 + 9 * y[:, None] - sy, 58 + 9 * x[:, None] - sx]

    # Divide by the pixel errors to obtain ordinary least squares. Project
    # out the plane once for all trial positions, including the forced fit.
    values = data.ravel() / sigma.ravel()
    plane = np.column_stack((np.ones(49), x, y)) / sigma.reshape(-1, 1)
    templates = candidates / sigma.reshape(-1, 1)
    q, _ = np.linalg.qr(plane)
    sources = templates - q @ (q.T @ templates)
    norms = np.linalg.norm(sources, axis=0)
    if (
        not np.isfinite(norms).all()
        or (norms <= 49 * np.finfo(float).eps * np.linalg.norm(templates, axis=0)).any()
    ):
        raise ValueError("cannot distinguish the PRF from the local background")
    errors = 1 / norms
    residual = values - q @ (q.T @ values)
    snr = (residual @ sources) * errors
    amplitudes = snr * errors
    # Maximizing positive S/N minimizes chi-square for a positive source.
    # With no positive fit, report the signed forced measurement.
    forced = len(snr) // 2
    best = int(np.argmax(snr))
    flags = []
    if snr[best] <= 0:
        best = forced
        flags.append("nonpositive_flux")
    if abs(dx[best]) == 9 or abs(dy[best]) == 9:
        flags.append("search_boundary")
    remaining = values - amplitudes[best] * templates[:, best]
    bg = np.linalg.lstsq(plane, remaining, rcond=None)[0]
    chi2 = float(np.sum((remaining - plane @ bg) ** 2))
    fit_x, fit_y = sx[best] / 9, sy[best] / 9
    # Three plane terms and one amplitude, plus two searched coordinates.
    n_parameters = 4 if snr[best] <= 0 else 6
    return PointSourceFit(
        x_offset=fit_x,
        y_offset=fit_y,
        offset_px=math.hypot(fit_x - x_offset, fit_y - y_offset),
        flux=amplitudes[best],
        flux_error=errors[best],
        snr=snr[best],
        forced_flux=amplitudes[forced],
        forced_flux_error=errors[forced],
        background=bg[0],
        chi2=chi2,
        reduced_chi2=chi2 / (49 - n_parameters),
        prf_files=prf.files,
        flags=tuple(flags),
    )

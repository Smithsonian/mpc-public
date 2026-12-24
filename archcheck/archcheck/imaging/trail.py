"""Measure a straight trail near a reported position in one image stamp.

A trail is the image of an object that moved during the exposure. The model
is a straight line segment blurred by a circular Gaussian point spread
function (PSF), normalised to a sum of 1. The flux of each template is a
weighted least-squares fit with the pipeline's own pixel errors:

    flux = sum(K * w * d) / sum(K**2 * w),  error = 1 / sqrt(sum(K**2 * w)),

where K is the template, w = 1 / error**2 (zero for unusable pixels) and d
is the data minus a constant background. For one fixed template this is a
proper signal-to-noise ratio (S/N) if the pixel errors are independent.
The best S/N of a search is the largest of many trials, so noise alone
gives large values. The number of trials is reported. Nothing here decides
anything. See docs/hst-image-plan.md.

Coordinates are zero-based stamp pixels: x is the column, y is the row.
Angles are on the detector, from +x towards +y, in degrees from 0 to 180.
"""

import math

import numpy as np
from numpy.typing import ArrayLike, NDArray
from pydantic import BaseModel, ConfigDict

# PSF widths (Gaussian sigma, pixels) for the second stage of the search.
# A cosmic ray or a hot pixel is sharper than the PSF of ACS/WFC or
# WFC3/UVIS (sigma about 0.85 pixel). The width is reported, not used.
WIDTHS_PX = (0.4, 0.6, 0.85, 1.2, 1.7)
NOMINAL_WIDTH_PX = 0.85
# Shortest trail searched, after the point source (length 0), and the ratio
# between neighbouring lengths in the first stage.
MIN_LENGTH_PX = 2.0
LENGTH_RATIO = 1.4
# A template reaches this many PSF widths beyond the ends of its segment.
REACH_WIDTHS = 4.0


class TrailFit(BaseModel):
    """The best template found near the reported position, and diagnostics.

    x_offset and y_offset are the best trail centre minus the reported
    position, in pixels. point_* is a point source fitted exactly at the
    reported position, with the nominal PSF width, for comparison.
    bad_fraction is the part of the template's weight on unusable pixels.
    flagged_fraction is the part of the template's sum on pixels that the
    caller marked (for Hubble: cosmic-ray bits 4096 or 8192).
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    x_offset: float
    y_offset: float
    offset_px: float
    angle_deg: float
    length_px: float
    width_px: float
    flux: float
    flux_error: float
    snr: float
    point_flux: float
    point_flux_error: float
    point_snr: float
    background: float
    background_rms: float
    bad_fraction: float
    flagged_fraction: float
    n_templates: int
    flags: tuple[str, ...]


def trail_template(
    length_px: float,
    angle_deg: float,
    width_px: float,
    *,
    dx: float = 0.0,
    dy: float = 0.0,
    half_size: int | None = None,
) -> NDArray[np.float64]:
    """A square template with its centre pixel at the array centre.

    The segment's centre is shifted by (dx, dy) pixels from that pixel.
    The template sums to 1. Its half size is enough for the segment and
    four PSF widths, unless half_size is given.
    """
    if not (length_px >= 0 and width_px > 0):
        raise ValueError("length must be >= 0 and width > 0")
    reach = length_px / 2 + REACH_WIDTHS * width_px + max(abs(dx), abs(dy))
    h = math.ceil(reach) if half_size is None else half_size
    a = math.radians(angle_deg)
    v, u = np.mgrid[-h : h + 1, -h : h + 1].astype(float)
    # Coordinates along (s) and across (p) the segment, from its centre.
    s = (u - dx) * math.cos(a) + (v - dy) * math.sin(a)
    p = -(u - dx) * math.sin(a) + (v - dy) * math.cos(a)
    if length_px == 0:
        k = np.exp(-(s * s + p * p) / (2 * width_px**2))
    else:
        # A Gaussian integrated along the segment, exactly.
        r = math.sqrt(2) * width_px
        half = length_px / 2
        k = np.exp(-(p * p) / (2 * width_px**2)) * (
            _erf((half - s) / r) + _erf((half + s) / r)
        )
    total = k.sum()
    if not total > 0:
        raise ValueError("template has no weight inside its box")
    return np.asarray(k / total, dtype=np.float64)


def _erf(z: NDArray[np.float64]) -> NDArray[np.float64]:
    """The error function, with an absolute error below 1.5e-7.

    Abramowitz and Stegun (1964), formula 7.1.26. NumPy has no erf, and
    archcheck adds no dependency for one function.
    """
    sign = np.sign(z)
    x = np.abs(z)
    t = 1.0 / (1.0 + 0.3275911 * x)
    poly = t * (
        0.254829592
        + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429)))
    )
    return np.asarray(sign * (1.0 - poly * np.exp(-x * x)), dtype=np.float64)


def _background(
    data: NDArray[np.float64], usable: NDArray[np.bool_]
) -> tuple[float, float]:
    """Median and robust spread of usable pixels, clipped at 3 sigma."""
    values = data[usable]
    if values.size < 100:
        raise ValueError("too few usable pixels to measure the background")
    for _ in range(5):
        med = float(np.median(values))
        rms = 1.4826 * float(np.median(np.abs(values - med)))
        if rms <= 0:
            break
        keep = np.abs(values - med) < 3 * rms
        if keep.all():
            break
        values = values[keep]
    return med, rms


class _Correlator:
    """Weighted correlations of the stamp with many templates, by FFT."""

    def __init__(self, resid_w: NDArray[np.float64], w: NDArray[np.float64]) -> None:
        self.shape = resid_w.shape
        self.f_num = np.fft.rfft2(resid_w)
        self.f_den = np.fft.rfft2(w)

    def _padded(self, k: NDArray[np.float64]) -> NDArray[np.complex128]:
        h = k.shape[0] // 2
        pad = np.zeros(self.shape)
        pad[: k.shape[0], : k.shape[1]] = k
        # Put the template's centre at index (0, 0), so the result at (y, x)
        # is the sum over the template centred on stamp pixel (y, x).
        return np.conj(np.fft.rfft2(np.roll(pad, (-h, -h), axis=(0, 1))))

    def maps(
        self, k: NDArray[np.float64]
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Return sum(K * w * d) and sum(K**2 * w) for every centre."""
        num = np.fft.irfft2(self.f_num * self._padded(k), s=self.shape)
        den = np.fft.irfft2(self.f_den * self._padded(k * k), s=self.shape)
        return num, den


def _first_stage(max_length_px: float) -> list[tuple[float, float]]:
    """(length, angle) pairs: ends move by about one pixel between angles."""
    pairs = [(0.0, 0.0)]
    length = MIN_LENGTH_PX
    while length <= max_length_px * 1.0001:
        n = max(4, math.ceil(math.pi * length / 2))
        pairs += [(length, 180.0 * i / n) for i in range(n)]
        length *= LENGTH_RATIO
    return pairs


def _peak(snr: NDArray[np.float64], iy: int, ix: int) -> tuple[float, float, bool]:
    """Sub-pixel peak by a parabola in each axis. True if on the map's edge."""
    ny, nx = snr.shape
    if not (0 < iy < ny - 1 and 0 < ix < nx - 1):
        return float(iy), float(ix), True

    def vertex(a: float, b: float, c: float) -> float:
        d = a - 2 * b + c
        return 0.0 if d >= 0 else float(np.clip(0.5 * (a - c) / d, -0.5, 0.5))

    fy = iy + vertex(snr[iy - 1, ix], snr[iy, ix], snr[iy + 1, ix])
    fx = ix + vertex(snr[iy, ix - 1], snr[iy, ix], snr[iy, ix + 1])
    return fy, fx, False


def measure_trail(
    data: ArrayLike,
    error: ArrayLike,
    usable: ArrayLike,
    *,
    x: float,
    y: float,
    search_px: float,
    max_length_px: float,
    flagged: ArrayLike | None = None,
) -> TrailFit:
    """Search for the best trail centred within search_px of (x, y).

    The stamp must reach at least max_length_px / 2 + search_px + 4 widths
    of the widest PSF beyond (x, y) on every side, so that every template
    fits inside it. Unusable pixels (usable False) get zero weight.
    """
    d = np.asarray(data, dtype=float)
    e = np.asarray(error, dtype=float)
    ok = np.asarray(usable, dtype=bool)
    mark = (
        np.zeros(d.shape, dtype=bool)
        if flagged is None
        else np.asarray(flagged, dtype=bool)
    )
    if (
        d.ndim != 2
        or e.shape != d.shape
        or ok.shape != d.shape
        or mark.shape != d.shape
    ):
        raise ValueError("data, error and masks must be 2-D arrays of one shape")
    if not (search_px >= 0 and max_length_px >= MIN_LENGTH_PX):
        raise ValueError(f"search_px must be >= 0, max_length_px >= {MIN_LENGTH_PX}")
    ok = ok & np.isfinite(d) & np.isfinite(e) & (e > 0)
    need = max_length_px / 2 + search_px + REACH_WIDTHS * max(WIDTHS_PX) + 1
    ny, nx = d.shape
    if not (
        x - need >= 0 and y - need >= 0 and x + need <= nx - 1 and y + need <= ny - 1
    ):
        raise ValueError("the stamp is too small for this search")

    background, rms = _background(d, ok)
    w = np.where(ok, 1.0 / np.where(ok, e, 1.0) ** 2, 0.0)
    resid = np.where(ok, d - background, 0.0)
    corr = _Correlator(resid * w, w)

    # Centres searched: whole pixels within search_px of (x, y), on each axis.
    x0, x1 = math.ceil(x - search_px), math.floor(x + search_px)
    y0, y1 = math.ceil(y - search_px), math.floor(y + search_px)
    if x1 < x0 or y1 < y0:
        x0 = x1 = round(x)
        y0 = y1 = round(y)

    def evaluate(
        length: float, angle: float, width: float
    ) -> tuple[float, int, int, NDArray[np.float64], NDArray[np.float64]]:
        k = trail_template(length, angle, width)
        num, den = corr.maps(k)
        num, den = num[y0 : y1 + 1, x0 : x1 + 1], den[y0 : y1 + 1, x0 : x1 + 1]
        with np.errstate(divide="ignore", invalid="ignore"):
            snr = np.where(den > 0, num / np.sqrt(np.where(den > 0, den, 1.0)), -np.inf)
        iy, ix = np.unravel_index(int(np.argmax(snr)), snr.shape)
        return float(snr[iy, ix]), int(iy), int(ix), snr, den

    # Stage 1: all lengths and angles at the nominal width.
    trials = _first_stage(max_length_px)
    best = (-math.inf, 0.0, 0.0, NOMINAL_WIDTH_PX)
    for length, angle in trials:
        s = evaluate(length, angle, NOMINAL_WIDTH_PX)[0]
        if s > best[0]:
            best = (s, length, angle, NOMINAL_WIDTH_PX)
    n_templates = len(trials)

    # Stage 2: finer length and angle near the best, then the width.
    _, l1, a1, _ = best
    if l1 > 0:
        step = 180.0 / max(4, math.ceil(math.pi * l1 / 2))
        for f in (0.85, 0.92, 1.0, 1.08, 1.17):
            for j in (-1.0, -0.5, 0.0, 0.5, 1.0):
                length = min(l1 * f, max_length_px)
                angle = (a1 + j * step) % 180.0
                s = evaluate(length, angle, NOMINAL_WIDTH_PX)[0]
                n_templates += 1
                if s > best[0]:
                    best = (s, length, angle, NOMINAL_WIDTH_PX)
    _, l2, a2, _ = best
    for width in WIDTHS_PX:
        s = evaluate(l2, a2, width)[0]
        n_templates += 1
        if s > best[0]:
            best = (s, l2, a2, width)
    _, length, angle, width = best

    flags: list[str] = []
    s, iy, ix, snr_map, _ = evaluate(length, angle, width)
    fy, fx, on_edge = _peak(snr_map, iy, ix)
    if on_edge and snr_map.size > 1:
        flags.append("search_boundary")
    longest = max(t[0] for t in trials)
    if length >= min(max_length_px, longest) * 0.999:
        flags.append("max_length")
    if s <= 0:
        flags.append("nonpositive_flux")
    cx, cy = x0 + fx, y0 + fy

    # Fit the chosen template again at the sub-pixel centre.
    flux, flux_error, snr, bad, marked = _forced(
        resid, w, ok, mark, length, angle, width, cx, cy
    )
    p_flux, p_error, p_snr, _, _ = _forced(
        resid, w, ok, mark, 0.0, 0.0, NOMINAL_WIDTH_PX, x, y
    )
    if bad > 0.2:
        flags.append("bad_pixels")
    return TrailFit(
        x_offset=cx - x,
        y_offset=cy - y,
        offset_px=math.hypot(cx - x, cy - y),
        angle_deg=angle,
        length_px=length,
        width_px=width,
        flux=flux,
        flux_error=flux_error,
        snr=snr,
        point_flux=p_flux,
        point_flux_error=p_error,
        point_snr=p_snr,
        background=background,
        background_rms=rms,
        bad_fraction=bad,
        flagged_fraction=marked,
        n_templates=n_templates,
        flags=tuple(flags),
    )


def _forced(
    resid: NDArray[np.float64],
    w: NDArray[np.float64],
    ok: NDArray[np.bool_],
    mark: NDArray[np.bool_],
    length: float,
    angle: float,
    width: float,
    cx: float,
    cy: float,
) -> tuple[float, float, float, float, float]:
    """Flux, error, S/N, bad fraction and flagged fraction at one centre."""
    ix, iy = round(cx), round(cy)
    k = trail_template(length, angle, width, dx=cx - ix, dy=cy - iy)
    h = k.shape[0] // 2
    sl = (slice(iy - h, iy + h + 1), slice(ix - h, ix + h + 1))
    den = float(np.sum(k * k * w[sl]))
    if not den > 0:
        raise ValueError("no usable pixels under the template")
    num = float(np.sum(k * w[sl] * resid[sl]))
    error = 1.0 / math.sqrt(den)
    bad = 1.0 - float(np.sum(k * k * ok[sl])) / float(np.sum(k * k))
    marked = float(np.sum(k * mark[sl]))
    return num / den, error, num / den / error, bad, marked


class ForcedTrail(BaseModel):
    """One trail template of fixed shape, fitted at one fixed centre."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    flux: float
    flux_error: float
    snr: float
    background: float
    background_rms: float
    bad_fraction: float
    flagged_fraction: float
    flags: tuple[str, ...]


def forced_trail(
    data: ArrayLike,
    error: ArrayLike,
    usable: ArrayLike,
    *,
    x: float,
    y: float,
    length_px: float,
    angle_deg: float,
    width_px: float = NOMINAL_WIDTH_PX,
    flagged: ArrayLike | None = None,
) -> ForcedTrail:
    """Fit one trail of given length, angle and width centred at (x, y).

    The background and the weights are those of measure_trail. There is no
    search, so for independent pixel errors the S/N of noise alone has a
    spread of 1. Unusable pixels (usable False) get zero weight.
    """
    d = np.asarray(data, dtype=float)
    e = np.asarray(error, dtype=float)
    ok = np.asarray(usable, dtype=bool)
    mark = (
        np.zeros(d.shape, dtype=bool)
        if flagged is None
        else np.asarray(flagged, dtype=bool)
    )
    if (
        d.ndim != 2
        or e.shape != d.shape
        or ok.shape != d.shape
        or mark.shape != d.shape
    ):
        raise ValueError("data, error and masks must be 2-D arrays of one shape")
    if not (length_px >= 0 and width_px > 0):
        raise ValueError("length must be >= 0 and width > 0")
    need = length_px / 2 + REACH_WIDTHS * width_px + 2
    ny, nx = d.shape
    if not (
        x - need >= 0 and y - need >= 0 and x + need <= nx - 1 and y + need <= ny - 1
    ):
        raise ValueError("the stamp is too small for this template")
    ok = ok & np.isfinite(d) & np.isfinite(e) & (e > 0)
    background, rms = _background(d, ok)
    w = np.where(ok, 1.0 / np.where(ok, e, 1.0) ** 2, 0.0)
    resid = np.where(ok, d - background, 0.0)
    flux, flux_error, snr, bad, marked = _forced(
        resid, w, ok, mark, length_px, angle_deg, width_px, x, y
    )
    flags = ("bad_pixels",) if bad > 0.2 else ()
    return ForcedTrail(
        flux=flux,
        flux_error=flux_error,
        snr=snr,
        background=background,
        background_rms=rms,
        bad_fraction=bad,
        flagged_fraction=marked,
        flags=flags,
    )

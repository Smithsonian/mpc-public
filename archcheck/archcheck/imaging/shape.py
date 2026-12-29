"""Measure the shape of the source at a reported position with SEP.

SEP (Source Extraction and Photometry) is the SExtractor algorithm as a
Python library. Its moments describe a source without assuming a model:
a cosmic ray is usually sharper than the point spread function (PSF), and
a trail is longer than it is wide. These numbers sit beside the trail fit
as diagnostics. Nothing here decides anything. See docs/hst-image-plan.md,
section 5, for how well they separated asteroid trails from cosmic rays in
a first experiment.

Coordinates are zero-based stamp pixels: x is the column, y is the row.
"""

import math

import numpy as np
import sep
from numpy.typing import ArrayLike
from pydantic import BaseModel, ConfigDict

# Pixels this far above the background, in units of their own error, are
# part of a source. A source must cover the reported position, or have its
# centre this close to it.
THRESHOLD_SIGMA = 3.0
NEAR_PX = 3.0


class SourceShape(BaseModel):
    """The SEP source at the reported position, or found=False.

    a_px and b_px are the RMS lengths of the major and minor axes, in
    pixels; the minor axis of a point source is about the PSF's sigma.
    npix counts the source's pixels above the threshold. peak_fraction is
    its brightest pixel over its summed flux; it is near 1 for a single hot
    pixel. snr is the summed flux over the root sum of squared errors of its
    pixels. Unusable pixels are left out.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    found: bool
    x_offset: float | None = None
    y_offset: float | None = None
    a_px: float | None = None
    b_px: float | None = None
    elongation: float | None = None
    theta_deg: float | None = None
    npix: int | None = None
    peak_fraction: float | None = None
    snr: float | None = None
    threshold_sigma: float = THRESHOLD_SIGMA


def measure_shape(
    data: ArrayLike,
    error: ArrayLike,
    usable: ArrayLike,
    *,
    x: float,
    y: float,
    background: float,
) -> SourceShape:
    """Find the SEP source at (x, y) in a stamp and report its shape.

    background is subtracted first, for example the trail fit's. Unusable
    pixels (usable False) are masked. SEP smooths the image with its default
    3 x 3 kernel before applying the threshold, as SExtractor does, so even
    a single pixel's source covers about 9 pixels. No deblending is done,
    so touching sources count as one.
    """
    d = np.asarray(data, dtype=np.float64)
    e = np.asarray(error, dtype=np.float64)
    ok = np.asarray(usable, dtype=bool)
    if d.shape != e.shape or d.shape != ok.shape or d.ndim != 2:
        raise ValueError("data, error and usable must be 2-D arrays of one shape")
    if not math.isfinite(background):
        raise ValueError("background must be finite")
    iy, ix = round(y), round(x)
    if not (0 <= iy < d.shape[0] and 0 <= ix < d.shape[1]):
        raise ValueError("the position must lie in the stamp")
    bad = ~ok | ~np.isfinite(d) | ~np.isfinite(e) | (e <= 0)
    image = np.ascontiguousarray(np.where(bad, 0.0, d - background))
    sigma = np.ascontiguousarray(np.where(bad, 1.0, e))
    objects, segmap = sep.extract(
        image,
        THRESHOLD_SIGMA,
        err=sigma,
        mask=np.ascontiguousarray(bad),
        minarea=1,
        deblend_cont=1.0,
        clean=False,
        segmentation_map=True,
    )
    label = int(segmap[iy, ix])
    if label == 0 and len(objects):
        dist = np.hypot(objects["x"] - x, objects["y"] - y)
        j = int(np.argmin(dist))
        label = j + 1 if dist[j] <= NEAR_PX else 0
    if label == 0:
        return SourceShape(found=False)
    o = objects[label - 1]
    pixels = segmap == label
    a, b = float(o["a"]), float(o["b"])
    flux = float(o["flux"])
    return SourceShape(
        found=True,
        x_offset=float(o["x"]) - x,
        y_offset=float(o["y"]) - y,
        a_px=a,
        b_px=b,
        elongation=a / b if b > 0 else None,
        theta_deg=math.degrees(float(o["theta"])) % 180,
        npix=int(o["npix"]),
        peak_fraction=float(o["peak"]) / flux if flux > 0 else None,
        snr=flux / float(np.sqrt(np.sum(sigma[pixels] ** 2))),
    )

"""The signal at a reported DECam (W84) position: NSC first, then the pixels.

Diagnostic only: nothing here changes a verdict. Part A has already
found the exposure (``decam.find_products``). Then:

1. NSC DR2 (``nsc.find_detection``), about 4 s. A row within 1 arcsec in
   that exposure shows there was a signal, and the image is not fetched.
2. Otherwise, whether NSC had no row, does not cover the date, or could
   not be asked, the image itself is measured
   (``decam.measure_instcal``, 30 s to a few minutes). A missing NSC row
   is never the answer.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from archcheck.adapters.base import ArchiveAPIError, HttpClient, SourceUnavailable
from archcheck.imaging import decam, nsc
from archcheck.imaging.nsc import NscCheck


class W84Signal(BaseModel):
    """Which step answered, and what each step that ran found."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    answered_by: Literal["nsc", "pixels"]
    nsc: NscCheck | None = None
    nsc_error: str | None = None  # why NSC could not be asked
    pixels: decam.DecamMeasurement | None = None


def measure_w84(
    products: decam.InstcalProducts,
    ra_deg: float,
    dec_deg: float,
    mid_utc: str,
    *,
    headers: list[dict[str, Any]] | None = None,
    nsc_http: HttpClient | None = None,
    http: HttpClient | None = None,
    cutout_http: HttpClient | None = None,
) -> W84Signal:
    """The signal at (ra, dec) in the exposure products, NSC first.

    Errors from measuring the image itself are raised as
    ``decam.measure_instcal`` raises them.
    """
    check: NscCheck | None = None
    error: str | None = None
    try:
        check = nsc.find_detection(
            products.stem, ra_deg, dec_deg, mid_utc, http=nsc_http
        )
    except (SourceUnavailable, ArchiveAPIError) as exc:
        error = f"{type(exc).__name__}: {exc}"
    if check is not None and check.status is nsc.NscStatus.MATCHED:
        return W84Signal(answered_by="nsc", nsc=check)
    pixels = decam.measure_instcal(
        products,
        ra_deg,
        dec_deg,
        headers=headers,
        http=http,
        cutout_http=cutout_http,
    )
    return W84Signal(answered_by="pixels", nsc=check, nsc_error=error, pixels=pixels)

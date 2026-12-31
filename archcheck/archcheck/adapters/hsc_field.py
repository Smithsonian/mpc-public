"""The field of view of Hyper Suprime-Cam (HSC) on the Subaru Telescope.

Two adapters use it: ``smoka_hsc`` and ``cadc_subaru``. Both archives give the
telescope pointing of an exposure, but not the position angle of the camera.
So the outline of each CCD is not known, and the footprint is a circle.

The radius was measured on 2026-12-30, on 357 exposures of 2016 to 2019, whose
CCDs were tied to Gaia stars (``docs/subaru/README.md``):

* The farthest pixel of a science CCD was 0.8756 degrees from the listed
  pointing. This includes the pointing error, which was at most 6.7 arcsec.
* So a circle of 0.90 degrees held every science CCD of these exposures, with 88
  arcsec to spare. They were taken in the r and i bands. In other bands and later
  years, no published observation with the right time lies just outside the circle.
* About 29 % of the circle is on no CCD (gaps, and the space outside the
  mosaic). A position there counts as covered. So the coverage level is
  "field".
"""

from __future__ import annotations

from archcheck.models import Footprint

FIELD_RADIUS_DEG = 0.90


def field_footprint(ra_deg: float, dec_deg: float) -> Footprint:
    """Return the field circle for one telescope pointing."""
    return Footprint(
        kind="circle", center=(ra_deg % 360.0, dec_deg), radius_deg=FIELD_RADIUS_DEG
    )

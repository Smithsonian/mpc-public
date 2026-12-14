"""Adapter for NOIRLab Data Lab's NSC DR2 image table through TAP: DECam (W84), fallback only.

Archive documentation: https://datalab.noirlab.edu/nscdr2/index.php
Endpoint used:        GET https://datalab.noirlab.edu/tap/sync (TAP, ADQL, VOTable)
Table:                ivoa_nsc_dr2.siav1 (one row per CCD per product)
Published rate limit: none published; 1 request/s, 1 at a time.

The NOIRLab Source Catalog DR2 has a detection catalogue and an index of
calibrated (InstCal) DECam CCD images. This adapter reads only the image
index, so it answers questions 1 and 2 (exposure and coverage), not 3. It is a copy made from the NOIRLab Astro Data Archive, and it is
updated later than the archive. So it is registered as a fallback. It can
confirm an observation while the official archive is unreachable. If it finds
nothing, this never counts.

Why TAP and not the SIA endpoint (``/sia/nsc_dr2``)? Both read the same
table. But on 2026-12-09 the SIA endpoint matched only CCDs whose centre lay
within about SIZE/2 of the position. Then it failed for hours with "Cannot
connect to database", while TAP kept answering. TAP also returns the corners
of each CCD and accepts a time limit. So the query is bounded in time, sky and
rows.

Conventions (checked live on 2026-12-09, see the cassette README):

* ``date_obs`` is the header DATE-OBS, the exposure start in UTC. ``mjd_obs``
  is the same instant as an MJD. It is indexed, and the adapter uses it for
  the window. The adapter declares START / UTC.
* ``exptime`` is in seconds.
* ``ra1, dec1 ... ra4, dec4`` are the CCD's corners in order. They are the
  footprint of each CCD.
* ``access_url`` is a cutout URL for that CCD, kept for a later signal check.
* NSC DR2 also holds images from other cameras: Mosaic3 on the KPNO Mayall
  4-m and 90Prime on the Bok 2.3-m. Their file names start with ``k4m_`` and
  ``ksb_``. DECam file names start with ``c4d_``. A row for another camera
  could falsely confirm a W84 observation, so it is refused.
* Errors come back as HTTP 200 with a VOTable whose QUERY_STATUS is ERROR,
  even when CSV was asked for.
"""

from __future__ import annotations

from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    SkyRegion,
    TimeWindow,
    corners_to_footprint,
    radec_box,
)
from archcheck.adapters.tap import tap_query

TAP_URL = "https://datalab.noirlab.edu/tap/sync"
TABLE = "ivoa_nsc_dr2.siav1"
# Distance from a CCD centre to its corners, with room to spare.
CCD_REACH_DEG = 0.2  # > DECam CCD half-diagonal (0.167 deg)
# DECam file names start with this (CTIO 4-m, DECam).
DECAM_PREFIX = "c4d_"
CORNERS = ("ra1", "dec1", "ra2", "dec2", "ra3", "dec3", "ra4", "dec4")
COLUMNS = ("access_url", "s_ra", "s_dec", *CORNERS, "date_obs", "exptime", "prodtype")


class DatalabNscAdapter(ArchiveAdapter):
    """DECam CCD images from the NSC DR2 table through Data Lab TAP (fallback only)."""

    name: ClassVar[str] = "datalab_nsc"
    obscodes: ClassVar[frozenset[str]] = frozenset({"W84"})
    time_scale = "UTC"
    time_convention = "START"

    max_rows_per_query: ClassVar[int] = 5_000
    max_region_deg: ClassVar[float] = 1.0
    max_exptime_s: ClassVar[float] = 1800.0  # the longest DECam exposures are 1600 s
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"datalab.noirlab.edu"})

    def build_query(self, window: TimeWindow, region: SkyRegion) -> str:
        """Return the ADQL for one bounded search.

        This method is public so that tests can check the bounds.

        The query selects CCD images that start in ``window``. The centre of each
        CCD must lie within the region, made larger by ``CCD_REACH_DEG``. So the
        query returns every CCD that could touch the region.
        """
        where = [
            "prodtype = 'image'",
            f"mjd_obs BETWEEN {window.start_mjd!r} AND {window.end_mjd!r}",
            *radec_box(region, CCD_REACH_DEG).adql("s_ra", "s_dec"),
        ]
        return f"SELECT {', '.join(COLUMNS)} FROM {TABLE} WHERE {' AND '.join(where)}"

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        return tap_query(
            self.http,
            TAP_URL,
            self.build_query(window, region),
            columns=COLUMNS,
            max_rows=self.max_rows_per_query,
            service="NSC TAP",
        )

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        url = row["access_url"] or ""
        if row["prodtype"] != "image":
            raise ArchiveAPIError(f"NSC TAP returned a non-image row: {url[:120]}")
        if not (row["date_obs"] and row["exptime"] and url):
            raise ArchiveAPIError(f"NSC row missing time, exposure or URL: {url[:120]}")
        try:
            exptime = float(row["exptime"])
            corners = [float(row[c]) for c in CORNERS]
        except (TypeError, ValueError) as exc:
            # Never drop a row without telling anyone. Raise an error, so that the
            # fallback counts as failed.
            raise ArchiveAPIError(
                f"NSC row has a missing or non-numeric value: {url[:120]}"
            ) from exc
        ref = url.split("siaRef=", 1)[-1].split("&", 1)[0]
        extn = url.split("extn=", 1)[1].split("&", 1)[0] if "extn=" in url else None
        if not ref.startswith(DECAM_PREFIX):
            raise ArchiveAPIError(f"NSC row is not a DECam image: {ref[:120]}")
        return self.exposure(
            exposure_id=ref.split(".fits", 1)[0],
            ccd=extn,
            time_native=row["date_obs"],
            exptime_s=exptime,
            footprint=corners_to_footprint(corners),
            coverage_level="detector",
            extra={"cutout_url": url, "image_url": url.split("&POS=", 1)[0]},
        )

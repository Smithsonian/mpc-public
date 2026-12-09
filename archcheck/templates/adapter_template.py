"""Adapter for <ARCHIVE NAME>.

Archive documentation: <URL>          # TODO: required
Endpoint used:        <URL>           # TODO: required
Published rate limit: <value or "none published">  # TODO: required

To use this template:

1. Copy this file to archcheck/adapters/<archive_name>.py.
2. Fill in every TODO.
3. Add the class to ADAPTER_CLASSES in archcheck/adapters/__init__.py.
4. Add a registry entry (status = "proposed") and a fixture file.

See CLAUDE.md for the rules.
"""

from __future__ import annotations

from typing import ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    Coverage,
    Exposure,
    SkyRegion,
    TimeWindow,
)


class TODOArchiveAdapter(ArchiveAdapter):
    """One-line description of the archive and what this adapter queries."""

    # --- identity ------------------------------------------------------------
    name: ClassVar[str] = "todo_archive"  # = module file name
    obscodes: ClassVar[frozenset[str]] = frozenset({"XXX"})

    # --- conventions (cite the archive docs in the PR) ------------------------
    time_scale: ClassVar[str] = "UTC"  # UTC | TAI | TT
    time_convention: ClassVar[str] = "START"  # START | MID
    exptime_unit: ClassVar[str] = "s"
    footprint_precision: ClassVar[str] = "ccd"  # ccd | exposure | pointing | server

    # --- polite use of the archive -------------------------------------------
    rate_limit_per_s: ClassVar[float] = 1.0
    max_concurrency: ClassVar[int] = 1
    max_rows_per_query: ClassVar[int] = 10_000
    max_window_days: ClassVar[float] = 1.0
    max_region_deg: ClassVar[float] = 3.0
    max_exptime_s: ClassVar[float] = 3600.0

    # --- access ---------------------------------------------------------------
    requires_credential: ClassVar[bool] = False
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"TODO.example.org"})

    def coverage(self, obscode: str) -> Coverage:
        """Return the date range this source serves for obscode."""
        # TODO: return a fixed range, or query the archive's status/version endpoint.
        raise NotImplementedError

    def find_exposures(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[Exposure]:
        """Return every exposure (or CCD) whose start is in window and footprint overlaps region.

        Return native times only. Do not filter by match quality. Do not return
        verdicts. On failure, raise SourceUnavailable, CredentialError or
        ArchiveAPIError. Raise ResultTruncated if the row limit is reached.
        Never return [] on error.
        """
        # TODO: build ONE bounded query from window and region.
        # data = self.http.request_json("GET", url, params=...)
        # rows = _parse(data)                 # private helper allowed
        # if len(rows) >= self.max_rows_per_query: raise ResultTruncated(...)
        # return [Exposure(archive=self.name, exposure_id=..., ccd=...,
        #                  time_native=..., time_scale=..., time_convention=...,
        #                  exptime_s=..., footprint=Footprint(...)) for row in rows]
        raise NotImplementedError

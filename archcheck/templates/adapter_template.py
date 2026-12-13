"""Adapter for <ARCHIVE NAME>.

Archive documentation: <URL>          # TODO: required
Endpoint used:        <URL>           # TODO: required
Published rate limit: <value or "none published">  # TODO: required

To use this template:

1. Copy this file to archcheck/adapters/<archive_name>.py.
2. Fill in every TODO.
3. Add the class to ADAPTER_CLASSES in archcheck/adapters/__init__.py.
4. Add a registry entry (status = "testing") and a fixture file.

The base class does the shared steps: it refuses other obscodes, raises
ResultTruncated at the row limit, and applies the time window when the
archive cannot. This adapter only builds the query and reads the rows.
For a TAP service, use archcheck.adapters.tap.tap_query.

See AGENTS.md for the rules.
"""

from __future__ import annotations

from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    Exposure,
    SkyRegion,
    TimeWindow,
    corners_to_footprint,
)


class TODOArchiveAdapter(ArchiveAdapter):
    """One-line description of the archive and what this adapter queries."""

    # --- identity ------------------------------------------------------------
    name: ClassVar[str] = "todo_archive"  # = module file name
    obscodes: ClassVar[frozenset[str]] = frozenset({"XXX"})

    # --- conventions (cite the archive docs in the PR) ------------------------
    time_scale = "UTC"  # UTC | TAI | TT
    time_convention = "START"  # START | MID
    time_format = "isot"  # isot | mjd | jd (then also set time_zero_jd)

    # --- polite use of the archive -------------------------------------------
    rate_limit_per_s: ClassVar[float] = 1.0
    max_rows_per_query: ClassVar[int] = 10_000
    max_window_days: ClassVar[float] = 1.0
    max_region_deg: ClassVar[float] = 3.0
    max_exptime_s: ClassVar[float] = 3600.0

    # --- access: the HTTP client refuses every other host ---------------------
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"TODO.example.org"})

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        """Send ONE bounded query and return every row of the answer.

        Do not filter by match quality. Do not return verdicts. On failure,
        raise SourceUnavailable, CredentialError or ArchiveAPIError. Never
        return [] on error. Never drop a row.
        """
        # TODO: build the query from window and region, for example with
        # archcheck.adapters.base.radec_box(region, reach_deg). Compare
        # window.start_mjd and window.end_mjd with the archive's own time
        # column, as they are (AGENTS.md rule 3).
        # TODO: send the row limit (self.max_rows_per_query) to the archive.
        # If the archive can also cut off an answer at a limit of its own,
        # check its sign for that and raise ResultTruncated (AGENTS.md rule 7).
        # data = self.http.request_json("GET", url, params=...)
        # return _rows(data)
        raise NotImplementedError

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        """Turn one row into an Exposure, with native times only."""
        # TODO: raise ArchiveAPIError if a needed value is missing.
        return self.exposure(
            exposure_id=row["TODO"],
            time_native=row["TODO"],
            exptime_s=float(row["TODO"]),
            # Use self.area(...) for an exposure search (set level="detector"
            # if the footprint is one CCD), or self.point(...) for a position
            # lookup. See models.Route.
            coverage=self.area(corners_to_footprint([row["TODO"]])),
        )

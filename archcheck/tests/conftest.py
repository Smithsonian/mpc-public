"""Offline test helpers.

* ``FakeArchive`` is an adapter that returns fixed exposures, for tests of the core.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from archcheck.adapters.base import ArchiveAdapter
from archcheck.footprint import contains
from archcheck.models import Exposure, Footprint
from archcheck.timing import start_utc_mjd


@dataclass
class NoHttp:
    """Stands in for an adapter's HTTP client in tests that send no request."""

    n_requests: int = 0
    allowed_hosts: frozenset[str] | None = None


def no_http() -> NoHttp:
    """An HTTP client for an adapter that never sends a request."""
    return NoHttp()


class FakeArchive(ArchiveAdapter):
    """An adapter that returns fixed exposures, without HTTP.

    ``error``: raise this instead of answering.
    """

    name: ClassVar[str] = "fake"
    obscodes: ClassVar[frozenset[str]] = frozenset()
    time_scale = "UTC"
    time_convention = "MID"

    def __init__(self, label, exposures=(), obscodes=("W84",), error=None):
        super().__init__(http=no_http())
        self.label = label
        self.exposures = list(exposures)
        self.obscodes = frozenset(obscodes)  # type: ignore[misc]
        self.error = error
        self.calls = 0

    def _query(self, obscode, window, region):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return list(self.exposures)

    def _exposure(self, row, obscode, region):
        return row


class RegionArchive(FakeArchive):
    """A fake archive that honours the query, as a real archive does.

    It returns only the exposures that start in the window and whose footprint
    comes within ``region.radius_deg`` of the region's centre. (``FakeArchive``
    ignores both, so it cannot catch a planning mistake.)
    """

    def __init__(self, label, exposures=(), obscodes=("W84",)):
        super().__init__(label, exposures, obscodes=obscodes)
        self.queries = []

    def _query(self, obscode, window, region):
        self.calls += 1
        self.queries.append((window, region))
        starts = start_utc_mjd(self.exposures)
        return [
            e
            for e, t in zip(self.exposures, starts, strict=True)
            if window.start_mjd <= t <= window.end_mjd
            and contains(e.footprint, region.ra_deg, region.dec_deg, region.radius_deg)[
                0
            ]
        ]


def mid_exposure(archive, mid_utc, center, radius_deg=1.0, exptime_s=30.0, eid="x"):
    """One exposure given by its UTC mid-time, with a circular footprint."""
    return Exposure(
        archive=archive,
        exposure_id=eid,
        time_native=mid_utc,
        time_scale="UTC",
        time_convention="MID",
        exptime_s=exptime_s,
        footprint=Footprint(kind="circle", center=center, radius_deg=radius_deg),
    )

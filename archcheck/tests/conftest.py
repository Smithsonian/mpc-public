"""Offline test helpers.

* ``FakeTransport`` replays prepared responses and records requests.
* ``FakeArchive`` is an adapter that returns fixed exposures, for tests of the core.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import pytest

from archcheck.adapters.base import ArchiveAdapter, HttpClient
from archcheck.footprint import contains
from archcheck.models import Coverage, Exposure, Footprint
from archcheck.registry import Registry, load_registry
from archcheck.timing import ExposureTimes, exposure_times_many, start_utc_mjd

CASSETTES = Path(__file__).parent / "adapters" / "cassettes"


def cassette(adapter: str, name: str) -> Any:
    return json.loads((CASSETTES / adapter / f"{name}.json").read_text())


@dataclass
class FakeResponse:
    status_code: int
    body: Any = None
    headers: dict[str, str] = field(default_factory=dict)
    raw_text: str | None = None

    @property
    def text(self) -> str:
        return self.raw_text if self.raw_text is not None else json.dumps(self.body)

    def json(self) -> Any:
        if self.raw_text is not None:
            return json.loads(self.raw_text)
        return self.body


@dataclass
class FakeTransport:
    """Each call takes the next item from the list: a FakeResponse, or an exception to raise."""

    queue: list[Any] = field(default_factory=list)
    repeat_last: bool = False
    requests: list[dict[str, Any]] = field(default_factory=list)

    def __call__(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append({"method": method, "url": url, **kwargs})
        item = (
            self.queue[0]
            if (self.repeat_last and len(self.queue) == 1)
            else self.queue.pop(0)
        )
        if isinstance(item, BaseException):
            raise item
        return item


def votable(columns: dict[str, tuple[str, str | None]], rows: list[list[Any]]) -> str:
    """A TAP answer as a VOTable. ``columns`` maps each name to (datatype, unit)."""
    fields = "".join(
        f'<FIELD name="{name}" datatype="{kind}"'
        + (' arraysize="*"' if kind == "char" else "")
        + (f' unit="{unit}"' if unit else "")
        + "/>"
        for name, (kind, unit) in columns.items()
    )
    cells = "".join(
        "<TR>"
        + "".join("<TD/>" if v is None else f"<TD>{v}</TD>" for v in row)
        + "</TR>"
        for row in rows
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<VOTABLE xmlns="http://www.ivoa.net/xml/VOTable/v1.3" version="1.4">'
        '<RESOURCE type="results"><INFO name="QUERY_STATUS" value="OK"/>'
        f"<TABLE>{fields}<DATA><TABLEDATA>{cells}</TABLEDATA></DATA></TABLE>"
        "</RESOURCE></VOTABLE>"
    )


def make_client(transport: FakeTransport) -> HttpClient:
    sleeps: list[float] = []
    client = HttpClient(
        rate_limit_per_s=1000.0,
        transport=transport,
        sleep=sleeps.append,
        backoff_s=0.01,
    )
    client.sleeps = sleeps  # type: ignore[attr-defined]
    return client


def no_http() -> HttpClient:
    """An HTTP client for an adapter that never sends a request."""
    return make_client(FakeTransport([]))


@pytest.fixture
def ok_fixture() -> FakeResponse:
    """A live NOIRLab answer: five exposures, one of them c4d_140428_080931_ori."""
    return FakeResponse(200, cassette("noirlab_archive", "find_fixture_exposure"))


@pytest.fixture
def ok_empty() -> FakeResponse:
    return FakeResponse(200, cassette("noirlab_archive", "find_empty"))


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
            and contains(
                e.coverage.footprint, region.ra_deg, region.dec_deg, region.radius_deg
            )[0]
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
        coverage=Coverage(
            kind="area",
            footprint=Footprint(kind="circle", center=center, radius_deg=radius_deg),
        ),
    )


def all_active(
    obscode: str | None = None, registry: Registry | None = None
) -> Registry:
    """A copy of the registry (by default the packaged one) with every source active.

    The packaged registry ships every source as "testing", which is never
    asked. End-to-end tests use this copy. With ``obscode``, the copy holds
    only that obscode's sources, so a test needs only their adapters.
    """
    r = registry or load_registry()
    return r.model_copy(
        update={
            "source": tuple(
                s.model_copy(update={"status": "active"})
                for s in r.source
                if obscode is None or s.obscode == obscode
            )
        }
    )


def exposure_times(exposure: Exposure) -> ExposureTimes:
    """The UTC start and mid of one exposure (the core converts many at once)."""
    return exposure_times_many([exposure])[0]


def registry_for(obscode: str, registry: Registry | None = None) -> Registry:
    """The registry with only the sources for ``obscode``.

    Checker needs an adapter for every active official source. A test that
    loads only one obscode's adapters uses this registry.
    """
    r = registry or load_registry()
    return r.model_copy(
        update={"source": tuple(s for s in r.source if s.obscode == obscode)}
    )

"""Tests of the adapter base class and of sub-region queries.

These tests PASS on commit d0451a0. They cover code that had no test: the
shared steps of ``ArchiveAdapter.find_exposures`` and the executor's
sub-region path. Every adapter relies on these steps.
"""

from datetime import UTC, datetime

import pytest
from conftest import FakeArchive, FakeTransport, make_client, mid_exposure

from archcheck import Checker, Decision, make_tracklet
from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    ResultTruncated,
    SourceUnavailable,
)
from archcheck.models import Footprint, SkyRegion, TimeWindow
from archcheck.registry import Registry

CODE = "T01"  # a placeholder obscode
NOW = datetime(2026, 12, 12, tzinfo=UTC)
WINDOW = TimeWindow(start_mjd=57981.40, end_mjd=57981.42)
REGION = SkyRegion(ra_deg=351.0, dec_deg=-1.5, radius_deg=0.5)
FIELD = Footprint(kind="circle", center=(351.0, -1.5), radius_deg=1.1)


class Rows(ArchiveAdapter):
    """An adapter whose archive answers with the prepared rows."""

    name = "rows"
    obscodes = frozenset({CODE})
    time_scale = "TAI"
    time_convention = "START"
    time_format = "mjd"
    max_rows_per_query = 3

    def __init__(self, rows):
        super().__init__(http=make_client(FakeTransport([])))
        self.rows = rows
        self.parsed = 0

    def _query(self, obscode, window, region):
        return list(self.rows)

    def _exposure(self, row, obscode, region):
        self.parsed += 1
        return self.exposure(
            exposure_id=str(row), time_native=str(row), exptime_s=30.0, footprint=FIELD
        )


class ClientSideWindow(Rows):
    server_applies_window = False


def test_exposure_copies_the_adapter_name_and_time_conventions():
    (e,) = Rows([57981.41]).find_exposures(CODE, WINDOW, REGION)
    assert (e.archive, e.time_scale, e.time_convention, e.time_format) == (
        "rows",
        "TAI",
        "START",
        "mjd",
    )


def test_obscode_the_adapter_does_not_serve_is_refused():
    with pytest.raises(ValueError, match="does not serve"):
        Rows([]).find_exposures("ZZZ", WINDOW, REGION)


def test_full_answer_is_truncated_before_any_row_is_read():
    adapter = Rows([57981.41, 57981.41, 57981.41])
    with pytest.raises(ResultTruncated):
        adapter.find_exposures(CODE, WINDOW, REGION)
    assert adapter.parsed == 0


def test_server_side_window_keeps_every_row():
    assert len(Rows([57000.0, 57981.41]).find_exposures(CODE, WINDOW, REGION)) == 2


def test_client_side_window_keeps_only_exposures_that_start_in_it():
    found = ClientSideWindow([57000.0, 57981.41]).find_exposures(CODE, WINDOW, REGION)
    assert [e.exposure_id for e in found] == ["57981.41"]


def test_client_side_window_is_applied_in_utc():
    # 57981.42 TAI is 37 s before 57981.42 UTC, so it starts inside the window.
    # 57981.4204 TAI is 34.56 s after the window's end in TAI, so 2.44 s before
    # the end in UTC: also inside. 57981.4205 TAI is 6.2 s after the end in UTC.
    found = ClientSideWindow([57981.4204, 57981.4205]).find_exposures(
        CODE, WINDOW, REGION
    )
    assert [e.exposure_id for e in found] == ["57981.4204"]


def test_client_side_window_slack_widens_the_window():
    class Slack(ClientSideWindow):
        window_slack_s = 10.0

    found = Slack([57981.4205]).find_exposures(CODE, WINDOW, REGION)
    assert len(found) == 1


def test_unreadable_time_is_an_api_error_when_the_window_is_applied_here():
    with pytest.raises(ArchiveAPIError, match="unreadable"):
        ClientSideWindow(["not a time"]).find_exposures(CODE, WINDOW, REGION)


# ---------------------------------------------------------------- sub-regions


def entry(adapter, role, priority):
    return {
        "obscode": CODE,
        "adapter": adapter,
        "role": role,
        "priority": priority,
        "status": "active",
        "coverage_start": "2012-09-01",
        "coverage_end": "open",
    }


class SmallRegion(FakeArchive):
    max_region_deg = 1.0


def test_fallback_with_a_smaller_region_limit_is_asked_once_per_sub_region():
    mid = "2017-08-16T09:58:42.000"
    registry = Registry(
        registry_version="test",
        source=(
            entry("archive", "authoritative", 0),
            entry("fallback", "fallback", 1),
        ),
    )
    down = FakeArchive("archive", obscodes=(CODE,), error=SourceUnavailable("503"))
    fallback = SmallRegion(
        "fallback",
        [mid_exposure("fallback", mid, (351.0, -1.5), 3.0, 90.0)],
        obscodes=(CODE,),
    )
    c = Checker(registry=registry, adapters={"archive": down, "fallback": fallback})
    # Two positions 1.4 deg apart: one group for the 3 deg authoritative
    # adapter, two sub-regions for the 1 deg fallback.
    trk = make_tracklet(CODE, [mid, mid], [350.3, 351.7], [-1.5, -1.5], tracklet_id="t")
    res = c.check_tracklet(trk, now=NOW)
    assert res.decision is Decision.PASS
    assert down.calls == 1 and fallback.calls == 2

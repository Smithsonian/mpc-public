"""Tests of the adapter base class and of sub-region queries.

They cover the shared steps of ``ArchiveAdapter.find_exposures`` and the
executor's sub-region path. Every adapter relies on these steps.
"""

from datetime import UTC, datetime

import pytest
from astropy import units as u
from astropy.time import Time
from conftest import FakeArchive, mid_exposure, no_http

from archcheck import Checker, Decision, Reason, make_tracklet
from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    ResultTruncated,
    SourceUnavailable,
)
from archcheck.models import Coverage, Detection, Footprint, SkyRegion, TimeWindow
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
        super().__init__(http=no_http())
        self.rows = rows
        self.parsed = 0

    def _query(self, obscode, window, region):
        return list(self.rows)

    def _exposure(self, row, obscode, region):
        self.parsed += 1
        return self.exposure(
            exposure_id=str(row),
            time_native=str(row),
            exptime_s=30.0,
            coverage=self.area(FIELD),
        )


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


def test_only_exposures_that_start_in_the_window_are_kept():
    found = Rows([57000.0, 57981.41]).find_exposures(CODE, WINDOW, REGION)
    assert [e.exposure_id for e in found] == ["57981.41"]


def test_the_window_is_applied_in_utc():
    # 57981.42 TAI is 37 s before 57981.42 UTC, so it starts inside the window.
    # 57981.4204 TAI is 34.56 s after the window's end in TAI, so 2.44 s before
    # the end in UTC: also inside. 57981.4205 TAI is 6.2 s after the end in UTC.
    found = Rows([57981.4204, 57981.4205]).find_exposures(CODE, WINDOW, REGION)
    assert [e.exposure_id for e in found] == ["57981.4204"]


def test_window_slack_widens_the_window():
    class Slack(Rows):
        window_slack_s = 10.0

    found = Slack([57981.4205]).find_exposures(CODE, WINDOW, REGION)
    assert len(found) == 1


def test_unreadable_time_is_an_api_error():
    with pytest.raises(ArchiveAPIError, match="unreadable"):
        Rows(["not a time"]).find_exposures(CODE, WINDOW, REGION)


@pytest.mark.parametrize("order", [1, -1])
def test_the_window_does_not_hide_conflicting_rows(order):
    # Review of #117 (PerezHz): two rows for one exposure, one inside the
    # window and one just outside it. The window must not remove the second
    # row before the two are compared, or the decision would depend on which
    # other observations share the query.
    class SameID(Rows):
        def _exposure(self, row, obscode, region):
            exp = super()._exposure(row, obscode, region)
            return exp.model_copy(update={"exposure_id": "same"})

    rows = [57981.4204, 57981.4205][::order]
    with pytest.raises(ArchiveAPIError, match="disagree"):
        SameID(rows).find_exposures(CODE, WINDOW, REGION)


class NativeColumn(Rows):
    """An archive that applies the window it receives to its own time column.

    It compares the numbers it receives with its native MJD values, with no
    conversion, as a TAP service with a WHERE clause on its time column does.
    """

    max_rows_per_query = 100

    def _query(self, obscode, window, region):
        self.asked = window
        return [r for r in self.rows if window.start_mjd <= r <= window.end_mjd]


@pytest.mark.parametrize(
    ("scale", "convention", "exptime_s", "report", "expected"),
    [
        ("TAI", "START", 45.0, "mid", Decision.PASS),
        ("TT", "START", 45.0, "mid", Decision.PASS),
        ("UTC", "MID", 300.0, "start", Reason.START_TIME),
        ("TAI", "MID", 3000.0, "start", Reason.START_TIME),
    ],
)
def test_an_archive_that_applies_the_window_to_its_own_column_finds_the_exposure(
    scale, convention, exptime_s, report, expected
):
    # Review of #117: a TAI column read 37 s later than UTC, so the window
    # that ended 1 s after the reported mid-time missed a 45 s exposure.
    start_utc = Time("2017-08-16T09:58:00", scale="utc")
    native = (
        start_utc.tai
        if scale == "TAI"
        else start_utc.tt
        if scale == "TT"
        else start_utc
    )
    if convention == "MID":
        native = native + exptime_s / 2 * u.s
    reported = start_utc + (exptime_s / 2 if report == "mid" else 0.0) * u.s

    class Archive(NativeColumn):
        time_scale = scale
        time_convention = convention

        def _exposure(self, row, obscode, region):
            return self.exposure(
                exposure_id="e",
                time_native=repr(row),
                exptime_s=exptime_s,
                coverage=self.area(FIELD),
            )

    archive = Archive([float(native.mjd)])
    registry = Registry(
        registry_version="test", source=(entry("rows", "authoritative", 0),)
    )
    c = Checker(registry=registry, adapters={"rows": archive})
    res = c.check_observation(CODE, reported.utc.isot, 351.0, -1.5, now=NOW)
    assert expected in (res.decision, res.reason)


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
        "covers_all_telescopes": role == "authoritative",
    }


class Routed(Rows):
    """An adapter that gives the records it is told to, whatever its route."""

    def __init__(self, route, coverage, detection=None):
        super().__init__([1])
        self.route = route
        self.coverage = coverage
        self.detection = detection

    def _query_ids(self, obscode, ids):
        return [1]

    def _exposure(self, row, obscode, region):
        return self.exposure(
            exposure_id="e",
            time_native="57981.41",
            exptime_s=30.0,
            coverage=self.coverage,
            detection=self.detection,
        )


AREA = Coverage(kind="area", footprint=FIELD)
POINT = Coverage(kind="point", position=(351.0, -1.5))
FOUND = Detection(source_id="LSST-AP-DS-1")


@pytest.mark.parametrize(
    ("route", "coverage", "detection", "ok"),
    [
        ("exposure_search", AREA, None, True),
        ("exposure_search", POINT, None, False),
        ("exposure_search", AREA, FOUND, False),
        ("position_lookup", POINT, None, True),
        ("position_lookup", AREA, None, False),
        ("detection_id", POINT, FOUND, True),
        ("detection_id", POINT, None, False),
        ("detection_id", AREA, FOUND, False),
    ],
)
def test_the_records_must_fit_the_route(route, coverage, detection, ok):
    # For example, a point from an exposure search would be read as "this
    # position is covered", and an area from a detection source would let any
    # position match the detection.
    a = Routed(route, coverage, detection)
    ids = ["LSST-AP-DS-1"] if route == "detection_id" else []
    if ok:
        assert len(a.find_exposures(CODE, WINDOW, REGION, ids)) == 1
    else:
        with pytest.raises(ArchiveAPIError, match="needs"):
            a.find_exposures(CODE, WINDOW, REGION, ids)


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

"""Regression tests from the second round of review of pull request #117.

The N tests (N1, N2, ...) failed on commit 7081d14, each for the defect it
names in the report "archcheck PR #117: what still needs work". The last
section tests behaviour that the report found untested.

``PointLookup`` stands in for an archive that answers "does an image contain
this position?" and gives no footprint. It follows the pattern of the SSOIS
adapter in pull request #122: a tiny ``max_region_deg``, and each image
reported as a circle of zero radius at the queried position. If the fix
changes how such evidence is written, change ``PointLookup`` in the same way.
"""

import logging
from datetime import UTC, datetime, timedelta

import pytest
from conftest import (
    FakeArchive,
    FakeTransport,
    RegionArchive,
    make_client,
    mid_exposure,
)

from archcheck import Checker, Decision, Reason, make_tracklet
from archcheck.adapters.base import ArchiveAdapter, SourceUnavailable
from archcheck.footprint import angular_separation_deg
from archcheck.models import Footprint
from archcheck.registry import Registry

CODE = "T01"  # a placeholder obscode
NOW = datetime(2026, 12, 12, tzinfo=UTC)
MID = "2017-08-16T09:58:42.000"
CENTER = (351.0, -1.5)
INSIDE = (351.3, -1.4)
ARCSEC = 1.0 / 3600.0


def source(adapter="archive", role="authoritative", priority=0):
    return {
        "obscode": CODE,
        "adapter": adapter,
        "role": role,
        "priority": priority,
        "status": "active",
        "coverage_start": "2012-09-01",
        "coverage_end": "open",
    }


REGISTRY = Registry(registry_version="test", source=(source(),))
WITH_POINT = Registry(
    registry_version="test", source=(source(), source("point", "fallback", 1))
)


def one_archive(exposures):
    archive = FakeArchive("archive", exposures, obscodes=(CODE,))
    return Checker(registry=REGISTRY, adapters={"archive": archive})


# ---------------------------------------------------------------- N1: point evidence


class PointLookup(ArchiveAdapter):
    """A fallback that says only whether one image contains the queried position."""

    name = "point"
    obscodes = frozenset({CODE})
    time_scale = "UTC"
    time_convention = "MID"
    max_region_deg = 1e-6

    def __init__(self, contained):
        super().__init__(http=make_client(FakeTransport([])))
        self.contained = list(contained)

    def _query(self, obscode, window, region):
        hit = any(
            angular_separation_deg(region.ra_deg, region.dec_deg, ra, dec) < 1e-7
            for ra, dec in self.contained
        )
        return [region] if hit else []

    def _exposure(self, row, obscode, region):
        return self.exposure(
            exposure_id="image-1",
            time_native=MID,
            exptime_s=90.0,
            footprint=Footprint(
                kind="circle", center=(region.ra_deg, region.dec_deg), radius_deg=0.0
            ),
        )


def point_decisions(positions, contained):
    """Check the positions in one batch, with the authoritative archive down."""
    down = FakeArchive("archive", obscodes=(CODE,), error=SourceUnavailable("503"))
    checker = Checker(
        registry=WITH_POINT,
        adapters={"archive": down, "point": PointLookup(contained)},
    )
    tracklets = [
        make_tracklet(CODE, [MID], [ra], [dec], tracklet_id=f"t{i}")
        for i, (ra, dec) in enumerate(positions)
    ]
    batch = checker.check_batch(tracklets, now=NOW)
    return [t.observations[0].decision for t in batch.tracklets]


def test_n1_point_evidence_does_not_confirm_a_nearby_position():
    # The image contains the first position. Nothing is known about the
    # second, 5 arcsec away, so it must stay UNVERIFIED.
    first = INSIDE
    second = (INSIDE[0], INSIDE[1] + 5.0 * ARCSEC)
    decisions = point_decisions([first, second], contained=[first])
    assert decisions == [Decision.PASS, Decision.UNVERIFIED]


def test_n1_point_evidence_is_kept_for_every_position():
    # The same image contains both positions, 36 arcsec apart. Both must pass.
    first = INSIDE
    second = (INSIDE[0], INSIDE[1] + 36.0 * ARCSEC)
    decisions = point_decisions([first, second], contained=[first, second])
    assert decisions == [Decision.PASS, Decision.PASS]


# ---------------------------------------------------------------- N2: tolerance edge


def whole_second_times(n):
    """n UTC times on whole seconds, 173 s apart, through one night."""
    start = datetime(2017, 8, 16, 0, 0, 0)
    return [start + timedelta(seconds=173 * i) for i in range(n)]


def decision_at_offset(mid, offset_s):
    """Check a time ``offset_s`` after the mid-time of one 90 s exposure."""
    exposure = mid_exposure(
        "archive", mid.isoformat(timespec="milliseconds"), CENTER, 1.1, 90.0
    )
    reported = (mid + timedelta(seconds=offset_s)).isoformat(timespec="milliseconds")
    r = one_archive([exposure]).check_observation(CODE, reported, *INSIDE, now=NOW)
    return r.decision, r.reason


@pytest.mark.parametrize("sign", [+1.0, -1.0], ids=["after mid", "before mid"])
def test_n2_offset_equal_to_the_tolerance_always_passes(sign):
    # The default tolerance is 1 s, and the comparison includes the limit. So
    # an offset of exactly 1.000 s must pass at every time of night. An offset
    # of 1.001 s must never pass.
    times = whole_second_times(200)
    at_limit = {decision_at_offset(t, sign * 1.000) for t in times}
    assert at_limit == {(Decision.PASS, Reason.MID_MATCH)}
    over_limit = {decision_at_offset(t, sign * 1.001) for t in times[:20]}
    assert over_limit == {(Decision.REJECT, Reason.TIME_MISMATCH)}


# ---------------------------------------------------------------- N3: impossible times

# astropy reads both of these with only a warning ("time is after end of day").
# 2017-08-16 has no leap second, so 23:59:60 is not a real time on that day.
IMPOSSIBLE = ["2017-08-16T09:58:99.000", "2017-08-16T23:59:60.500"]


@pytest.mark.parametrize("time", IMPOSSIBLE)
def test_n3_impossible_archive_time_is_an_api_error(time):
    bad = mid_exposure("archive", time, CENTER, 1.1, 90.0)
    r = one_archive([bad]).check_observation(CODE, MID, *INSIDE, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


@pytest.mark.parametrize("time", IMPOSSIBLE)
def test_n3_impossible_reported_time_is_refused(time):
    with pytest.raises(ValueError):
        make_tracklet(CODE, [time], [INSIDE[0]], [INSIDE[1]], tracklet_id="t")


# ---------------------------------------------------------------- N4: row order


def test_n4_recorded_match_does_not_depend_on_archive_row_order():
    a = mid_exposure("archive", MID, CENTER, 1.1, 90.0, eid="a")
    b = mid_exposure("archive", MID, CENTER, 1.1, 90.0, eid="b")
    recorded = {
        one_archive(rows)
        .check_observation(CODE, MID, *INSIDE, now=NOW)
        .match.exposure.exposure_id
        for rows in ([a, b], [b, a])
    }
    assert len(recorded) == 1


# ---------------------------------------------------------------- untested behaviour


def test_result_records_the_query_window_and_region():
    exposure = mid_exposure("archive", MID, CENTER, 1.1, 90.0)
    r = one_archive([exposure]).check_observation(CODE, MID, *INSIDE, now=NOW)
    mjd = r.mjd_utc
    assert r.query_window.start_mjd < mjd < r.query_window.end_mjd
    assert (r.query_region.ra_deg, r.query_region.dec_deg) == pytest.approx(INSIDE)
    assert r.query_region.radius_deg >= r.edge_margin_deg


def spread_tracklets():
    """Six one-observation tracklets: some covered, some not, some far apart."""
    positions = [
        INSIDE,
        (351.9, -1.5),
        (10.0, 10.0),
        (351.2, -2.4),
        INSIDE,
        (200.0, 5.0),
    ]
    return [
        make_tracklet(CODE, [MID], [ra], [dec], tracklet_id=f"t{i}")
        for i, (ra, dec) in enumerate(positions)
    ]


def decisions_by_id(checker, tracklets):
    batch = checker.check_batch(tracklets, now=NOW)
    return {
        t.tracklet_id: (t.observations[0].decision, t.observations[0].reason)
        for t in batch.tracklets
    }


def test_decisions_do_not_depend_on_batch_order():
    exposure = mid_exposure("archive", MID, CENTER, 1.1, 90.0)
    tracklets = spread_tracklets()
    forward = decisions_by_id(one_archive([exposure]), tracklets)
    backward = decisions_by_id(one_archive([exposure]), list(reversed(tracklets)))
    alone = {
        t.tracklet_id: decisions_by_id(one_archive([exposure]), [t])[t.tracklet_id]
        for t in tracklets
    }
    assert forward == backward == alone


class SmallAnswers(RegionArchive):
    max_rows_per_query = 2  # any answer of 2 rows is split


def test_decisions_do_not_depend_on_splitting_a_full_answer():
    exposures = [
        mid_exposure("archive", MID, CENTER, 1.1, 90.0, eid="a"),
        mid_exposure("archive", "2017-08-16T09:59:42.000", CENTER, 1.1, 90.0, eid="b"),
        mid_exposure("archive", "2017-08-16T10:00:42.000", CENTER, 1.1, 90.0, eid="c"),
    ]
    times = [MID, "2017-08-16T09:59:42.000", "2017-08-16T10:00:20.000"]
    tracklets = [
        make_tracklet(CODE, [t], [INSIDE[0]], [INSIDE[1]], tracklet_id=f"t{i}")
        for i, t in enumerate(times)
    ]

    def run(cls):
        archive = cls("archive", exposures, obscodes=(CODE,))
        c = Checker(registry=REGISTRY, adapters={"archive": archive})
        return decisions_by_id(c, tracklets), archive.calls

    whole, whole_calls = run(RegionArchive)
    split, split_calls = run(SmallAnswers)
    assert split_calls > whole_calls == 1
    assert whole == split


class BadRows(ArchiveAdapter):
    """Every row has a footprint that is refused."""

    name = "archive"
    obscodes = frozenset({CODE})
    time_scale = "UTC"
    time_convention = "MID"

    def __init__(self):
        super().__init__(http=make_client(FakeTransport([])))

    def _query(self, obscode, window, region):
        return [1]

    def _exposure(self, row, obscode, region):
        return self.exposure(
            exposure_id="x",
            time_native=MID,
            exptime_s=90.0,
            footprint=Footprint(kind="polygon", vertices=((1, 1), (1, 1), (1, 1))),
        )


def test_a_refused_row_is_an_api_error_and_not_logged_as_a_bug(caplog):
    c = Checker(registry=REGISTRY, adapters={"archive": BadRows()})
    with caplog.at_level(logging.ERROR, logger="archcheck"):
        r = c.check_observation(CODE, MID, *INSIDE, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)
    assert not caplog.records

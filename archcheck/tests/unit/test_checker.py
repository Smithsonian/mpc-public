"""Rules that need the whole Checker: batches, outages, fallbacks and results.

``RegionArchive`` (in ``conftest.py``) honours the query window and region,
as a real archive does. ``PointLookup`` stands in for an archive that only
answers "does an image contain this position?" and gives no footprint (like
CADC SSOIS): a tiny ``max_region_deg``, and each image reported as a circle of
zero radius at the queried position.
"""

import logging
from datetime import UTC, datetime, timedelta

import pytest
from conftest import FakeArchive, RegionArchive, mid_exposure, no_http

from archcheck import Checker, Decision, Reason, make_tracklet
from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    CredentialError,
    SourceUnavailable,
)
from archcheck.config import Settings, Tolerances
from archcheck.footprint import angular_separation_deg
from archcheck.models import Coverage, Exposure, Footprint
from archcheck.registry import Registry

CODE = "T01"  # a placeholder obscode
NOW = datetime(2026, 12, 12, tzinfo=UTC)
MID = "2017-08-16T09:58:42.000"
CENTER = (351.0, -1.5)
INSIDE = (351.3, -1.4)
ARCSEC = 1.0 / 3600.0
# A square chip, 0.2 deg on a side, and a position 5 arcsec outside its top
# edge: inside the 10 arcsec edge margin.
CHIP = Footprint(
    kind="polygon",
    vertices=((10.0, 10.0), (10.2, 10.0), (10.2, 10.2), (10.0, 10.2)),
)
CHIP_EXPOSURE = Exposure(
    archive="archive",
    exposure_id="e1",
    time_native=MID,
    time_scale="UTC",
    time_convention="MID",
    exptime_s=90.0,
    coverage=Coverage(kind="area", footprint=CHIP),
)
NEAR_EDGE = (10.1, 10.2 + 5.0 * ARCSEC)
CHIP_CENTRE = (10.1, 10.1)


def source(adapter="archive", role="authoritative", priority=0):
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


REGISTRY = Registry(registry_version="test", source=(source(),))
WITH_FALLBACK = Registry(
    registry_version="test", source=(source(), source("fallback", "fallback", 1))
)


def one_archive(exposures):
    archive = FakeArchive("archive", exposures, obscodes=(CODE,))
    return Checker(registry=REGISTRY, adapters={"archive": archive})


def failing(label, error):
    """A fake archive that raises ``error`` on every call."""
    return FakeArchive(label, obscodes=(CODE,), error=error)


def five_fields():
    """Five single-observation tracklets, far apart: five query groups."""
    return [
        make_tracklet(CODE, [MID], [ra], [10.0], tracklet_id=f"t{i}")
        for i, ra in enumerate((10.0, 80.0, 150.0, 220.0, 290.0))
    ]


def decisions_by_id(checker, tracklets):
    batch = checker.check_batch(tracklets, now=NOW)
    return {
        t.tracklet_id: (t.observations[0].decision, t.observations[0].reason)
        for t in batch.tracklets
    }


# ---------------------------------------------------------------- batches


def test_a_position_inside_the_margin_passes_alone_and_in_a_batch():
    # Batch composition may turn a verdict into UNVERIFIED. It must never
    # switch a verdict between PASS and REJECT.
    archive = RegionArchive("archive", [CHIP_EXPOSURE], obscodes=(CODE,))
    c = Checker(registry=REGISTRY, adapters={"archive": archive})
    alone = c.check_observation(CODE, MID, *NEAR_EDGE, now=NOW)
    batch = c.check_batch(
        [
            make_tracklet(CODE, [MID], [NEAR_EDGE[0]], [NEAR_EDGE[1]], tracklet_id="a"),
            make_tracklet(
                CODE, [MID], [CHIP_CENTRE[0]], [CHIP_CENTRE[1]], tracklet_id="b"
            ),
        ],
        now=NOW,
    )
    in_batch = batch.tracklets[0].observations[0]
    assert (alone.decision, alone.reason) == (Decision.PASS, Reason.MID_MATCH)
    assert (in_batch.decision, in_batch.reason) == (alone.decision, alone.reason)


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


class ShortExposures(RegionArchive):
    max_exptime_s = 100.0


class SmallAnswers(ShortExposures):
    max_rows_per_query = 2  # any answer of 2 rows is split


def test_decisions_do_not_depend_on_splitting_a_full_answer():
    # The query window ends ``query_window`` later than the planned one (here
    # 120 s plus half of 100 s). A split cannot make a window shorter than
    # that, so the exposures are 5 minutes apart.
    times = [MID, "2017-08-16T10:03:42.000", "2017-08-16T10:08:42.000"]
    exposures = [
        mid_exposure("archive", t, CENTER, 1.1, 90.0, eid=e)
        for t, e in zip(times, "abc", strict=True)
    ]
    reported = [MID, "2017-08-16T10:03:42.000", "2017-08-16T10:08:20.000"]
    tracklets = [
        make_tracklet(CODE, [t], [INSIDE[0]], [INSIDE[1]], tracklet_id=f"t{i}")
        for i, t in enumerate(reported)
    ]

    def run(cls):
        archive = cls("archive", exposures, obscodes=(CODE,))
        c = Checker(registry=REGISTRY, adapters={"archive": archive})
        return decisions_by_id(c, tracklets), archive.calls

    whole, whole_calls = run(ShortExposures)
    split, split_calls = run(SmallAnswers)
    assert split_calls > whole_calls == 1
    assert whole == split


def test_recorded_match_does_not_depend_on_archive_row_order():
    a = mid_exposure("archive", MID, CENTER, 1.1, 90.0, eid="a")
    b = mid_exposure("archive", MID, CENTER, 1.1, 90.0, eid="b")
    recorded = {
        one_archive(rows)
        .check_observation(CODE, MID, *INSIDE, now=NOW)
        .match.exposure.exposure_id
        for rows in ([a, b], [b, a])
    }
    assert len(recorded) == 1


@pytest.mark.parametrize(
    "field",
    [
        {"time_native": "2017-08-16T09:58:45.000"},
        {"exptime_s": 60.0},
        {
            "coverage": Coverage(
                kind="area",
                footprint=Footprint(
                    kind="circle", center=(200.0, 10.0), radius_deg=1.0
                ),
            )
        },
    ],
    ids=["time", "exposure time", "coverage"],
)
@pytest.mark.parametrize("order", [1, -1], ids=["good row first", "bad row first"])
def test_rows_for_one_exposure_that_disagree_are_an_api_error(field, order):
    # Keeping the first row would make the decision depend on the row order:
    # PASS one way round, REJECT the other.
    good = mid_exposure("archive", MID, CENTER, eid="e1")
    bad = good.model_copy(update=field)
    res = one_archive([good, bad][::order]).check_observation(
        CODE, MID, *INSIDE, now=NOW
    )
    assert (res.decision, res.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_identical_repeated_rows_are_merged():
    row = mid_exposure("archive", MID, CENTER, eid="e1")
    copy = row.model_copy(update={"extra": {"note": "extra fields may differ"}})
    res = one_archive([row, copy]).check_observation(CODE, MID, *INSIDE, now=NOW)
    assert (res.decision, res.reason) == (Decision.PASS, Reason.MID_MATCH)
    assert res.attempts[0].n_exposures == 1


# ---------------------------------------------------------------- outages and fallbacks


@pytest.mark.parametrize(
    ("error", "reason", "calls"),
    [
        (SourceUnavailable("HTTP 503"), Reason.SOURCE_DOWN, 2),
        (CredentialError("HTTP 403"), Reason.CREDENTIAL_FAILED, 1),
    ],
    ids=["down", "credential refused"],
)
def test_a_failing_archive_stops_being_asked_in_the_batch(error, reason, calls):
    # A refused credential stops the source at once. A source that is down
    # is asked again once (Settings.max_source_failures = 2).
    archive = failing("archive", error)
    res = Checker(registry=REGISTRY, adapters={"archive": archive}).check_batch(
        five_fields(), now=NOW
    )
    assert archive.calls == calls
    assert {t.observations[0].reason for t in res.tracklets} == {reason}
    assert res.counts["UNVERIFIED"] == 5


def test_fallbacks_are_still_asked_for_every_group():
    down = failing("archive", SourceUnavailable("HTTP 503"))
    everywhere = CHIP_EXPOSURE.model_copy(
        update={
            "archive": "fallback",
            "coverage": Coverage(
                kind="area",
                footprint=Footprint(kind="circle", center=(0.0, 0.0), radius_deg=180.0),
            ),
        }
    )
    fallback = FakeArchive("fallback", [everywhere], obscodes=(CODE,))
    c = Checker(
        registry=WITH_FALLBACK, adapters={"archive": down, "fallback": fallback}
    )
    res = c.check_batch(five_fields(), now=NOW)
    assert down.calls == 2 and fallback.calls == 5
    assert res.counts["PASS"] == 5


class OneTimeout(FakeArchive):
    """An archive whose first query times out. Later queries are answered."""

    def _query(self, obscode, window, region):
        if self.calls == 0:
            self.calls += 1
            raise SourceUnavailable("timeout")
        return super()._query(obscode, window, region)


def test_one_timeout_fails_only_its_own_group():
    # Review of #117: one slow query must not make the rest of the batch
    # UNVERIFIED.
    everywhere = CHIP_EXPOSURE.model_copy(
        update={
            "coverage": Coverage(
                kind="area",
                footprint=Footprint(kind="circle", center=(0.0, 0.0), radius_deg=180.0),
            )
        }
    )
    archive = OneTimeout("archive", [everywhere], obscodes=(CODE,))
    res = Checker(registry=REGISTRY, adapters={"archive": archive}).check_batch(
        five_fields(), now=NOW
    )
    first, *rest = [t.observations[0] for t in res.tracklets]
    assert (first.decision, first.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)
    assert {r.decision for r in rest} == {Decision.PASS}
    assert archive.calls == 5


class ShortWindow(FakeArchive):
    max_window_days = 0.03
    # START, so each query window ends 120 s later than planned
    # (query_window). Each planned part is then at most 0.0286 d.
    time_convention = "START"


def test_fallback_with_a_shorter_window_is_asked_once_per_part():
    # One group: the two times are 0.03 d apart, and the window is padded by
    # the 3600 s maximum exposure time. That is 0.072 d, so 3 parts of 0.024 d.
    later = "2017-08-16T10:41:54.000"
    exposures = [
        mid_exposure("fallback", MID, CHIP_CENTRE, eid="a"),
        mid_exposure("fallback", later, CHIP_CENTRE, eid="b"),
    ]
    fallback = ShortWindow("fallback", exposures, obscodes=(CODE,))
    down = failing("archive", SourceUnavailable("HTTP 503"))
    c = Checker(
        registry=WITH_FALLBACK, adapters={"archive": down, "fallback": fallback}
    )
    trk = make_tracklet(CODE, [MID, later], [10.1] * 2, [10.1] * 2, tracklet_id="t")
    res = c.check_tracklet(trk, now=NOW)
    assert fallback.calls == 3
    assert res.decision is Decision.PASS


class PointLookup(ArchiveAdapter):
    """A fallback that says only whether one image contains the queried position."""

    name = "fallback"
    obscodes = frozenset({CODE})
    time_scale = "UTC"
    time_convention = "MID"
    route = "position_lookup"
    max_region_deg = 1e-6

    def __init__(self, contained):
        super().__init__(http=no_http())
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
            coverage=self.point(region.ra_deg, region.dec_deg),
        )


@pytest.mark.parametrize(
    ("offset_arcsec", "both_contained", "expected"),
    [
        (5.0, False, [Decision.PASS, Decision.UNVERIFIED]),
        (36.0, True, [Decision.PASS, Decision.PASS]),
    ],
    ids=["nearby position not confirmed", "each contained position confirmed"],
)
def test_point_evidence_is_used_only_for_its_own_position(
    offset_arcsec, both_contained, expected
):
    first = INSIDE
    second = (INSIDE[0], INSIDE[1] + offset_arcsec * ARCSEC)
    contained = [first, second] if both_contained else [first]
    down = failing("archive", SourceUnavailable("503"))
    c = Checker(
        registry=WITH_FALLBACK,
        adapters={"archive": down, "fallback": PointLookup(contained)},
    )
    tracklets = [
        make_tracklet(CODE, [MID], [ra], [dec], tracklet_id=f"t{i}")
        for i, (ra, dec) in enumerate((first, second))
    ]
    batch = c.check_batch(tracklets, now=NOW)
    assert [t.observations[0].decision for t in batch.tracklets] == expected


class FlakyPointLookup(PointLookup):
    """A PointLookup that raises ``error`` for the position ``bad``."""

    def __init__(self, contained, bad, error):
        super().__init__(contained)
        self.bad = bad
        self.error = error
        self.calls = 0

    def _query(self, obscode, window, region):
        self.calls += 1
        if angular_separation_deg(region.ra_deg, region.dec_deg, *self.bad) < 1e-7:
            raise self.error
        return super()._query(obscode, window, region)


SECOND = (INSIDE[0], INSIDE[1] + 36.0 * ARCSEC)
FAR = (100.0, 40.0)


def check_positions(fallback, positions, settings=None):
    down = failing("archive", SourceUnavailable("503"))
    c = Checker(
        registry=WITH_FALLBACK,
        adapters={"archive": down, "fallback": fallback},
        settings=settings,
    )
    tracklets = [
        make_tracklet(CODE, [MID], [ra], [dec], tracklet_id=f"t{i}")
        for i, (ra, dec) in enumerate(positions)
    ]
    return [t.observations[0] for t in c.check_batch(tracklets, now=NOW).tracklets]


def test_a_failed_position_query_keeps_the_other_positions_answers():
    fallback = FlakyPointLookup(
        [INSIDE, SECOND], bad=SECOND, error=ArchiveAPIError("bad answer")
    )
    first, second = check_positions(fallback, [INSIDE, SECOND])
    assert (first.decision, first.decided_by) == (Decision.PASS, "fallback")
    assert (second.decision, second.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)
    attempt = first.attempts[1]
    assert attempt.outcome == "answered"
    assert "1 of 2 sub-region queries got no answer" in attempt.detail


def test_one_failed_position_query_does_not_stop_a_fallback():
    fallback = FlakyPointLookup(
        [INSIDE, SECOND, FAR], bad=SECOND, error=SourceUnavailable("503")
    )
    results = check_positions(fallback, [INSIDE, SECOND, FAR])
    assert [r.decision for r in results] == [
        Decision.PASS,
        Decision.UNVERIFIED,
        Decision.PASS,
    ]


def test_a_fallback_that_goes_down_part_way_is_not_asked_again():
    fallback = FlakyPointLookup(
        [INSIDE, SECOND, FAR], bad=SECOND, error=SourceUnavailable("503")
    )
    results = check_positions(
        fallback, [INSIDE, SECOND, FAR], Settings(max_source_failures=1)
    )
    assert results[1].decision is Decision.UNVERIFIED
    assert results[2].decision is Decision.UNVERIFIED  # a later group: not asked
    assert results[2].attempts[1].outcome == "unavailable"
    assert fallback.calls <= 2


def test_every_position_query_failing_fails_the_whole_answer():
    fallback = FlakyPointLookup([INSIDE], bad=INSIDE, error=ArchiveAPIError("bad"))
    (res,) = check_positions(fallback, [INSIDE])
    assert res.decision is Decision.UNVERIFIED
    assert res.attempts[1].outcome == "api_error"


def test_fallback_queries_stop_at_the_batch_limit():
    # Five groups, and the fallback could confirm each one. With a limit of
    # 2 queries, only two are asked. The rest stay UNVERIFIED, with no query.
    fallback = RegionArchive(
        "fallback",
        [
            mid_exposure("fallback", MID, (ra, 10.0), eid=f"e{ra}")
            for ra in (10.0, 80.0, 150.0, 220.0, 290.0)
        ],
        obscodes=(CODE,),
    )
    down = failing("archive", SourceUnavailable("503"))
    c = Checker(
        registry=WITH_FALLBACK,
        adapters={"archive": down, "fallback": fallback},
        settings=Settings(max_fallback_calls=2),
    )
    batch = c.check_batch(five_fields(), now=NOW)
    results = [t.observations[0] for t in batch.tracklets]
    assert fallback.calls == 2
    assert [r.decision for r in results].count(Decision.PASS) == 2
    skipped = [r for r in results if r.decision is Decision.UNVERIFIED]
    assert len(skipped) == 3
    for r in skipped:
        assert r.reason is Reason.SOURCE_DOWN
        assert r.attempts[1].outcome == "skipped"
        assert "limit of queries" in r.attempts[1].detail


def test_the_fallback_limit_does_not_apply_to_the_official_archive():
    archive = FakeArchive(
        "archive", [mid_exposure("archive", MID, CENTER)], obscodes=(CODE,)
    )
    c = Checker(
        registry=REGISTRY,
        adapters={"archive": archive},
        settings=Settings(max_fallback_calls=0),
    )
    c.check_batch(five_fields(), now=NOW)
    assert archive.calls == 5


def test_unverified_wins_over_not_checkable_in_a_tracklet():
    # 2010 is before the coverage starts (NOT_CHECKABLE). 2017 is checked,
    # but the archive is down (UNVERIFIED). The tracklet must be retried.
    down = failing("archive", SourceUnavailable("HTTP 503"))
    c = Checker(registry=REGISTRY, adapters={"archive": down})
    trk = make_tracklet(
        CODE, ["2010-01-01T00:00:00", MID], [10.1] * 2, [10.1] * 2, tracklet_id="t"
    )
    res = c.check_tracklet(trk, now=NOW)
    assert [o.decision for o in res.observations] == [
        Decision.NOT_CHECKABLE,
        Decision.UNVERIFIED,
    ]
    assert res.decision is Decision.UNVERIFIED


# ---------------------------------------------------------------- times


def test_a_time_inside_a_leap_second_does_not_stop_the_batch():
    archive = RegionArchive("archive", [CHIP_EXPOSURE], obscodes=(CODE,))
    c = Checker(registry=REGISTRY, adapters={"archive": archive})
    r = c.check_observation(CODE, "2016-12-31T23:59:60.500Z", *CHIP_CENTRE, now=NOW)
    assert r.decision in set(Decision)


def decision_at_offset(mid, offset_s):
    """Check a time ``offset_s`` after the mid-time of one 90 s exposure."""
    exposure = mid_exposure(
        "archive", mid.isoformat(timespec="milliseconds"), CENTER, 1.1, 90.0
    )
    reported = (mid + timedelta(seconds=offset_s)).isoformat(timespec="milliseconds")
    r = one_archive([exposure]).check_observation(CODE, reported, *INSIDE, now=NOW)
    return r.decision, r.reason


@pytest.mark.parametrize("sign", [+1.0, -1.0], ids=["after mid", "before mid"])
def test_offset_equal_to_the_tolerance_always_passes(sign):
    # The default tolerance is 1 s, and the comparison includes the limit. So
    # an offset of exactly 1.000 s must pass at every time of night. An offset
    # of 1.001 s must never pass.
    start = datetime(2017, 8, 16, 0, 0, 0)
    times = [start + timedelta(seconds=173 * i) for i in range(200)]
    at_limit = {decision_at_offset(t, sign * 1.000) for t in times}
    assert at_limit == {(Decision.PASS, Reason.MID_MATCH)}
    over_limit = {decision_at_offset(t, sign * 1.001) for t in times[:20]}
    assert over_limit == {(Decision.REJECT, Reason.TIME_MISMATCH)}


@pytest.mark.parametrize("time", ["2017-08-16T09:58:99.000", "2017-08-16T23:59:60.500"])
def test_impossible_archive_time_is_an_api_error(time):
    bad = mid_exposure("archive", time, CENTER, 1.1, 90.0)
    r = one_archive([bad]).check_observation(CODE, MID, *INSIDE, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


@pytest.mark.parametrize(
    ("reported", "expected"),
    [
        ("2017-08-16T09:58:42.300", Decision.PASS),
        ("2017-08-16T09:58:41.100", Decision.UNVERIFIED),
    ],
    ids=["matches every possible true time", "matches only some true times"],
)
def test_a_fallback_time_cut_to_whole_seconds_confirms_only_when_certain(
    reported, expected
):
    # The fallback says 09:58:42, so the true mid-time is from 09:58:42.0 to
    # 09:58:43.0. 41.1 is 0.9 s before 42.0 but up to 1.9 s before the true
    # mid-time, so it must not be confirmed. (Seen with SSOIS and the DECam
    # exposure c4d_140428_080931_ori.)
    cut = mid_exposure("fallback", MID, CENTER).model_copy(
        update={"time_resolution_s": 1.0}
    )
    fallback = FakeArchive("fallback", [cut], obscodes=(CODE,))
    down = failing("archive", SourceUnavailable("503"))
    c = Checker(
        registry=WITH_FALLBACK, adapters={"archive": down, "fallback": fallback}
    )
    res = c.check_observation(CODE, reported, *INSIDE, now=NOW)
    assert res.decision is expected


@pytest.mark.parametrize("order", [1, -1])
def test_a_nearer_uncertain_time_does_not_hide_a_certain_one(order):
    # Review of #117 (PerezHz). Times cut to whole seconds, reported 42.8 s.
    # 09:58:43 is nearer, but the true time may be up to 44.0 s: not certain.
    # 09:58:42 means 42.0 to 43.0 s: certain. The fallback must confirm.
    exposures = [
        mid_exposure("fallback", t, CENTER, eid=t[-6:]).model_copy(
            update={"time_resolution_s": 1.0}
        )
        for t in ("2017-08-16T09:58:42.000", "2017-08-16T09:58:43.000")
    ][::order]
    fallback = FakeArchive("fallback", exposures, obscodes=(CODE,))
    down = failing("archive", SourceUnavailable("503"))
    c = Checker(
        registry=WITH_FALLBACK, adapters={"archive": down, "fallback": fallback}
    )
    res = c.check_observation(CODE, "2017-08-16T09:58:42.800", *INSIDE, now=NOW)
    assert (res.decision, res.decided_by) == (Decision.PASS, "fallback")
    assert res.match.exposure.time_native == "2017-08-16T09:58:42.000"


def test_a_cut_time_is_certain_only_within_the_obscodes_own_tolerance():
    # The obscode's tolerance is 0.3 s. The fallback says 09:58:42 (cut), so
    # the true mid-time is 42.0 to 43.0 s. A report at 42.2 s is within
    # 0.3 s of 42.0 but may be 0.8 s from the true time: not certain.
    cut = mid_exposure("fallback", MID, CENTER).model_copy(
        update={"time_resolution_s": 1.0}
    )
    fallback = FakeArchive("fallback", [cut], obscodes=(CODE,))
    down = failing("archive", SourceUnavailable("503"))
    c = Checker(
        registry=WITH_FALLBACK,
        adapters={"archive": down, "fallback": fallback},
        settings=Settings(
            station_tolerances={CODE: Tolerances(time_s=0.3, detection_deg=0.0)}
        ),
    )
    res = c.check_observation(CODE, "2017-08-16T09:58:42.200", *INSIDE, now=NOW)
    assert res.decision is Decision.UNVERIFIED


@pytest.mark.parametrize(
    "native", ["2017-08-16", "2017-08-16T09:58", "2017-08-16T09:58:4"]
)
def test_an_archive_time_without_seconds_is_an_api_error(native):
    # Review of #117 (PerezHz): astropy reads "2017-08-16" as midnight, which
    # gave REJECT / NO_EXPOSURE for a correct report. It reads 09:58:4 as
    # 09:58:04, which gave REJECT / TIME_MISMATCH.
    partial = mid_exposure("archive", MID, CENTER).model_copy(
        update={"time_native": native}
    )
    res = one_archive([partial]).check_observation(CODE, MID, *INSIDE, now=NOW)
    assert (res.decision, res.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_an_official_archive_must_give_exact_times():
    cut = mid_exposure("archive", MID, CENTER).model_copy(
        update={"time_resolution_s": 1.0}
    )
    res = one_archive([cut]).check_observation(CODE, MID, *INSIDE, now=NOW)
    assert (res.decision, res.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)
    assert "exact times" in res.attempts[0].detail


# ---------------------------------------------------------------- results and errors


def test_result_records_position_tolerances_window_and_region():
    exposure = mid_exposure("archive", MID, CENTER, 1.1, 90.0)
    r = one_archive([exposure]).check_observation(CODE, MID, *INSIDE, now=NOW)
    assert (r.ra_deg, r.dec_deg) == pytest.approx(INSIDE)
    assert r.time_tolerance_s == Settings().time_tolerance_s
    assert r.edge_margin_deg == Settings().edge_margin_deg
    assert r.query_window.start_mjd < r.mjd_utc < r.query_window.end_mjd
    assert (r.query_region.ra_deg, r.query_region.dec_deg) == pytest.approx(INSIDE)
    assert r.query_region.radius_deg >= r.edge_margin_deg


ELSEWHERE = (200.0, 10.0)  # far from CENTER


@pytest.mark.parametrize(
    ("time", "position", "decision", "answers"),
    [
        (MID, INSIDE, Decision.PASS, (True, True)),
        (MID, ELSEWHERE, Decision.REJECT, (True, False)),
        ("2017-08-16T09:58:27.000", INSIDE, Decision.REJECT, (False, True)),
        ("2017-08-16T12:00:00.000", ELSEWHERE, Decision.REJECT, (False, False)),
    ],
    ids=["pass", "right time, wrong place", "start time", "nothing"],
)
def test_result_records_the_answer_to_each_question(time, position, decision, answers):
    res = one_archive([mid_exposure("archive", MID, CENTER)]).check_observation(
        CODE, time, *position, now=NOW
    )
    assert res.decision is decision
    a = res.answers
    assert (a.source, a.route, a.signal) == ("archive", "exposure_search", None)
    assert (a.exposure, a.coverage) == answers


def test_the_hint_says_when_an_exposure_at_that_time_points_elsewhere():
    res = one_archive([mid_exposure("archive", MID, CENTER)]).check_observation(
        CODE, MID, *ELSEWHERE, now=NOW
    )
    assert res.reason is Reason.NO_EXPOSURE
    assert "does not cover the reported position" in res.hint


def test_answers_name_the_fallback_that_confirmed_and_are_empty_when_unverified():
    down = failing("archive", SourceUnavailable("503"))
    fallback = FakeArchive(
        "fallback", [mid_exposure("fallback", MID, CENTER)], obscodes=(CODE,)
    )
    c = Checker(
        registry=WITH_FALLBACK, adapters={"archive": down, "fallback": fallback}
    )
    passed = c.check_observation(CODE, MID, *INSIDE, now=NOW)
    assert (passed.decision, passed.answers.source) == (Decision.PASS, "fallback")
    unverified = c.check_observation(CODE, MID, *ELSEWHERE, now=NOW)
    assert (unverified.decision, unverified.answers) == (Decision.UNVERIFIED, None)


@pytest.mark.parametrize("level", ["field", "detector"])
def test_result_records_the_coverage_level_of_the_match(level):
    exposure = mid_exposure("archive", MID, CENTER).model_copy(
        update={
            "coverage": mid_exposure("archive", MID, CENTER).coverage.model_copy(
                update={"level": level}
            )
        }
    )
    c = one_archive([exposure])
    assert c.check_observation(CODE, MID, *INSIDE, now=NOW).coverage_level == level
    assert c.check_observation(CODE, MID, 200.0, 10.0, now=NOW).coverage_level is None


def test_obscode_the_adapter_does_not_serve_is_refused_at_start():
    # Otherwise every check of that obscode is UNVERIFIED / API_ERROR for ever.
    other = FakeArchive("archive", obscodes=("W84",))
    with pytest.raises(ValueError):
        Checker(registry=REGISTRY, adapters={"archive": other})


def test_an_adapter_bug_is_logged_with_its_traceback(caplog):
    c = Checker(
        registry=REGISTRY, adapters={"archive": failing("archive", RuntimeError("bug"))}
    )
    with caplog.at_level(logging.ERROR, logger="archcheck"):
        c.check_observation(CODE, MID, *INSIDE, now=NOW)
    assert any(r.name.startswith("archcheck") and r.exc_info for r in caplog.records)


class BadRows(ArchiveAdapter):
    """Every row has a footprint that is refused."""

    name = "archive"
    obscodes = frozenset({CODE})
    time_scale = "UTC"
    time_convention = "MID"

    def __init__(self):
        super().__init__(http=no_http())

    def _query(self, obscode, window, region):
        return [1]

    def _exposure(self, row, obscode, region):
        return self.exposure(
            exposure_id="x",
            time_native=MID,
            exptime_s=90.0,
            coverage=self.area(
                Footprint(kind="polygon", vertices=((1, 1), (1, 1), (1, 1)))
            ),
        )


def test_a_refused_row_is_an_api_error_and_not_logged_as_a_bug(caplog):
    c = Checker(registry=REGISTRY, adapters={"archive": BadRows()})
    with caplog.at_level(logging.ERROR, logger="archcheck"):
        r = c.check_observation(CODE, MID, *INSIDE, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)
    assert not caplog.records

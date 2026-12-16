"""End-to-end tests of the core: plan, then execute, then decide.

The archives here are fakes (``FakeArchive`` in conftest.py), so these tests
check the core's rules without any real archive. The same path is tested with
a real adapter and recorded answers in each adapter's own tests.
"""

import json
from datetime import UTC, datetime

import numpy as np
import pytest
from conftest import FakeArchive, mid_exposure

from archcheck import Checker, Decision, Reason, make_tracklet
from archcheck.adapters.base import (
    ArchiveAPIError,
    CredentialError,
    ResultTruncated,
    SourceUnavailable,
)
from archcheck.models import Coverage, ObservationResult
from archcheck.registry import Registry

CODE = "T01"  # a placeholder obscode
NOW = datetime(2026, 12, 9, tzinfo=UTC)
# One 90 s exposure: start 09:57:57, mid-time 09:58:42, end 09:59:27.
MID = "2017-08-16T09:58:42.000"
START = "2017-08-16T09:57:57.000"
END = "2017-08-16T09:59:27.000"
CENTER = (351.0, -1.5)
INSIDE = (351.3, -1.4)
OUTSIDE = (348.0, -1.4)
EXPOSURE = mid_exposure("archive", MID, CENTER, 1.1, 90.0, eid="exp-1")


def source(adapter, role="authoritative", priority=0, status="active"):
    return {
        "obscode": CODE,
        "adapter": adapter,
        "role": role,
        "priority": priority,
        "status": status,
        "coverage_start": "2012-09-01",
        "coverage_end": "open",
        "covers_all_telescopes": role == "authoritative",
    }


REGISTRY = Registry(registry_version="test", source=(source("archive"),))


class SequenceArchive(FakeArchive):
    """A fake archive that gives one prepared answer per call, in order.

    Each answer is a list of exposures, or an exception to raise.
    """

    def __init__(self, label, answers, repeat_last=False):
        super().__init__(label, obscodes=(CODE,))
        self.answers = list(answers)
        self.repeat_last = repeat_last

    def _query(self, obscode, window, region):
        self.calls += 1
        self.http.n_requests += 1  # counted as one archive call, like one HTTP request
        answer = self.answers[0]
        if len(self.answers) > 1 or not self.repeat_last:
            self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return list(answer)


def checker(*answers, repeat=False, registry=REGISTRY, extra=None):
    archive = SequenceArchive("archive", answers, repeat_last=repeat)
    adapters = {"archive": archive}
    adapters.update(extra or {})
    return Checker(registry=registry, adapters=adapters), archive


def one(c, time, pos=INSIDE, code=CODE):
    return c.check_observation(code, time, *pos, now=NOW)


TESTING = Registry(
    registry_version="test", source=(source("archive", status="testing"),)
)

T_IN = "2017-08-16T09:58:10"  # inside the exposure, not at mid-time
T_OLD = "2011-01-01T00:00:00"  # before the coverage starts
P, R, U, N = Decision.PASS, Decision.REJECT, Decision.UNVERIFIED, Decision.NOT_CHECKABLE

# One row for each line of the README decision table:
# (archive answer, reported time, position, obscode, registry, decision, reason)
# fmt: off
SCENARIOS = {
    "mid-time passes":         ([EXPOSURE],                    MID,   INSIDE,  CODE,  REGISTRY, P, Reason.MID_MATCH),
    "start time":              ([EXPOSURE],                    START, INSIDE,  CODE,  REGISTRY, R, Reason.START_TIME),
    "end time":                ([EXPOSURE],                    END,   INSIDE,  CODE,  REGISTRY, R, Reason.END_TIME),
    "inside, not mid":         ([EXPOSURE],                    T_IN,  INSIDE,  CODE,  REGISTRY, R, Reason.TIME_MISMATCH),
    "off the footprint":       ([EXPOSURE],                    MID,   OUTSIDE, CODE,  REGISTRY, R, Reason.NO_EXPOSURE),
    "empty answer, no lag":    ([],                            MID,   INSIDE,  CODE,  REGISTRY, R, Reason.NO_EXPOSURE),
    "archive down":            (SourceUnavailable("HTTP 503"), MID,   INSIDE,  CODE,  REGISTRY, U, Reason.SOURCE_DOWN),
    "credential fails":        (CredentialError("HTTP 403"),   MID,   INSIDE,  CODE,  REGISTRY, U, Reason.CREDENTIAL_FAILED),
    "API error":               (ArchiveAPIError("bad"),        MID,   INSIDE,  CODE,  REGISTRY, U, Reason.API_ERROR),
    "adapter bug":             (RuntimeError("bug"),           MID,   INSIDE,  CODE,  REGISTRY, U, Reason.API_ERROR),
    "no adapter":              ([EXPOSURE],                    MID,   INSIDE,  "ZZZ", REGISTRY, N, Reason.NO_ADAPTER),
    "before coverage":         ([EXPOSURE],                    T_OLD, INSIDE,  CODE,  REGISTRY, N, Reason.OUT_OF_COVERAGE),
    "adapter in testing":      ([EXPOSURE],                    MID,   INSIDE,  CODE,  TESTING,  N, Reason.NOT_VALIDATED),
}
# fmt: on


@pytest.mark.parametrize(
    ("answer", "time", "pos", "code", "registry", "decision", "reason"),
    list(SCENARIOS.values()),
    ids=list(SCENARIOS),
)
def test_decision_table(answer, time, pos, code, registry, decision, reason):
    c, archive = checker(answer, repeat=True, registry=registry)
    r = one(c, time, pos, code)
    assert (r.decision, r.reason) == (decision, reason)
    if decision is N:
        assert archive.calls == 0  # an archive is never asked for these
    if decision is U:
        assert r.retry_after is not None


def test_pass_records_the_match():
    r = one(checker([EXPOSURE])[0], MID)
    assert r.decided_by == "archive"
    assert r.match.exposure.exposure_id == "exp-1"
    assert r.match.mid_utc.startswith("2017-08-16T09:58:42")
    assert r.mjd_utc == pytest.approx(57981.415764)  # the reported time is kept


@pytest.mark.parametrize(
    ("time", "scale"),
    [("2017-08-16T09:59:19.000", "TAI"), ("2017-08-16T09:59:51.184", "TT")],
)
def test_time_scale_offsets_get_a_hint(time, scale):
    # mid + 37 s looks like TAI; mid + 69.184 s looks like TT.
    r = one(checker([EXPOSURE])[0], time)
    assert r.decision is Decision.REJECT and scale in r.hint


def test_adapter_bug_is_recorded():
    r = one(checker(RuntimeError("adapter bug"))[0], MID)
    assert "adapter bug" in r.attempts[0].detail


def test_active_source_without_an_adapter_is_refused_at_start():
    # Otherwise the first submission for that obscode would stop the batch.
    with pytest.raises(ValueError, match="have no adapter"):
        Checker(registry=REGISTRY, adapters={})


def test_no_adapter_hint_says_how_to_help():
    assert "README.md" in one(checker()[0], MID, code="ZZZ").hint


# ---------------------------------------------------------------- fallbacks


FB_EXPOSURE = mid_exposure("fake_fallback", MID, CENTER, 1.1, 90.0)
WITH_FALLBACK = Registry(
    registry_version="test",
    source=(source("archive"), source("fake_fallback", "fallback", 1)),
)


def down_with_fallback(exposures=(FB_EXPOSURE,)):
    fb = FakeArchive("fake_fallback", exposures, obscodes=(CODE,))
    c, _ = checker(
        SourceUnavailable("HTTP 503"),
        repeat=True,
        registry=WITH_FALLBACK,
        extra={"fake_fallback": fb},
    )
    return c


def test_fallback_confirms_while_authoritative_down():
    r = one(down_with_fallback(), MID)
    assert (r.decision, r.decided_by) == (Decision.PASS, "fake_fallback")
    assert [a.outcome for a in r.attempts] == ["unavailable", "answered"]


def test_fallback_miss_does_not_reject():
    r = one(down_with_fallback([]), MID)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)


def test_fallback_start_match_does_not_reject():
    assert one(down_with_fallback(), START).decision is Decision.UNVERIFIED


def test_fallback_not_consulted_when_authoritative_answers():
    fb = FakeArchive("fake_fallback", [FB_EXPOSURE], obscodes=(CODE,))
    c, _ = checker([], registry=WITH_FALLBACK, extra={"fake_fallback": fb})
    r = one(c, MID)
    assert r.reason is Reason.NO_EXPOSURE and fb.calls == 0


@pytest.mark.parametrize("mjd", [np.int64(57981), np.float32(57981.0), 57981])
def test_numpy_and_python_numbers_are_read_as_mjd(mjd):
    trk = make_tracklet(CODE, [mjd], [351.3], [-1.4], tracklet_id="a")
    assert trk.observations[0].mjd_utc == 57981.0


@pytest.mark.parametrize("value", [True, np.bool_(False)])
def test_a_boolean_time_is_refused(value):
    with pytest.raises(ValueError, match="True or False"):
        make_tracklet(CODE, [value], [351.3], [-1.4], tracklet_id="a")


SHARED_SITE = Registry(
    registry_version="test",
    source=(dict(source("archive"), covers_all_telescopes=False),),
)


@pytest.mark.parametrize(
    ("time", "decision", "reason"),
    [
        (MID, Decision.PASS, Reason.MID_MATCH),
        (START, Decision.UNVERIFIED, Reason.INCONCLUSIVE),
        ("2017-08-16T12:00:00.000", Decision.UNVERIFIED, Reason.INCONCLUSIVE),
    ],
    ids=["match", "start time", "no exposure"],
)
def test_an_archive_that_may_not_hold_every_telescope_only_confirms(
    time, decision, reason
):
    # Review of #117: at a shared site such as 568, another telescope may
    # have taken the observation, so "no exposure" proves nothing.
    archive = FakeArchive("archive", [EXPOSURE], obscodes=(CODE,))
    c = Checker(registry=SHARED_SITE, adapters={"archive": archive})
    r = c.check_observation(CODE, time, 351.3, -1.4, now=NOW)
    assert (r.decision, r.reason) == (decision, reason)
    if decision is Decision.UNVERIFIED:
        assert "can only confirm" in r.hint
        assert r.retry_after is None  # asking again would not help


# ---------------------------------------------------------------- batching and roll-ups


def test_tracklet_rollup():
    c, archive = checker([EXPOSURE])
    good = make_tracklet(
        CODE, [MID, MID], [351.3, 351.31], [-1.4, -1.41], tracklet_id="a"
    )
    res = c.check_tracklet(good, now=NOW)
    assert res.decision is Decision.PASS and archive.calls == 1


def test_one_bad_observation_rejects_tracklet():
    c, _ = checker([EXPOSURE])
    trk = make_tracklet(
        CODE, [MID, START], [351.3, 351.31], [-1.4, -1.41], tracklet_id="a"
    )
    res = c.check_tracklet(trk, now=NOW)
    assert res.decision is Decision.REJECT
    assert [o.reason for o in res.observations] == [Reason.MID_MATCH, Reason.START_TIME]


def test_not_checkable_observation_makes_tracklet_not_checkable():
    c, _ = checker([EXPOSURE])
    times = [MID, "2011-01-01T00:00:00"]
    trk = make_tracklet(CODE, times, [351.3, 351.31], [-1.4, -1.41], tracklet_id="a")
    res = c.check_tracklet(trk, now=NOW)
    assert res.decision is Decision.NOT_CHECKABLE
    assert [o.decision for o in res.observations] == [
        Decision.PASS,
        Decision.NOT_CHECKABLE,
    ]


class NightArchive(FakeArchive):
    """A fake archive whose answer depends on the night asked about."""

    def __init__(self, by_night):
        super().__init__("archive", obscodes=(CODE,))
        self.by_night = by_night

    def _query(self, obscode, window, region):
        self.calls += 1
        return list(self.by_night[int(window.start_mjd + 0.5)])


def test_bad_row_makes_only_its_own_group_unverified():
    # One row with an unreadable time must not stop the rest of the batch,
    # and must not reject anything (README.md, rule 3).
    later = "2017-09-16T09:58:42.000"
    bad = mid_exposure("archive", "not a time", CENTER, 1.1, 90.0, eid="bad")
    good = mid_exposure("archive", later, CENTER, 1.1, 90.0, eid="good")
    archive = NightArchive({57981: [bad], 58012: [good]})
    c = Checker(registry=REGISTRY, adapters={"archive": archive})
    trks = [
        make_tracklet(CODE, [t], [INSIDE[0]], [INSIDE[1]], tracklet_id=t)
        for t in (MID, later)
    ]
    first, second = (t.observations[0] for t in c.check_batch(trks, now=NOW).tracklets)
    assert (first.decision, first.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)
    assert (second.decision, second.reason) == (Decision.PASS, Reason.MID_MATCH)


def test_bulk_batch_costs_one_call():
    c, archive = checker([EXPOSURE])
    rng = np.random.default_rng(0)
    tracklets = [
        make_tracklet(
            CODE,
            [MID] * 4,
            351.3 + rng.uniform(-0.3, 0.3, 4),
            -1.4 + rng.uniform(-0.3, 0.3, 4),
            tracklet_id=f"t{i}",
            submission_id="s1",
        )
        for i in range(500)
    ]
    res = c.check_batch(tracklets, now=NOW)
    assert archive.calls == 1 and res.n_archive_calls == 1
    assert res.counts["PASS"] == 500


def test_empty_answer_is_not_reused_for_a_later_check():
    # The archive first has nothing, then the exposure arrives. A later check
    # must ask again, so the resubmission passes.
    c, archive = checker([], [EXPOSURE])
    assert one(c, MID).decision is Decision.REJECT
    assert one(c, MID).decision is Decision.PASS
    assert archive.calls == 2


def test_truncated_result_is_split():
    # The first answer is truncated, so the executor splits the query in two
    # and asks again. The first half is empty; the second holds the exposure.
    c, archive = checker(ResultTruncated("full"), [], [EXPOSURE])
    r = one(c, MID)
    assert r.decision is Decision.PASS and archive.calls == 3


def test_truncation_beyond_split_depth_is_unverified():
    c, _ = checker(ResultTruncated("full"), repeat=True)
    r = one(c, MID)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_duplicate_obs_ids_refused():
    c, _ = checker([EXPOSURE])
    trk = make_tracklet(
        CODE,
        [MID, MID],
        [351.3, 351.3],
        [-1.4, -1.4],
        tracklet_id="a",
        obs_ids=["x", "x"],
    )
    with pytest.raises(ValueError):
        c.check_tracklet(trk, now=NOW)


def test_result_json_round_trip():
    r = one(checker([EXPOSURE])[0], MID)
    again = ObservationResult.model_validate(json.loads(r.model_dump_json()))
    assert again == r


# ------------------------------------------------------- superseded releases
# README.md rule 17. The archive replaced an image whose time was 2 s late:
# the current release has mid-time 09:58:40, the superseded one 09:58:42.
CURRENT_FIXED = mid_exposure(
    "archive", "2017-08-16T09:58:40.000", CENTER, 1.1, 90.0, eid="new"
)
OLD = mid_exposure("archive", MID, CENTER, 1.1, 90.0, eid="old").model_copy(
    update={"superseded": True, "superseded_by": "new"}
)


def test_a_superseded_time_is_rejected_with_the_correct_time():
    r = one(checker([CURRENT_FIXED, OLD])[0], MID)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.SUPERSEDED_TIME)
    assert r.match.exposure.exposure_id == "old"
    assert r.corrected_mid_utc == "2017-08-16T09:58:40.000"
    assert "2017-08-16T09:58:40.000 UTC, -2.000 s from the reported time" in r.hint


def test_the_current_release_still_passes_its_own_time():
    r = one(checker([CURRENT_FIXED, OLD])[0], "2017-08-16T09:58:40.000")
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)
    assert r.match.exposure.exposure_id == "new"
    assert r.corrected_mid_utc is None


def test_a_superseded_exposure_alone_never_passes():
    r = one(checker([OLD.model_copy(update={"superseded_by": None})])[0], MID)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.SUPERSEDED_TIME)
    assert r.corrected_mid_utc is None
    assert "current release of this image was not found" in r.hint


def test_a_superseded_exposure_never_changes_another_result():
    # Its start matches, not its mid-time: the current release decides alone.
    r = one(checker([CURRENT_FIXED, OLD])[0], START)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.TIME_MISMATCH)
    assert r.match.exposure.exposure_id == "new"


def test_a_fallback_cannot_confirm_with_a_superseded_exposure():
    old_fb = FB_EXPOSURE.model_copy(update={"superseded": True})
    r = one(down_with_fallback([old_fb]), MID)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)


@pytest.mark.parametrize(
    ("time", "reason", "said"),
    [
        (START, Reason.START_TIME, "the start of the exposure"),
        (END, Reason.END_TIME, "the end of the exposure"),
    ],
)
def test_a_source_that_cannot_reject_still_rejects_a_wrong_time(time, reason, said):
    # README.md rule 17. Found in live TESS validation (13 December 2026):
    # reports of Sectors 71-73 give the image start time. A missed exposure
    # cannot make such a time right, so even a source that can only confirm
    # a match rejects it, and gives the correct time.
    c, archive = checker([EXPOSURE])
    archive.can_reject = False
    r = one(c, time)
    assert (r.decision, r.reason) == (Decision.REJECT, reason)
    assert f"matches {said}, not its mid-time" in r.hint
    assert f"The exposure mid-time is {MID} UTC." in r.hint


TT_AS_UTC = "2017-08-16T09:59:51.184"  # MID + TT - UTC (69.184 s)


def test_a_source_that_cannot_reject_rejects_tt_given_as_utc():
    # Inside a 600 s exposure (as in TESS), mid-time + 69.184 s is TT given
    # as UTC: no missed exposure can make it right.
    long = mid_exposure("archive", MID, CENTER, 1.1, 600.0, eid="long")
    c, archive = checker([long])
    archive.can_reject = False
    r = one(c, TT_AS_UTC)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.TIME_MISMATCH)
    assert "looks like TT rather than UTC" in r.hint
    assert f"The exposure mid-time is {MID} UTC." in r.hint


# README.md rule 18. Found in TESS validation A2 (13 December 2026): some
# images have no sky WCS, so where they point is unknown.
BLIND = EXPOSURE.model_copy(
    update={"exposure_id": "blind", "coverage": Coverage(kind="unknown")}
)
LATER = mid_exposure("archive", "2017-08-16T10:58:42.000", CENTER, 1.1, 90.0)
BLIND_LATER = LATER.model_copy(
    update={"exposure_id": "blind", "coverage": Coverage(kind="unknown")}
)


@pytest.mark.parametrize("time", [MID, T_IN, START])
def test_an_image_of_unknown_coverage_at_the_reported_time_is_unverified(time):
    r = one(checker([BLIND])[0], time)
    assert (r.decision, r.reason, r.match) == (
        Decision.UNVERIFIED,
        Reason.INCONCLUSIVE,
        None,
    )
    assert "falls within blind" in r.hint
    assert "no sky coordinates" in r.hint
    assert r.answers.coverage is None
    assert r.answers.exposure is (time == MID)


def test_an_image_of_unknown_coverage_at_another_time_changes_nothing():
    r = one(checker([BLIND_LATER])[0], MID)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.NO_EXPOSURE)


def test_an_image_of_unknown_coverage_does_not_stop_a_pass():
    r = one(checker([BLIND, EXPOSURE.model_copy(update={"ccd": "2"})])[0], MID)
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)
    assert r.match.exposure.exposure_id == "exp-1"


def test_a_wrong_time_is_still_rejected_next_to_an_image_of_unknown_coverage():
    # The covering image shows the time is its start. Detectors do not
    # overlap, so the other image cannot hold the position.
    r = one(checker([EXPOSURE, BLIND])[0], START)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.START_TIME)


def test_unknown_coverage_has_no_geometry():
    with pytest.raises(ValueError, match="no footprint and no position"):
        Coverage(kind="unknown", position=(0.0, 0.0))


def test_tt_offset_outside_the_exposure_is_not_rejected_by_an_index():
    # Outside the 90 s exposure, a missed exposure could hold that time.
    c, archive = checker([EXPOSURE])
    archive.can_reject = False
    r = one(c, TT_AS_UTC)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert "looks like TT rather than UTC" in r.hint


def test_a_source_that_cannot_reject_does_not_reject_an_unexplained_time():
    c, archive = checker([EXPOSURE])
    archive.can_reject = False
    r = one(c, T_IN)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert r.hint.startswith("This index can miss exposures")

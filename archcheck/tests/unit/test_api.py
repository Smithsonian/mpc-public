"""End-to-end tests: plan, then execute, then decide.

The DECam adapter runs on prepared responses.
"""

import json
from datetime import UTC, datetime
from typing import ClassVar

import numpy as np
import pytest
from conftest import FakeResponse, FakeTransport, make_client

from archcheck import Checker, Decision, Reason, make_tracklet
from archcheck.adapters.base import ArchiveAdapter
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter
from archcheck.models import Coverage, Exposure, Footprint, ObservationResult
from archcheck.registry import Registry, load_registry

NOW = datetime(2026, 12, 9, tzinfo=UTC)
MID = "2017-08-16T09:58:42.000"  # exposure c4d_170816_095757_ori: start 09:57:57, 90 s
START = "2017-08-16T09:57:57.000"
END = "2017-08-16T09:59:27.000"
INSIDE = (351.3, -1.4)
OUTSIDE = (348.0, -1.4)


def checker(*responses, repeat=False, registry=None, extra=None):
    t = FakeTransport(list(responses), repeat_last=repeat)
    adapters = {"noirlab_archive": NoirlabArchiveAdapter(http=make_client(t))}
    adapters.update(extra or {})
    return Checker(registry=registry or load_registry(), adapters=adapters), t


def one(c, time, pos=INSIDE, code="W84"):
    return c.check_observation(code, time, *pos, now=NOW)


def test_mid_time_passes(ok_two):
    r = one(checker(ok_two)[0], MID)
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)
    assert r.decided_by == "noirlab_archive" and r.route == "W84:all"
    assert r.match.exposure.exposure_id == "c4d_170816_095757_ori"
    assert r.match.mid_utc.startswith("2017-08-16T09:58:42")


def test_start_time_rejected(ok_two):
    r = one(checker(ok_two)[0], START)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.START_TIME)


def test_end_time_rejected(ok_two):
    assert one(checker(ok_two)[0], END).reason is Reason.END_TIME


def test_time_inside_exposure_but_not_mid(ok_two):
    assert one(checker(ok_two)[0], "2017-08-16T09:58:10").reason is Reason.TIME_MISMATCH


def test_tai_reported_time_gets_hint(ok_two):
    r = one(checker(ok_two)[0], "2017-08-16T09:59:19.000")  # mid + 37 s
    assert r.decision is Decision.REJECT and "TAI" in r.hint


def test_off_footprint_rejected(ok_two):
    r = one(checker(ok_two)[0], MID, OUTSIDE)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.NO_EXPOSURE)


def test_empty_archive_answer_rejects_without_ingest_allowance(ok_empty):
    r = one(checker(ok_empty)[0], MID)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.NO_EXPOSURE)


def test_archive_down_is_unverified_never_reject():
    c, _ = checker(FakeResponse(503), repeat=True)
    r = one(c, MID)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)
    assert r.retry_after is not None


def test_credential_failure_is_unverified():
    r = one(checker(FakeResponse(403))[0], MID)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.CREDENTIAL_FAILED)


def test_api_error_is_unverified():
    r = one(checker(FakeResponse(200, {"bad": 1}))[0], MID)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_unknown_obscode_not_accepted_without_calls():
    c, t = checker()
    r = one(c, MID, code="ZZZ")
    assert r.decision is Decision.NOT_ACCEPTED and t.requests == []


def test_before_coverage_not_accepted():
    c, _ = checker()
    assert one(c, "2011-01-01T00:00:00").decision is Decision.NOT_ACCEPTED


# ---------------------------------------------------------------- fallbacks


class FakeFallback(ArchiveAdapter):
    name: ClassVar[str] = "fake_fallback"
    obscodes: ClassVar[frozenset[str]] = frozenset({"W84"})
    time_scale: ClassVar[str] = "UTC"
    time_convention: ClassVar[str] = "MID"
    footprint_precision: ClassVar[str] = "exposure"

    def __init__(self, exposures):
        super().__init__(http=make_client(FakeTransport([])))
        self.exposures = exposures
        self.calls = 0

    def coverage(self, obscode):
        return Coverage(start="2012-09-01")

    def find_exposures(self, obscode, window, region):
        self.calls += 1
        return list(self.exposures)


FB_EXPOSURE = Exposure(
    archive="fake_fallback",
    exposure_id="x",
    time_native=MID,
    time_scale="UTC",
    time_convention="MID",
    exptime_s=90.0,
    footprint=Footprint(kind="circle", center=(351.0, -1.5), radius_deg=1.1),
)


def reg_with_fallback():
    base = load_registry().source[0].model_dump()
    fb = dict(base, adapter="fake_fallback", role="fallback", priority=1)
    return Registry(registry_version="test", source=(base, fb))


def test_fallback_confirms_while_authoritative_down():
    fb = FakeFallback([FB_EXPOSURE])
    c, _ = checker(
        FakeResponse(503),
        repeat=True,
        registry=reg_with_fallback(),
        extra={"fake_fallback": fb},
    )
    r = one(c, MID)
    assert (r.decision, r.decided_by) == (Decision.PASS, "fake_fallback")
    assert [a.outcome for a in r.attempts] == ["unavailable", "answered"]


def test_fallback_miss_does_not_reject():
    fb = FakeFallback([])
    c, _ = checker(
        FakeResponse(503),
        repeat=True,
        registry=reg_with_fallback(),
        extra={"fake_fallback": fb},
    )
    r = one(c, MID)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)


def test_fallback_start_match_does_not_reject():
    fb = FakeFallback([FB_EXPOSURE])
    c, _ = checker(
        FakeResponse(503),
        repeat=True,
        registry=reg_with_fallback(),
        extra={"fake_fallback": fb},
    )
    assert one(c, START).decision is Decision.UNVERIFIED


def test_fallback_not_consulted_when_authoritative_answers(ok_empty):
    fb = FakeFallback([FB_EXPOSURE])
    c, _ = checker(ok_empty, registry=reg_with_fallback(), extra={"fake_fallback": fb})
    r = one(c, MID)
    assert r.reason is Reason.NO_EXPOSURE and fb.calls == 0


# ---------------------------------------------------------------- batching and roll-ups


def test_tracklet_rollup(ok_two):
    c, t = checker(ok_two)
    good = make_tracklet(
        "W84", [MID, MID], [351.3, 351.31], [-1.4, -1.41], tracklet_id="a"
    )
    res = c.check_tracklet(good, now=NOW)
    assert res.decision is Decision.PASS and len(t.requests) == 1


def test_one_bad_observation_rejects_tracklet(ok_two):
    c, _ = checker(ok_two)
    trk = make_tracklet(
        "W84", [MID, START], [351.3, 351.31], [-1.4, -1.41], tracklet_id="a"
    )
    res = c.check_tracklet(trk, now=NOW)
    assert res.decision is Decision.REJECT
    assert [o.reason for o in res.observations] == [Reason.MID_MATCH, Reason.START_TIME]


def test_bulk_batch_costs_one_call(ok_two):
    c, t = checker(ok_two)
    rng = np.random.default_rng(0)
    tracklets = [
        make_tracklet(
            "W84",
            [MID] * 4,
            351.3 + rng.uniform(-0.3, 0.3, 4),
            -1.4 + rng.uniform(-0.3, 0.3, 4),
            tracklet_id=f"t{i}",
            submission_id="s1",
        )
        for i in range(500)
    ]
    res = c.check_batch(tracklets, now=NOW)
    assert len(t.requests) == 1 and res.n_archive_calls == 1
    assert res.counts["PASS"] == 500


def test_second_identical_check_uses_cache(ok_two):
    c, t = checker(ok_two)
    one(c, MID)
    r = one(c, MID)
    assert len(t.requests) == 1 and r.attempts[0].from_cache


def test_truncated_result_is_split(ok_two, ok_empty):
    # The first answer fills the 5,000-row limit. So the executor splits the
    # window in two and asks again. The earlier half is empty. The later half
    # holds the exposure, because its start (09:57:57) lies in that half.
    header = {
        k: "str"
        for k in (
            "dateobs_min",
            "exposure",
            "ra_center",
            "dec_center",
            "archive_filename",
        )
    }
    full = FakeResponse(200, [{"HEADER": header}] + [{}] * 5000)
    c, t = checker(full, ok_empty, ok_two)
    r = one(c, MID)
    assert r.decision is Decision.PASS and len(t.requests) == 3


def test_truncation_beyond_split_depth_is_unverified():
    header = {
        k: "str"
        for k in (
            "dateobs_min",
            "exposure",
            "ra_center",
            "dec_center",
            "archive_filename",
        )
    }
    full = FakeResponse(200, [{"HEADER": header}] + [{}] * 5000)
    c, _ = checker(full, repeat=True)
    r = one(c, MID)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_duplicate_obs_ids_refused(ok_two):
    c, _ = checker(ok_two)
    trk = make_tracklet(
        "W84",
        [MID, MID],
        [351.3, 351.3],
        [-1.4, -1.4],
        tracklet_id="a",
        obs_ids=["x", "x"],
    )
    with pytest.raises(ValueError):
        c.check_tracklet(trk, now=NOW)


def test_result_json_round_trip(ok_two):
    r = one(checker(ok_two)[0], MID)
    again = ObservationResult.model_validate(json.loads(r.model_dump_json()))
    assert again == r

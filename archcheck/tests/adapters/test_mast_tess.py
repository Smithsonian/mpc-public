"""C57 through the real planner, archive client and decision rules."""

import pytest
from conftest import (
    CASSETTES,
    FakeResponse,
    FakeTransport,
    all_active,
    exposure_times,
    make_client,
)

from archcheck import Checker, Decision, Reason, make_tracklet
from archcheck.adapters.base import ArchiveAPIError
from archcheck.adapters.mast_tess import MastTessAdapter
from archcheck.footprint import ImageProjectionError, image_pixel
from archcheck.models import ObservationResult, TimeMatch

DIR = CASSETTES / "mast_tess"
JUNO = ("2023-11-26T00:00:07.326Z", 162.597211171, 0.249182324)
PAO = ("2018-08-11T06:14:42.147Z", 325.34599, -42.50835)
LEGACY = "tess2018223055942-s0001-1-1-0120-s_ffic.fits"
CURRENT = "tess2023329235828-s0072-4-2-0267-s_ffic.fits"


def header(name):
    return FakeResponse(
        206,
        (DIR / f"{name}.fits.header").read_bytes(),
        {"Content-Range": "bytes 0-23039/35547840"},
    )


def responses(*files):
    return [FakeResponse(200, raw_text=(DIR / file).read_text()) for file in files]


def juno_search():
    return [
        *responses("sector.json", "schedule.csv", "juno.xml", "juno_next.xml"),
        *(
            header(key)
            for key in (
                "3148",
                "3508",
                "3828",
                "4148",
                "4508",
                "4828",
                "5148",
                "5508",
                "juno",
            )
        ),
    ]


def trial(queue):
    adapter = MastTessAdapter(make_client(FakeTransport(queue)))
    return Checker(registry=all_active("C57"), adapters={adapter.name: adapter})


def test_disabled_unless_explicitly_selected():
    r = Checker().check_observation("C57", *JUNO)
    assert (r.decision, r.reason, r.attempts) == (
        Decision.NOT_CHECKABLE,
        Reason.NOT_VALIDATED,
        (),
    )


def test_juno_at_midnight():
    checker = trial(juno_search())
    r = checker.check_observation("C57", *JUNO)
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)
    assert r.attempts[0].n_exposures == 9
    assert r.match.mid_utc == "2023-11-26T00:00:07.326"
    assert abs(r.match.offset_from_mid_s) < 0.001
    assert r.match.edge_distance_deg > 3
    exp = r.match.exposure
    assert exp.exposure_id == f"s0072/2023/329/4-2/{CURRENT}"
    assert (exp.time_native, exp.time_scale, exp.time_format) == (
        "3274.498956219613",
        "TDB",
        "jd",
    )
    assert exp.time_zero_jd == 2457000.0
    # The barycentric correction is stated, in seconds, for the core to remove.
    assert exp.light_time_s == exp.extra["clock"]["BARYCORR"] * 86400
    # TSTOP - TSTART, 20 ms shorter than the nominal 200 s (DRN 30, section 2.1).
    assert exp.exptime_s == pytest.approx(199.980, abs=0.001)
    assert (exp.extra["ffiindex"], exp.extra["data_rel"], exp.extra["dquality"]) == (
        884322,
        102,
        0,
    )
    saved = ObservationResult.model_validate_json(r.model_dump_json())
    assert image_pixel(saved.match.exposure.footprint, *JUNO[1:]) == pytest.approx(
        (1017.116, 1462.893), abs=0.002
    )
    client = checker.adapters["mast_tess"].http
    assert client.n_requests == 13
    assert client.transport.requests[-1]["url"] == exp.extra["url"]
    assert all(
        req["headers"]["Range"] == "bytes=0-23039"
        for req in client.transport.requests[4:]
    )


def test_release_difference_never_rejects_the_report():
    queue = responses(
        "paolicchi.json", "schedule.csv", "paolicchi.xml", "paolicchi_next.xml"
    )
    checker = trial([*queue, header("dr42"), header("dr1")])
    r = checker.check_observation("C57", *PAO)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert r.match.time_match is TimeMatch.IN_WINDOW
    assert r.match.exposure.extra["data_rel"] == 42
    assert r.match.mid_utc == "2018-08-11T06:14:40.170"
    assert r.match.offset_from_mid_s == pytest.approx(1.977, abs=0.001)
    old = checker.adapters["mast_tess"].read_ffi(LEGACY, original=True)
    assert old.exposure_id == f"s0001_original/2018/223/1-1/{LEGACY}"
    assert (old.extra["data_rel"], old.extra["ffiindex"]) == (1, None)
    assert exposure_times(old).mid_utc == "2018-08-11T06:14:42.148"


def test_batch_matches_individual_results_in_both_orders():
    cases = {"match": JUNO[0], "offset": "2023-11-26T00:00:10Z"}
    tracks = [
        make_tracklet("C57", [t], [JUNO[1]], [JUNO[2]], tracklet_id=k)
        for k, t in cases.items()
    ]
    solo = {
        k: trial(juno_search()).check_observation("C57", t, *JUNO[1:]).decision
        for k, t in cases.items()
    }
    assert solo == {"match": Decision.PASS, "offset": Decision.UNVERIFIED}
    for order in (tracks, tracks[::-1]):
        batch = trial(juno_search()).check_batch(order)
        assert {r.tracklet_id: r.decision for r in batch.tracklets} == solo
        assert batch.n_archive_calls == 13


def test_missing_sector_is_inconclusive():
    c = trial(responses("sector46.json", "schedule.csv"))
    r = c.check_observation("C57", JUNO[0], 180, 0)
    assert (r.decision, r.reason, r.match) == (
        Decision.UNVERIFIED,
        Reason.INCONCLUSIVE,
        None,
    )


@pytest.mark.parametrize(
    "key", ["BARYCORR", "CTYPE1  ", "DQUALITY", "IMAGTYPE", "SCCSA   ", "TIMESYS "]
)
def test_unreadable_header_does_not_silently_remove_a_candidate(key):
    queue = juno_search()
    bad = queue[4]
    bad.body = bad.body.replace(key.encode(), b"Q" * len(key))
    r = trial(queue).check_observation("C57", *JUNO)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_projection_failure(monkeypatch):
    def fail(*args):
        raise ImageProjectionError("inverse failed")

    monkeypatch.setattr("archcheck.executor.edge_distance_deg", fail)
    r = trial(juno_search()).check_observation("C57", *JUNO)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_wrong_header_does_not_supply_a_false_match():
    queue = juno_search()
    queue[4] = header("juno")
    r = trial(queue).check_observation("C57", *JUNO)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_refuse_wrong_detector_and_arbitrary_paths():
    a = MastTessAdapter(make_client(FakeTransport([header("metis")])))
    for name in (
        "../" + CURRENT,
        CURRENT.replace("ffic", "ffir"),
        "https://example.com",
    ):
        with pytest.raises(ValueError):
            a.read_ffi(name)
    with pytest.raises(ValueError):
        a.read_ffi(CURRENT, original=True)
    assert a.http.n_requests == 0
    with pytest.raises(ArchiveAPIError, match="detector"):
        a.read_ffi(CURRENT)

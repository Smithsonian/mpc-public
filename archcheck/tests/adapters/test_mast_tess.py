"""C57 through the real planner, archive client and decision rules."""

import pytest
from conftest import (
    CASSETTES,
    FakeResponse,
    FakeTransport,
    all_active,
    make_client,
)

from archcheck import Checker, Decision, Reason, make_tracklet
from archcheck.adapters.base import ArchiveAPIError
from archcheck.adapters.mast_tess import MastTessAdapter, ffi_path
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
    assert r.coverage_level == "detector"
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
    assert image_pixel(
        saved.match.exposure.coverage.footprint, *JUNO[1:]
    ) == pytest.approx((1017.116, 1462.893), abs=0.002)
    client = checker.adapters["mast_tess"].http
    assert client.n_requests == 13
    assert client.transport.requests[-1]["url"] == exp.extra["url"]
    assert all(
        req["headers"]["Range"] == "bytes=0-23039"
        for req in client.transport.requests[4:]
    )


ORIGINAL_LISTING = "original_s0001_223_1-1.html"


def paolicchi_search(listing=None):
    listing = listing or (DIR / ORIGINAL_LISTING).read_text()
    return [
        *responses(
            "paolicchi.json", "schedule.csv", "paolicchi.xml", "paolicchi_next.xml"
        ),
        FakeResponse(200, raw_text=listing),
        header("dr42"),
        header("dr1"),
    ]


def test_superseded_release_is_rejected_with_the_corrected_time():
    # README.md rule 17. The published report matches the original Sector 1
    # release (data release 1), whose times NASA later corrected by about
    # -2 s. Release 42 gives the corrected mid-time. The report is rejected,
    # and the hint gives the corrected time for the submitter.
    checker = trial(paolicchi_search())
    r = checker.check_observation("C57", *PAO)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.SUPERSEDED_TIME)
    old = r.match.exposure
    assert old.exposure_id == f"s0001_original/2018/223/1-1/{LEGACY}"
    assert old.superseded and old.superseded_by == f"s0001/2018/223/1-1/{LEGACY}"
    assert (old.extra["data_rel"], old.extra["ffiindex"]) == (1, None)
    assert r.match.time_match is TimeMatch.MID
    assert r.match.mid_utc == "2018-08-11T06:14:42.148"
    assert r.corrected_mid_utc == "2018-08-11T06:14:40.170"
    assert "-1.977 s from the reported time" in r.hint
    requests = checker.adapters["mast_tess"].http.transport.requests
    assert requests[4]["url"].endswith("/s0001_original/2018/223/1-1/")


def test_without_the_original_image_the_result_is_inconclusive():
    text = (DIR / ORIGINAL_LISTING).read_text()
    listing = "\n".join(line for line in text.splitlines() if "055942" not in line)
    queue = paolicchi_search(listing)
    del queue[-1]  # no original header is read
    r = trial(queue).check_observation("C57", *PAO)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert r.match.time_match is TimeMatch.IN_WINDOW
    assert r.match.exposure.extra["data_rel"] == 42
    assert r.match.offset_from_mid_s == pytest.approx(1.977, abs=0.001)
    assert r.corrected_mid_utc is None


def test_two_original_images_for_one_current_image_is_an_error():
    extra = 'href="tess2018223060000-s0001-1-1-0120-s_ffic.fits"'
    listing = (DIR / ORIGINAL_LISTING).read_text() + extra
    r = trial(paolicchi_search(listing)).check_observation("C57", *PAO)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_an_unexpected_file_in_the_original_listing_is_an_error():
    extra = 'href="tess2018223060000-s0001-1-2-0120-s_ffic.fits"'
    listing = (DIR / ORIGINAL_LISTING).read_text() + extra
    r = trial(paolicchi_search(listing)).check_observation("C57", *PAO)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_original_releases_exist_only_for_listed_sectors():
    with pytest.raises(ValueError):
        ffi_path("tess2018352015942-s0007-1-1-0120-s_ffic.fits", original=True)
    assert ffi_path(
        "tess2019357164649-s0019-1-1-0153-s_ffic.fits", original=True
    ).startswith("s0019_original/")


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


NO_WCS = "tess2022006200855-s0047-4-2-0218-s_ffic.fits"
# Turn a header into one with no sky WCS, as in NO_WCS (README.md rule 18).
WCS_CARDS = (b"CTYPE1  =", b"CTYPE2  =", b"CRVAL1  =", b"CRVAL2  =", b"CD1_1   =")
WCS_CARDS += (b"A_ORDER =",)


def without_wcs(response):
    for card in WCS_CARDS:
        assert card in response.body
        response.body = response.body.replace(card, b"Q" + card[1:])
    return response


def test_an_image_without_a_sky_wcs_has_unknown_coverage():
    # A real header (Sector 47, CCD 4-2, DQUALITY 32): no CTYPE or CRVAL.
    a = MastTessAdapter(make_client(FakeTransport([header("nowcs")])))
    exposure = a.read_ffi(NO_WCS)
    assert exposure.coverage.kind == "unknown"
    assert exposure.extra["sky_wcs"] is False
    assert exposure.exptime_s == pytest.approx(600, abs=1)


def test_a_neighbour_without_a_sky_wcs_does_not_stop_a_pass():
    # Regression (validation A2): one such image made the whole search
    # API_ERROR, even for a correct report in another image.
    queue = juno_search()
    queue[4] = without_wcs(queue[4])
    r = trial(queue).check_observation("C57", *JUNO)
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)


def test_a_report_in_an_image_without_a_sky_wcs_is_inconclusive():
    queue = juno_search()
    queue[-1] = without_wcs(queue[-1])
    r = trial(queue).check_observation("C57", *JUNO)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert f"falls within {ffi_path(CURRENT)}" in r.hint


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

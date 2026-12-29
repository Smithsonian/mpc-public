"""cadc_cfht on answers recorded live from CADC TAP (2026-12-09)."""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from conftest import (
    FakeResponse,
    FakeTransport,
    all_active,
    exposure_times,
    make_client,
    registry_for,
)

from archcheck import Checker, Decision, Reason, make_tracklet
from archcheck.adapters.base import ArchiveAPIError
from archcheck.adapters.cadc_cfht import CadcCfhtAdapter
from archcheck.adapters.cadc_ssois import TELINST
from archcheck.config import Settings
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import exposure_times_many
from archcheck.verdicts import _time_doubt

DIR = Path(__file__).parent / "cassettes" / "cadc_cfht"
ANSWER = (DIR / "tap_1605920_150.121_2.206.xml").read_text()
EMPTY = (DIR / "tap_empty.xml").read_text()
BAD = (DIR / "tap_bad_column.txt").read_text()
RA, DEC = 150.1208, 2.2057
START_MJD = 56309.54866  # exposure 1605920o, 120.115 s
START = "2013-01-17T13:10:04.224"
MID = "2013-01-17T13:11:04.282"
NOW = datetime(2026, 12, 9, tzinfo=UTC)
WINDOW = TimeWindow(start_mjd=START_MJD - 1741 / 86400, end_mjd=START_MJD + 61 / 86400)
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)


def cfht(*responses):
    t = FakeTransport(list(responses))
    return CadcCfhtAdapter(http=make_client(t)), t


def test_parses_live_answer():
    a, _ = cfht(FakeResponse(200, raw_text=ANSWER))
    (e,) = a.find_exposures("T14", WINDOW, POINT)
    assert e.exposure_id == "1605920o"
    assert (e.time_native, e.time_format, e.time_scale, e.time_convention) == (
        "56309.54866",
        "mjd",
        "UTC",
        "START",
    )
    assert e.exptime_s == pytest.approx(120.115)
    fp = e.coverage.footprint
    assert fp.kind == "polygon" and len(fp.vertices) == 4
    assert e.extra == {
        "observation_id": "1605920",
        "data_release": "2014-08-31T00:00:00.000",
        "proposal_id": "13AD99",
        "instrument": "MegaPrime",
    }
    t = exposure_times(e)
    assert (t.start_utc, t.mid_utc) == (START, MID)


def test_query_is_bounded_in_time_sky_and_rows():
    a, t = cfht(FakeResponse(200, raw_text=EMPTY))
    a.find_exposures("T14", WINDOW, POINT)
    req = t.requests[0]
    assert req["url"] == "https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/argus/sync"
    p = req["params"]
    assert (p["REQUEST"], p["LANG"], p["MAXREC"]) == (
        "doQuery",
        "ADQL",
        a.max_rows_per_query,
    )
    assert "FORMAT" not in p  # VOTable, the default answer format
    q = p["QUERY"]
    sent = a.query_window(WINDOW)  # the planned window, ended later
    end = sent.end_mjd + 180.0 / 86400.0  # and later again (OTHER_CAMERA_MARGIN_S)
    assert f"time_bounds_lower BETWEEN {sent.start_mjd!r} AND {end!r}" in q
    assert f"CIRCLE('ICRS', {RA!r}, {DEC!r}, " in q
    assert "p.calibrationLevel = 1" in q and "o.type IN ('OBJECT', " in q
    # Sky frames that CADC marks as calibration count too.
    assert "intent" not in q


def test_bad_outline_raises_rather_than_dropping():
    a, _ = cfht(
        FakeResponse(200, raw_text=ANSWER.replace("<TD>polygon", "<TD>circle", 1))
    )
    with pytest.raises(ArchiveAPIError, match="outline"):
        a.find_exposures("T14", WINDOW, POINT)


def test_missing_time_raises_rather_than_dropping():
    a, _ = cfht(
        FakeResponse(200, raw_text=ANSWER.replace("<TD>56309.54866</TD>", "<TD/>", 1))
    )
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("T14", WINDOW, POINT)


def test_packaged_registry_keeps_t14_in_testing():
    # Not checkable until more header checks, the validation record and
    # shadow mode (TODO.md).
    c = Checker(registry=registry_for("T14"), adapters={})
    r = c.check_observation("T14", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.NOT_CHECKABLE, Reason.NOT_VALIDATED)


# ---------------------------------------------------------------- end to end, with T14 active


def checker(official):
    t = FakeTransport(official, repeat_last=True)
    adapters = {"cadc_cfht": CadcCfhtAdapter(http=make_client(t))}
    return Checker(registry=all_active("T14"), adapters=adapters), t


@pytest.mark.parametrize(
    ("time", "pos", "decision", "reason"),
    [
        (MID, (RA, DEC), Decision.PASS, Reason.MID_MATCH),
        # T14 is CFHT alone, so CADC's answer can reject (README rule 2).
        (START, (RA, DEC), Decision.REJECT, Reason.START_TIME),
        (MID, (RA + 3.0, DEC), Decision.REJECT, Reason.NO_EXPOSURE),
    ],
)
def test_official_answer_decides(time, pos, decision, reason):
    c, _ = checker([FakeResponse(200, raw_text=ANSWER)])
    r = c.check_observation("T14", time, *pos, now=NOW)
    assert (r.decision, r.reason) == (decision, reason)


def test_empty_answer_rejects():
    c, _ = checker([FakeResponse(200, raw_text=EMPTY)])
    r = c.check_observation("T14", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.NO_EXPOSURE)
    assert r.match is None and r.retry_after is None
    assert [a.outcome for a in r.attempts] == ["answered"]


def test_t14_has_no_fallback():
    # SSOIS's MegaCam mid-times can be 2 s early, so it is not used for T14.
    assert "T14" not in TELINST
    assert [s.adapter for s in all_active("T14").source] == ["cadc_cfht"] * 2
    c, _ = checker([FakeResponse(503)])
    r = c.check_observation("T14", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)
    assert [a.outcome for a in r.attempts] == ["unavailable"]


def test_t14_can_reject_only_from_february_2003():
    # Before that, the camera was CFH12K. Its outlines and the old published
    # times are not exact enough to reject.
    now, old = all_active("T14").source
    assert (now.covers_all_telescopes, now.coverage_start) == (True, date(2003, 2, 1))
    assert (old.covers_all_telescopes, old.coverage_end) == (False, date(2003, 1, 31))


def test_568_has_no_source():
    # CFHT must report under T14. The MPC refuses CFHT observations reported
    # under 568 (all of Maunakea) before archcheck is called (README rule 12).
    assert registry_for("568").source == ()
    r = Checker(adapters={}).check_observation("568", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.NOT_CHECKABLE, Reason.NO_ADAPTER)


def test_outline_that_is_not_a_polygon_is_an_api_error():
    c, _ = checker(
        [FakeResponse(200, raw_text=ANSWER.replace("<TD>polygon", "<TD>circle", 1))]
    )
    r = c.check_observation("T14", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_query_reaches_back_for_long_exposures():
    # Raw exposure 2582316o lasted 1984.339 s. An observation reported at its
    # end must still find it, so the query must start that long before.
    c, t = checker([FakeResponse(200, raw_text=EMPTY)])
    c.check_observation("T14", MID, RA, DEC, now=NOW)
    q = t.requests[0]["params"]["QUERY"]
    start = float(q.split("time_bounds_lower BETWEEN ")[1].split(" AND ")[0])
    reported = START_MJD + 60.0575 / 86400  # MID as an MJD
    assert CadcCfhtAdapter.max_exptime_s >= 1984.339
    assert (reported - start) * 86400 >= CadcCfhtAdapter.max_exptime_s


@pytest.mark.parametrize("exptime", ["-1.0", "0.0", "3600.5"])
def test_exposure_time_out_of_range_raises(exptime):
    a, _ = cfht(
        FakeResponse(
            200,
            raw_text=ANSWER.replace(
                "<TD>120.11499999999988</TD>", f"<TD>{exptime}</TD>", 1
            ),
        )
    )
    with pytest.raises(ArchiveAPIError, match="exposure time"):
        a.find_exposures("T14", WINDOW, POINT)


def test_missing_product_id_raises():
    a, _ = cfht(
        FakeResponse(200, raw_text=ANSWER.replace("<TD>1605920o</TD>", "<TD/>", 1))
    )
    with pytest.raises(ArchiveAPIError, match="productID"):
        a.find_exposures("T14", WINDOW, POINT)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (
            'name="time_exposure" datatype="double" unit="s"',
            'name="time_exposure" datatype="double" unit="d"',
        ),
        (
            'name="time_bounds_lower" datatype="double" unit="d"',
            'name="time_bounds_lower" datatype="double"',
        ),
    ],
)
def test_unexpected_time_unit_raises(old, new):
    # A time in days read as seconds could confirm a wrong time (review of #118).
    assert ANSWER.count(old) == 1
    a, _ = cfht(FakeResponse(200, raw_text=ANSWER.replace(old, new)))
    with pytest.raises(ArchiveAPIError, match="unit"):
        a.find_exposures("T14", WINDOW, POINT)


# ---------------------------------------------------------------- shutter times (2017 on)
#
# Real published observations, real CADC answers and real raw headers.
# 2170764o (2017-09-13) has shutter times. 2074708o (2017-01-29) has none.

SEP = {
    "answer": (DIR / "tap_2170764o.xml").read_text(),
    "header": (DIR / "header_2170764o.txt").read_text(),
    "pos": (351.7969, 0.8810),
    "published": "2017-09-13T09:52:56.496Z",
    "from_mjd_obs": "2017-09-13T09:52:54.149Z",
}
JAN = {
    "answer": (DIR / "tap_2074708o.xml").read_text(),
    "header": (DIR / "header_2074708o.txt").read_text(),
    "pos": (17.9523, 10.1792),
    "published": "2017-01-29T06:10:36.422Z",
    "from_mjd_obs": "2017-01-29T06:10:33.691Z",
}


def check(case, time, header=None, pos=None):
    header = header or FakeResponse(206, raw_text=case["header"])
    c, t = checker([FakeResponse(200, raw_text=case["answer"]), header])
    return c.check_observation("T14", time, *(pos or case["pos"]), now=NOW), t


def test_the_shutter_times_replace_the_wrong_start_time():
    r, t = check(SEP, SEP["published"])
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)
    assert abs(r.match.offset_from_mid_s) < 0.05
    e = r.match.exposure
    assert (e.time_native, e.time_format) == ("2017-09-13T09:52:16.455", "isot")
    assert e.exptime_s == pytest.approx(80.012)
    assert (e.wrong_time.time_native, e.time_error_s) == ("58009.4112746", 0.0)
    req = t.requests[1]
    assert req["url"].endswith("/data/pub/CFHT/2170764o.fits.fz")
    assert req["headers"]["Range"] == "bytes=0-11519"  # not the 300 MB file


def test_a_time_from_mjd_obs_is_rejected_and_explained():
    r, _ = check(SEP, SEP["from_mjd_obs"])
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.TIME_MISMATCH)
    assert r.hint.startswith("the reported time is 2.3 s before the middle of")
    assert "2170764" in r.hint and "MJD-OBS" in r.hint and "SHUTOPEN" in r.hint
    assert r.match.offset_from_mid_s == pytest.approx(-2.31, abs=0.02)


@pytest.mark.parametrize(
    "time",
    [
        "2017-09-13T09:52:16.455Z",  # the start
        "2017-09-13T09:52:51.500Z",  # neither the real nor the old mid-time
        "2017-09-13T09:53:00.000Z",
        "2017-09-13T09:53:33.500Z",  # 37 s late
    ],
)
def test_any_other_wrong_time_still_rejects(time):
    assert check(SEP, time)[0].decision is Decision.REJECT


def test_a_source_that_can_only_confirm_does_not_reject_a_time_from_mjd_obs():
    c, _ = checker(
        [
            FakeResponse(200, raw_text=SEP["answer"]),
            FakeResponse(206, raw_text=SEP["header"]),
        ]
    )
    entry = c.registry.source[0]
    limited = entry.model_copy(update={"covers_all_telescopes": False})
    registry = c.registry.model_copy(update={"source": (limited,)})
    c = Checker(registry=registry, adapters=c.adapters)
    r = c.check_observation("T14", SEP["from_mjd_obs"], *SEP["pos"], now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert "can only confirm" in r.hint and "MJD-OBS" in r.hint


def test_an_unknown_real_time_wins_over_a_known_wrong_time():
    # Two exposures could explain the reported time. The real time of one is
    # not known, so the observation may be right and must not be rejected.
    a, _ = cfht(
        FakeResponse(200, raw_text=SEP["answer"]),
        FakeResponse(206, raw_text=SEP["header"]),
    )
    ra, dec = SEP["pos"]
    (known,) = a.find_exposures(
        "T14",
        TimeWindow(start_mjd=58009.411, end_mjd=58009.412),
        SkyRegion(ra_deg=ra, dec_deg=dec, radius_deg=0.0),
    )
    unknown = known.model_copy(
        update={"time_error_s": 6.0, "time_note": "not sure", "wrong_time": None}
    )
    (obs,) = make_tracklet(
        "T14", [SEP["from_mjd_obs"]], [ra], [dec], tracklet_id="t"
    ).observations
    for exposures in ([known, unknown], [unknown, known]):
        timed = list(zip(exposures, exposure_times_many(exposures), strict=True))
        _, note, unsure = _time_doubt(obs, timed, Settings())
        assert (note, unsure) == ("not sure", True)


@pytest.mark.parametrize("which", ["published", "from_mjd_obs"])
def test_without_shutter_times_the_time_neither_passes_nor_rejects(which):
    r, _ = check(JAN, JAN[which])
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert "no shutter times" in r.hint
    assert r.match.exposure.time_error_s == 6.0


def test_without_shutter_times_a_time_far_off_or_another_place_rejects():
    r, _ = check(JAN, "2017-01-29T06:12:00Z")
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.TIME_MISMATCH)
    ra, dec = JAN["pos"]
    r, _ = check(JAN, JAN["published"], pos=(ra + 3.0, dec))
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.NO_EXPOSURE)


def test_a_header_that_is_not_public_does_not_reject_or_stop_the_source():
    r, _ = check(SEP, SEP["published"], FakeResponse(401, raw_text="no"))
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert "not public yet" in r.hint
    assert [a.outcome for a in r.attempts] == ["answered"]


@pytest.mark.parametrize(
    "mirror",
    [h for h in sorted(CadcCfhtAdapter.allowed_hosts) if h.endswith("canfar.net")],
)
def test_a_download_is_followed_to_each_storage_site(mirror):
    c, _ = checker(
        [
            FakeResponse(200, raw_text=SEP["answer"]),
            FakeResponse(303, headers={"Location": f"https://{mirror}/files/x"}),
            FakeResponse(206, raw_text=SEP["header"]),
        ]
    )
    r = c.check_observation("T14", SEP["published"], *SEP["pos"], now=NOW)
    assert r.decision is Decision.PASS


@pytest.mark.parametrize(
    "answer",
    [
        FakeResponse(404, raw_text="no"),
        FakeResponse(303, headers={"Location": "https://example.org/files/x"}),
        FakeResponse(206, raw_text="not a header"),
        FakeResponse(206, raw_text=SEP["header"].replace("'2170764o'", "'2170765o'")),
    ],
)
def test_an_unexpected_header_answer_is_an_api_error(answer):
    r, _ = check(SEP, SEP["published"], answer)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_an_outage_of_the_file_service_is_an_outage():
    r, _ = check(SEP, SEP["published"], FakeResponse(503))
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)
    assert r.retry_after is not None


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("09:53:36.467", "09:59:36.467"),  # does not fit EXPTIME
        ("09:52:16.455", "09:52:76.455"),  # not a time
    ],
)
def test_shutter_times_that_make_no_sense_are_not_used(old, new):
    assert SEP["header"].count(old) == 1
    header = FakeResponse(206, raw_text=SEP["header"].replace(old, new))
    r, _ = check(SEP, SEP["published"], header)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)


def test_no_header_is_read_before_2017():
    c, t = checker([FakeResponse(200, raw_text=ANSWER)])
    assert c.check_observation("T14", MID, RA, DEC, now=NOW).decision is Decision.PASS
    assert len(t.requests) == 1


def test_each_header_is_read_once():
    a, t = cfht(
        FakeResponse(200, raw_text=SEP["answer"]),
        FakeResponse(206, raw_text=SEP["header"]),
        FakeResponse(200, raw_text=SEP["answer"]),
    )
    ra, dec = SEP["pos"]
    where = SkyRegion(ra_deg=ra, dec_deg=dec, radius_deg=0.0)
    when = TimeWindow(start_mjd=58009.411, end_mjd=58009.412)
    first = a.find_exposures("T14", when, where)
    assert a.find_exposures("T14", when, where) == first
    assert len(first) == 1 and len(t.requests) == 3


# ---------------------------------------------------------------- CFHT's other cameras
#
# Real CADC answers, and one real raw header (SITELLE).

SITELLE = {
    "answer": (DIR / "tap_sitelle_2438730o.xml").read_text(),
    "header": (DIR / "header_sitelle_2438730o.txt").read_text(),
    "pos": (328.40, 17.67),
}
CFH12K = (DIR / "tap_cfh12k_616150o.xml").read_text()
WIRCAM = (DIR / "tap_wircam_1605992o.xml").read_text()
NO_OUTLINE = (DIR / "tap_no_outline_733243o.xml").read_text()


HEADER_12K = (DIR / "header_cfh12k_616150o.txt").read_text()
SMALL = (DIR / "tap_small_outline_551141o.xml").read_text()


def one(answer, start, pos, *header):
    a, _ = cfht(FakeResponse(200, raw_text=answer), *header)
    window = TimeWindow(start_mjd=start - 0.01, end_mjd=start + 0.01)
    region = SkyRegion(ra_deg=pos[0], dec_deg=pos[1], radius_deg=0.0)
    (e,) = a.find_exposures("T14", window, region)
    return e


def test_sitelle_uses_its_shutter_times():
    # The shutter was open from 07:33:41.218 to 07:34:26.269.
    r, _ = check(SITELLE, "2019-09-27T07:34:03.744Z")
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)
    # SITELLE writes "T7:33:41.218". The hour gets its missing zero.
    assert r.match.exposure.time_native == "2019-09-27T07:33:41.218"
    # MJD-OBS (07:33:38.87) plus half of the 45 s is 2.4 s too early.
    r, _ = check(SITELLE, "2019-09-27T07:34:01.370Z")
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.TIME_MISMATCH)
    assert "SITELLE" in r.hint and "SHUTOPEN" in r.hint


def cfh12k(header):
    pos = (58.4, -9.37)
    return one(CFH12K, 52265.1938527, pos, FakeResponse(206, raw_text=header))


def test_cfh12k_uses_the_start_time_in_its_header():
    e = cfh12k(HEADER_12K)
    assert (e.exposure_id, e.time_native, e.exptime_s) == (
        "616150o",
        "2001-12-22T04:39:08.87",
        30.0,
    )
    assert e.time_error_s == 0.0 and e.wrong_time is None
    assert exposure_times(e).mid_utc == "2001-12-22T04:39:23.870"


def test_cfh12k_dates_with_slashes_are_read():
    # Written like this for a few weeks in March and April 2000.
    e = cfh12k(HEADER_12K.replace("'2001-12-22'", "'2001/12/22'"))
    assert e.time_native == "2001-12-22T04:39:08.87"


def test_a_cfh12k_header_without_a_usable_date_is_not_trusted():
    # Real header of 526743o, from March 2000: DATE-OBS = '2020-0/-3/25'.
    broken = (DIR / "header_cfh12k_526743o.txt").read_text()
    e = cfh12k(broken.replace("526743o", "616150o"))
    assert e.time_error_s == 3600.0 and "can be wrong by minutes" in e.time_note


def test_a_cfh12k_file_that_cannot_be_read_does_not_stop_the_source():
    e = one(CFH12K, 52265.1938527, (58.4, -9.37), FakeResponse(401, raw_text="no"))
    assert e.time_error_s == 3600.0


def test_the_search_for_cfh12k_allows_for_a_late_start_at_cadc():
    # On 2000-01-01, CADC's start of 515611o is 7 minutes after the real start.
    a, t = cfht(FakeResponse(200, raw_text=EMPTY))
    a.find_exposures("T14", TimeWindow(start_mjd=51544.0, end_mjd=51544.5), POINT)
    end = float(t.requests[0]["params"]["QUERY"].split(" AND ")[4].split()[0])
    assert end >= 51544.5 + 3600 / 86400


def test_an_outline_that_is_too_small_does_not_reject():
    # Published observation of 1998 DU9. CADC's outline of 551141o is 0.06 by
    # 0.11 deg. CFH12K's field is about 0.7 by 0.47 deg, so it holds the object.
    c, _ = checker([FakeResponse(200, raw_text=SMALL)])
    time = "2000-09-30T13:08:36.960Z"
    r = c.check_observation("T14", time, 119.51358, 19.41494, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert "outline of it is too small" in r.hint
    r = c.check_observation("T14", time, 125.0, 19.41494, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert "can only confirm" in r.hint


def test_shutter_times_far_from_the_start_time_are_not_trusted():
    # Seen in SITELLE 2711627o: the shutter opens 112 s before UTC-OBS.
    header = SITELLE["header"].replace("T7:33:41.218", "T7:31:41.218")
    header = header.replace("T7:34:26.269", "T7:32:26.269")
    r, _ = check(
        SITELLE, "2019-09-27T07:34:01.370Z", FakeResponse(206, raw_text=header)
    )
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert "do not agree" in r.hint


@pytest.mark.parametrize(
    ("time", "pos", "decision"),
    [
        ("2013-01-17T19:17:10.0Z", (251.1, 20.0), Decision.UNVERIFIED),
        ("2013-01-17T19:18:00.0Z", (251.1, 20.0), Decision.UNVERIFIED),  # last part
        ("2013-01-17T19:25:00.0Z", (251.1, 20.0), Decision.REJECT),
        ("2013-01-17T19:17:10.0Z", (253.0, 20.0), Decision.REJECT),
    ],
)
def test_wircam_never_passes_and_a_match_never_rejects(time, pos, decision):
    # One file holds five exposures of 5 s, from 19:17:07.76 to 19:18:02.83.
    # CADC gives it as one exposure of 5 s.
    c, _ = checker([FakeResponse(200, raw_text=WIRCAM)])
    r = c.check_observation("T14", time, *pos, now=NOW)
    assert r.decision is decision
    if decision is Decision.UNVERIFIED:
        assert r.reason is Reason.INCONCLUSIVE
        assert "WIRCam" in r.hint and "1605992o" in r.hint


@pytest.mark.parametrize(
    ("time", "decision"),
    [
        ("2004-01-21T13:49:07.4Z", Decision.UNVERIFIED),  # its mid-time
        ("2004-01-21T14:10:00.0Z", Decision.REJECT),
    ],
)
def test_an_exposure_without_an_outline_does_not_reject_at_its_time(time, decision):
    # CADC does not say where the telescope pointed, so it may be anywhere.
    c, _ = checker([FakeResponse(200, raw_text=NO_OUTLINE)])
    r = c.check_observation("T14", time, 10.0, -20.0, now=NOW)
    assert r.decision is decision
    if decision is Decision.UNVERIFIED:
        assert "does not say where CFHT pointed" in r.hint


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("<TD>CFH12K MOSAIC</TD>", "<TD>A NEW CAMERA</TD>"),
        ("<TD>CFH12K MOSAIC</TD>", "<TD />"),
        ("<TD>616150o</TD>", "<TD>616150x</TD>"),
    ],
)
def test_an_unknown_camera_or_product_is_not_trusted(old, new):
    assert CFH12K.count(old) == 1
    e = one(CFH12K.replace(old, new), 52265.1938527, (58.4, -9.37))
    assert e.time_error_s > 60.0 and e.time_note


def test_the_query_asks_for_every_camera():
    a, t = cfht(FakeResponse(200, raw_text=EMPTY))
    a.find_exposures("T14", WINDOW, POINT)
    q = t.requests[0]["params"]["QUERY"]
    assert "instrument_name =" not in q  # any other camera must stop a REJECT
    assert "p.position_bounds IS NULL OR " in q and "position_bounds_size" in q


# ---------------------------------------------------------------- CFHT's own exposure list
#
# Real published observation of 2016 UF101. CFHT took exposure 3214603 for it,
# but CADC does not show that exposure to the public.

LIST = json.loads((DIR / "cfht_list_2025-08-22.json").read_text())
AT_CADC = (DIR / "tap_ids_2025-08-23.xml").read_text()
NOTHING_THERE = (DIR / "tap_uf101_none.xml").read_text()
UF101 = ("2025-08-23T14:35:37.75Z", 81.753541, 33.611999)


def check_uf101(listed, time=UF101[0]):
    c, t = checker(
        [
            FakeResponse(200, raw_text=NOTHING_THERE),
            listed,
            FakeResponse(200, raw_text=AT_CADC),
        ]
    )
    return c.check_observation("T14", time, *UF101[1:], now=NOW), t


def test_an_exposure_that_cadc_hides_does_not_reject():
    r, t = check_uf101(FakeResponse(200, LIST))
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)
    assert "3214603o" in r.hint and "does not show" in r.hint
    assert t.requests[1]["method"] == "POST"
    assert t.requests[1]["json"] == {"observationNight": "2025-08-22"}


@pytest.mark.parametrize(
    "time",
    [
        "2025-08-23T14:31:52.00Z",  # exposure 3214602, which CADC shows elsewhere
        "2025-08-23T14:00:00.00Z",  # no exposure on the list
    ],
)
def test_the_list_does_not_stop_other_rejections(time):
    r, _ = check_uf101(FakeResponse(200, LIST), time)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.NO_EXPOSURE)


@pytest.mark.parametrize(
    ("listed", "reason"),
    [
        (FakeResponse(200, {"error": "changed"}), Reason.API_ERROR),
        (FakeResponse(200, {"exposure": [{"obsid": "1"}]}), Reason.API_ERROR),
        (FakeResponse(503), Reason.SOURCE_DOWN),
    ],
)
def test_a_list_that_cannot_be_read_does_not_reject(listed, reason):
    c, _ = checker([FakeResponse(200, raw_text=NOTHING_THERE), listed])
    r = c.check_observation("T14", *UF101, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, reason)

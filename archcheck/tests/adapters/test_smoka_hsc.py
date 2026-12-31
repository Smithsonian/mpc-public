"""smoka_hsc on two short made-up lists in the format of SMOKA's yearly lists."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import (
    FakeResponse,
    FakeTransport,
    all_active,
    exposure_times,
    make_client,
)

from archcheck import Checker, Decision, Reason
from archcheck.adapters.base import AdapterError, ArchiveAPIError, SourceUnavailable
from archcheck.adapters.cadc_subaru import CadcSubaruAdapter
from archcheck.adapters.hsc_field import FIELD_RADIUS_DEG
from archcheck.adapters.smoka_hsc import (
    CACHE_SECONDS,
    RETRY_SECONDS,
    ROWS_SEEN,
    SmokaHscAdapter,
)
from archcheck.models import SkyRegion, TimeWindow
from archcheck.registry import load_registry

CASSETTES = Path(__file__).parent / "cassettes"
LIST_2015 = (CASSETTES / "smoka_hsc" / "HSC_2015_example.txt").read_text()
LIST_2019 = (CASSETTES / "smoka_hsc" / "HSC_2019_example.txt").read_text()
CADC = (CASSETTES / "cadc_subaru" / "tap_HSCA021804_177.775_3.905.xml").read_text()

# A published observation of the centaur 2001 XZ255 (see the cassette README).
RA, DEC = 177.77479, 3.90456
PUBLISHED = "2015-01-25T13:45:47.980Z"
START = "2015-01-25T13:45:17.943"
END = "2015-01-25T13:46:17.943"
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)
MJD = 57047.57312  # 2015-01-25 13:45:18
WINDOW = TimeWindow(start_mjd=MJD - 600 / 86400, end_mjd=MJD + 600 / 86400)
NOW = datetime(2026, 12, 30, tzinfo=UTC)


def smoka(*responses, **kwargs):
    t = FakeTransport(
        [FakeResponse(200, raw_text=r) if isinstance(r, str) else r for r in responses],
        **kwargs,
    )
    a = SmokaHscAdapter(http=make_client(t))
    a.rows_seen = {}  # the examples are shorter than the real lists
    return a, t


def find(text, window=WINDOW, region=POINT):
    return smoka(text)[0].find_exposures("T09", window, region)


def around(day_mjd, ra, dec):
    return (
        TimeWindow(start_mjd=day_mjd, end_mjd=day_mjd + 0.9),
        SkyRegion(ra_deg=ra, dec_deg=dec, radius_deg=0.0),
    )


# ------------------------------------------------------------- reading the lists


def test_parses_a_real_exposure():
    exposures = find(LIST_2015)
    assert [e.exposure_id for e in exposures] == ["HSCA021802XX", "HSCA021804XX"]
    e = exposures[1]
    assert (e.time_native, e.time_format, e.time_scale, e.time_convention) == (
        START,
        "isot",
        "UTC",
        "START",
    )
    assert e.exptime_s == 60.0
    assert exposure_times(e).mid_utc == "2015-01-25T13:45:47.943"
    fp = e.coverage.footprint
    assert (fp.kind, fp.radius_deg, e.coverage.level) == (
        "circle",
        FIELD_RADIUS_DEG,
        "field",
    )
    assert fp.center == pytest.approx((177.330979, 3.500608), abs=1e-6)
    assert e.extra == {
        "filter": "HSC-i2",
        "data_type": "OBJECT",
        "observation_mode": "IMAG",
    }


def test_the_example_has_the_exposures_of_the_cadc_cassette():
    t = FakeTransport([FakeResponse(200, raw_text=CADC)])
    copy = CadcSubaruAdapter(http=make_client(t)).find_exposures("T09", WINDOW, POINT)
    ours = find(LIST_2015)
    assert [e.exposure_id for e in copy] == [e.exposure_id for e in ours]
    for a, b in zip(ours, copy, strict=True):
        assert exposure_times(a).mid_utc == exposure_times(b).mid_utc
        assert a.exptime_s == b.exptime_s


def test_only_fields_that_meet_the_region_are_returned():
    # The next field of the same night, 0.90 degrees and more away, is left out.
    far = SkyRegion(ra_deg=178.0691, dec_deg=2.6193, radius_deg=0.0)  # EXAMPLE_03
    assert [e.exposure_id for e in find(LIST_2015, region=far)] == [
        "HSCA900006XX",
        "HSCA900007XX",
    ]
    # A region with a radius reaches further by that radius.
    wide = SkyRegion(ra_deg=178.0691, dec_deg=2.6193, radius_deg=0.3)
    assert len(find(LIST_2015, region=wide)) == 4


def test_a_field_south_of_the_equator():
    south = SkyRegion(ra_deg=171.25, dec_deg=-2.0, radius_deg=0.0)  # EXAMPLE_05
    found = find(LIST_2015, region=south)
    assert [e.exposure_id for e in found] == ["HSCA900010XX", "HSCA900011XX"]
    assert found[0].coverage.footprint.center == pytest.approx((171.25, -2.0), abs=1e-6)
    north = SkyRegion(ra_deg=171.25, dec_deg=2.0, radius_deg=0.0)
    assert "HSCA900010XX" not in [e.exposure_id for e in find(LIST_2015, region=north)]


def test_a_start_with_60_seconds_is_the_next_minute():
    window, region = around(58543.0, 150.0, 10.0)
    found = {e.exposure_id: e for e in find(LIST_2019, window, region)}
    assert found["HSCA900104XX"].time_native == "2019-03-01T07:15:00.000"
    assert exposure_times(found["HSCA900104XX"]).mid_utc == "2019-03-01T07:15:15.000"


def test_60_seconds_at_the_end_of_an_hour():
    window, region = around(58543.0, 150.0, 10.0)
    text = LIST_2019.replace("07:14:60.000", "07:59:60.000", 1)
    found = {e.exposure_id: e for e in find(text, window, region)}
    assert found["HSCA900104XX"].time_native == "2019-03-01T08:00:00.000"


@pytest.mark.parametrize(
    "seconds",
    [
        "07:14:61.000",
        "07:14:60.500",
        "07:99:60.000",
        "23:59:60.000",
        "7:14:59.000",
    ],
)
def test_other_impossible_starts_are_refused(seconds):
    window, region = around(58543.0, 150.0, 10.0)
    text = LIST_2019.replace("07:14:60.000", seconds.ljust(12), 1)
    with pytest.raises(ArchiveAPIError):
        find(text, window, region)


def test_frames_that_do_not_show_the_sky_are_left_out():
    for old, new in (
        ("OBJECT           IMAG  ", "FOCUSING         IMAG  "),
        ("OBJECT           IMAG  ", "DOMEFLAT         IMAG  "),
        ("K2C01T011", "TEST     "),
    ):
        assert old in LIST_2015
        assert find(LIST_2015.replace(old, new)) == []


def test_a_frame_of_zero_seconds_is_left_out_and_does_not_block_the_field():
    # Like HSCA006026XX of 2014-09-17.
    text = LIST_2015.replace("      3.0   70.100", "      0.0   70.100")
    assert [e.exposure_id for e in find(text)] == ["HSCA021804XX"]


def test_only_the_whole_name_test_is_a_test():
    assert len(find(LIST_2015.replace("K2C01T011  ", "TEST FIELD "))) == 2
    assert len(find(LIST_2015.replace("K2C01T011", "         "))) == 2


def test_a_standard_star_is_a_sky_exposure():
    text = LIST_2015.replace("OBJECT           IMAG", "STANDARD_STAR    IMAG")
    assert len(find(text)) == 2


def test_a_real_field_in_launcher_mode_is_kept():
    text = LIST_2015.replace("IMAG             K2C01T011", "LAUNCHER         K2C01T011")
    assert len(find(text)) == 2


# ------------------------------------------------- a list that cannot be trusted


@pytest.mark.parametrize(
    ("old", "new", "match"),
    [
        ("#FRAME_ID", "FRAME_ID", "header"),
        ("UT_STR", "UT_BEG", "format may have changed"),
        ("OBJECT           IMAG  ", "SOMETHING        IMAG  ", "unknown DATA_TYP"),
        ("OBJECT           IMAG  ", "OBJECT           NEW   ", "unknown OBS_MOD"),
        ("HSCA021804XX", "HSCA02180400", "bad line"),
        ("HSCA021804XX 2015-01-25", "HSCA021804XX 2016-01-25", "bad line"),
        ("HSCA021804XX 2015-01-25", "HSCA021804XX 2015-1-25", "bad line"),
        # A date that does not exist would never be asked for.
        ("HSCA021804XX 2015-01-25", "HSCA021804XX 2015-02-30", "bad line"),
        ("HSCA021804XX 2015-01-25", "HSCA021804XX 2015-W04-7", "bad line"),
        ("OBJECT2", "OBJECT3", "another order"),
        # A second EXPTIME would replace the first one, and the middle would be wrong.
        (" ALTITUDE ", " EXPTIME  ", "another order"),
        ("DATE_OBS   FITS_SIZE[MB]", "FITS_SIZE[MB]   DATE_OBS", "another order"),
        # The same exposure twice: another one may be missing.
        ("HSCA900001XX", "HSCA021804XX", "twice"),
        ("11:49:19.435", "11:49:19,435", "bad RA2000"),
        ("+03:30:02.19", "+93:30:02.19", "bad pointing"),
        ("+03:30:02.19", "+03:99:02.19", "bad DEC2000"),
        ("11:49:19.435", "11:49:60.000", "bad RA2000"),
        ("     60.0   70.200", "     -1.0   70.200", "exposure time"),
        ("     60.0   70.200", "   7200.0   70.200", "exposure time"),
        ("     60.0   70.200", "     ----   70.200", "bad EXPTIME"),
    ],
)
def test_a_changed_list_is_an_error(old, new, match):
    assert old in LIST_2015
    with pytest.raises(ArchiveAPIError, match=match):
        find(LIST_2015.replace(old, new))


@pytest.mark.parametrize("cut", [1, 40, 308])
def test_a_list_that_ends_in_the_middle_of_a_line_is_an_error(cut):
    with pytest.raises(ArchiveAPIError):
        find(LIST_2015[:-cut])


def test_a_list_with_fewer_exposures_than_before_is_an_error():
    # The file ends after a whole line, just before the exposure that is asked.
    end = LIST_2015.index("HSCA021804XX")
    a, _ = smoka(LIST_2015[:end])
    a.rows_seen = {2015: 13}
    with pytest.raises(ArchiveAPIError, match="cut off"):
        a.find_exposures("T09", WINDOW, POINT)


def test_a_list_that_became_shorter_is_an_error():
    first = LIST_2015.replace("HSCA9000", "HSCA9001")
    a, _ = smoka(LIST_2015 + first.split("\n")[2] + "\n", LIST_2015)
    now = [0.0]
    a.http.clock = lambda: now[0]
    assert len(a.find_exposures("T09", WINDOW, POINT)) == 2
    now[0] = CACHE_SECONDS + 1.0
    with pytest.raises(ArchiveAPIError, match="13 exposures, but had 14"):
        a.find_exposures("T09", WINDOW, POINT)
    assert ROWS_SEEN[2015] == 15089  # another adapter starts with its own copy


def test_a_line_of_another_length_is_an_error():
    line = next(x for x in LIST_2015.split("\n") if x.startswith("HSCA900002XX"))
    with pytest.raises(ArchiveAPIError, match="bad line"):
        find(LIST_2015.replace(line, line[:-9]))


def test_the_packaged_adapter_knows_the_size_of_every_list():
    assert sorted(ROWS_SEEN) == list(range(2014, 2026))
    a = SmokaHscAdapter(
        http=make_client(FakeTransport([FakeResponse(200, raw_text=LIST_2015)]))
    )
    with pytest.raises(ArchiveAPIError, match="13 exposures, but had 15089"):
        a.find_exposures("T09", WINDOW, POINT)


def test_a_list_without_exposures_is_an_error():
    with pytest.raises(ArchiveAPIError, match="no exposures"):
        find("\n".join(LIST_2015.split("\n")[:2]) + "\n")


# ------------------------------------------------------------ requests and memory


def test_one_request_for_each_year_and_no_search():
    a, t = smoka(LIST_2015)
    for _ in range(3):
        assert len(a.find_exposures("T09", WINDOW, POINT)) == 2
    (request,) = t.requests
    assert request["url"] == "https://smoka.nao.ac.jp/status/obslog/HSC_2015.txt"
    assert request["params"] is None


def test_a_night_at_new_year_reads_both_lists():
    # The same real exposure, moved to each side of New Year.
    old = LIST_2015.replace("2015-01-25", "2015-12-31").replace(
        "13:45:17.943", "23:58:00.000"
    )
    new = (
        LIST_2015.replace("2015-01-25", "2016-01-01")
        .replace("13:45:17.943", "00:01:00.000")
        .replace("HSCA0218", "HSCA0948")
    )
    a, t = smoka(old, new)
    window = TimeWindow(start_mjd=57387.99, end_mjd=57388.01)
    found = a.find_exposures("T09", window, POINT)
    assert [e.time_native for e in found] == [
        "2015-12-31T23:58:00.000",
        "2016-01-01T00:01:00.000",
    ]
    assert [r["url"][-8:-4] for r in t.requests] == ["2015", "2016"]


def test_a_window_that_ends_just_before_new_year_also_reads_the_next_list():
    # The base class ends the query window 120 s later than the planned one.
    a, t = smoka(LIST_2015, FakeResponse(404))
    window = TimeWindow(start_mjd=57387.9, end_mjd=57388.0 - 60 / 86400)
    with pytest.raises(ArchiveAPIError):  # an error, never "nothing found"
        a.find_exposures("T09", window, POINT)
    assert len(t.requests) == 2


def test_an_old_list_is_read_again():
    a, t = smoka(LIST_2015, LIST_2015)
    now = [0.0]
    a.http.clock = lambda: now[0]
    a.find_exposures("T09", WINDOW, POINT)
    now[0] = CACHE_SECONDS - 1.0
    a.find_exposures("T09", WINDOW, POINT)
    assert len(t.requests) == 1
    now[0] = CACHE_SECONDS + 1.0
    a.find_exposures("T09", WINDOW, POINT)
    assert len(t.requests) == 2


BAD_ROW = LIST_2015.replace("OBJECT           IMAG  ", "SOMETHING        IMAG  ")


@pytest.mark.parametrize(
    "bad",
    [
        "<html>maintenance</html>",
        BAD_ROW,
        LIST_2015.replace(" OBJECT2 ", "\tOBJECT2\t"),
        FakeResponse(404, raw_text="Not Found"),
        FakeResponse(403, raw_text="Forbidden"),
    ],
    ids=["not a list", "unknown type", "another header", "no list", "refused"],
)
def test_a_bad_list_is_asked_again_only_after_a_while(bad):
    a, t = smoka(bad, LIST_2015)
    now = [0.0]
    a.http.clock = lambda: now[0]
    for _ in range(5):  # for example five nights of one batch
        with pytest.raises(AdapterError):
            a.find_exposures("T09", WINDOW, POINT)
    assert len(t.requests) == 1
    now[0] = RETRY_SECONDS + 1.0
    assert len(a.find_exposures("T09", WINDOW, POINT)) == 2
    assert len(t.requests) == 2


def test_asking_often_does_not_postpone_the_next_try():
    a, t = smoka(BAD_ROW, LIST_2015)
    now = [0.0]
    a.http.clock = lambda: now[0]
    for now[0] in (0.0, RETRY_SECONDS / 2, RETRY_SECONDS - 1.0):
        with pytest.raises(AdapterError):
            a.find_exposures("T09", WINDOW, POINT)
    assert len(t.requests) == 1
    now[0] = RETRY_SECONDS + 1.0
    assert len(a.find_exposures("T09", WINDOW, POINT)) == 2


def test_an_outage_is_not_an_empty_answer():
    a, t = smoka(FakeResponse(503), repeat_last=True)
    for _ in range(3):
        with pytest.raises(SourceUnavailable):
            a.find_exposures("T09", WINDOW, POINT)
    # The client tried 4 times, once. The adapter did not ask again.
    assert len(t.requests) == 4


def test_requests_are_slow():
    # SMOKA is a small service. One request every 10 s is the fastest.
    assert SmokaHscAdapter().http.rate_limit_per_s <= 0.1


# --------------------------------------------------- end to end, with T09 active


def checker(official, fallback=CADC):
    a, _ = smoka(official, repeat_last=True)
    t = FakeTransport([FakeResponse(200, raw_text=fallback)], repeat_last=True)
    adapters = {"smoka_hsc": a, "cadc_subaru": CadcSubaruAdapter(http=make_client(t))}
    return Checker(registry=all_active("T09"), adapters=adapters)


def test_t09_sources_stay_in_testing():
    sources = [s for s in load_registry().source if s.obscode == "T09"]
    assert [(s.adapter, s.role, s.status) for s in sources] == [
        ("smoka_hsc", "authoritative", "testing"),
        ("cadc_subaru", "fallback", "testing"),
    ]
    assert not sources[0].covers_all_telescopes
    # After these dates, a missing exposure would only mean "not public yet".
    assert str(sources[0].coverage_end) == "2025-05-31"
    assert str(sources[1].coverage_end) == "2016-06-02"
    r = Checker(adapters={}).check_observation("T09", PUBLISHED, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.NOT_CHECKABLE, Reason.NOT_VALIDATED)


@pytest.mark.parametrize(
    ("time", "decision", "reason"),
    [
        (PUBLISHED, Decision.PASS, Reason.MID_MATCH),
        # The middle of UT-STR and UT-END, which most observers report.
        ("2015-01-25T13:45:48.86Z", Decision.PASS, Reason.MID_MATCH),
        # UT-END - EXPTIME / 2, with a time cut to 5 decimals of a day.
        ("2015-01-25T13:45:50.2Z", Decision.PASS, Reason.MID_MATCH),
        # SMOKA lists only one camera here. So it does not reject.
        (START, Decision.UNVERIFIED, Reason.INCONCLUSIVE),
        (END, Decision.UNVERIFIED, Reason.INCONCLUSIVE),
        ("2015-01-25T13:46:24.94Z", Decision.UNVERIFIED, Reason.INCONCLUSIVE),  # TAI
        ("2015-01-25T12:45:47.98Z", Decision.UNVERIFIED, Reason.INCONCLUSIVE),
    ],
)
def test_only_a_middle_is_confirmed(time, decision, reason):
    r = checker(LIST_2015).check_observation("T09", time, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (decision, reason)
    if decision is Decision.PASS:
        assert (r.decided_by, r.match.exposure.exposure_id) == (
            "smoka_hsc",
            "HSCA021804XX",
        )


@pytest.mark.parametrize("seconds", ["39.308", "40.808", "42.308"])
def test_known_limit_start_and_end_of_a_very_short_exposure_also_pass(seconds):
    # HSCA021802XX lasts 3 s, so its start and its end are 1.5 s from its middle,
    # inside the T09 tolerance (docs/subaru/README.md, "Known limits").
    time = f"2015-01-25T13:44:{seconds}Z"
    r = checker(LIST_2015).check_observation("T09", time, RA, DEC, now=NOW)
    assert (r.decision, r.match.exposure.exposure_id) == (Decision.PASS, "HSCA021802XX")


def test_known_limit_a_start_in_tai_passes_for_an_exposure_of_70_seconds():
    text = LIST_2015.replace("     60.0   70.200", "     70.0   70.200")
    # TAI was 35 s ahead of UTC on this date, which is half of the exposure.
    time = "2015-01-25T13:45:52.943Z"
    r = checker(text).check_observation("T09", time, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)


@pytest.mark.parametrize(("offset", "passes"), [(3.4, True), (3.6, False)])
def test_the_tolerance_ends_at_3_5_seconds(offset, passes):
    time = f"2015-01-25T13:45:{47.943 + offset:.3f}Z"
    r = checker(LIST_2015).check_observation("T09", time, RA, DEC, now=NOW)
    assert (r.decision is Decision.PASS) == passes


@pytest.mark.parametrize(("arcsec", "passes"), [(-5, True), (5, True), (15, False)])
def test_the_field_ends_at_its_circle_and_the_edge_margin(arcsec, passes):
    # The edge margin of the core is 10 arcsec. The pointing is 3.500608 degrees north.
    dec = 3.500608 + FIELD_RADIUS_DEG + arcsec / 3600.0
    r = checker(LIST_2015).check_observation("T09", PUBLISHED, 177.330979, dec, now=NOW)
    assert (r.decision is Decision.PASS) == passes


def test_a_position_outside_the_field_is_not_confirmed():
    r = checker(LIST_2015).check_observation("T09", PUBLISHED, RA, DEC + 1.0, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.INCONCLUSIVE)


def test_the_copy_at_cadc_confirms_while_smoka_is_down():
    r = checker(FakeResponse(503)).check_observation("T09", PUBLISHED, RA, DEC, now=NOW)
    assert (r.decision, r.decided_by) == (Decision.PASS, "cadc_subaru")

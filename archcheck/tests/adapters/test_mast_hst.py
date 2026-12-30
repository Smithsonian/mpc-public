"""mast_hst on answers recorded live from MAST's TAP service (2026-12-22).

The ACS/WFC exposures are two of visit jf560 (2024). Asteroid (327962) 2007 EJ151
is in the first one. The WFC3/UVIS exposures are five of visit idj554 (2018),
whose rows have one polygon each. The query has no sky condition, so each answer
holds every exposure in its time window, anywhere on the sky.
"""

from datetime import UTC, datetime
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
from archcheck.adapters.base import ArchiveAPIError, ResultTruncated
from archcheck.adapters.mast_hst import (
    CALIBRATION_TARGETS,
    MastHstAdapter,
    polygon_footprint,
    split_polygons,
)
from archcheck.footprint import contains as _contains
from archcheck.models import SkyRegion, TimeWindow

DIR = Path(__file__).parent / "cassettes" / "mast_hst"
ANSWER = (DIR / "tap_jf560_112.126_26.105.xml").read_text()
EMPTY = (DIR / "tap_empty.xml").read_text()
WITHOUT_TOP = (DIR / "tap_without_top.xml").read_text()
BAD = (DIR / "tap_bad_column.xml").read_text()
WFC3 = (DIR / "tap_idj554_28.692_-0.153.xml").read_text()
LEVEL3 = (DIR / "tap_id5905_level3.xml").read_text()
PARALLEL = (DIR / "tap_jfcpaoatq_16.291_1.962.xml").read_text()
# Asteroid (327962) 2007 EJ151 in jf560redq, from JPL Horizons (observer: Hubble,
# @-48; astrometric) at EXPSTART + EXPTIME / 2 = 2024-09-14 05:51:01.130 UTC.
RA, DEC = 112.125867059, 26.104515196
START_MJD = 60567.24181284722  # t_min of jf560redq; EXPSTART is 60567.24181286
START = "2024-09-14T05:48:12.630"
MID = "2024-09-14T05:51:01.130"  # start + 337 s / 2
REPORTED = "2024-09-14T05:51:01.598"  # (EXPSTART + EXPEND) / 2, see the README
MU69_RA, MU69_DEC = 282.986017, -20.885086  # 2016-10-24T06:24:02.880Z
NOW = datetime(2026, 12, 22, tzinfo=UTC)
WINDOW = TimeWindow(start_mjd=START_MJD - 0.03, end_mjd=START_MJD + 0.03)
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)


def contains(fp, ra, dec, margin):
    return _contains(fp, ra, dec, margin)[0]


IDS = ["jf560redq", "jf560reeq"]
# A point in the gap between the two CCDs of jf560redq: halfway between the
# middles of the facing edges of its two polygons.
GAP = (112.13183, 26.11592)


def mast(*responses):
    t = FakeTransport(list(responses))
    return MastHstAdapter(http=make_client(t)), t


def test_parses_live_answer():
    a, _ = mast(FakeResponse(200, raw_text=ANSWER))
    exposures = a.find_exposures("250", WINDOW, POINT)
    assert sorted({e.exposure_id for e in exposures}) == IDS
    # One Exposure for each CCD polygon.
    assert sorted((e.exposure_id, e.ccd) for e in exposures) == [
        (i, c) for i in IDS for c in ("1", "2")
    ]
    e = next(x for x in exposures if (x.exposure_id, x.ccd) == ("jf560redq", "1"))
    assert (e.time_native, e.time_format, e.time_scale, e.time_convention) == (
        "60567.24181284722",
        "mjd",
        "UTC",
        "START",
    )
    assert e.exptime_s == pytest.approx(337.0)
    assert e.coverage.kind == "area" and e.coverage.level == "detector"
    assert e.extra["instrument"] == "ACS/WFC"
    t = exposure_times(e)
    assert (t.start_utc, t.mid_utc) == (START, MID)


def redq(exposures, ccd):
    (e,) = [x for x in exposures if (x.exposure_id, x.ccd) == ("jf560redq", ccd)]
    return e.coverage.footprint


def test_each_ccd_has_its_own_footprint_and_the_gap_is_not_covered():
    a, _ = mast(FakeResponse(200, raw_text=ANSWER))
    exposures = a.find_exposures("250", WINDOW, POINT)
    one, two = redq(exposures, "1"), redq(exposures, "2")
    assert one.kind == two.kind == "polygon"
    # The asteroid is on polygon 1 only.
    assert contains(one, RA, DEC, 0.0) and not contains(two, RA, DEC, 0.0)
    # Inside polygon 2, at its centre.
    assert contains(two, 112.14798, 26.11368, 0.0)
    # The gap between the CCDs is now not covered (it was, with one outline).
    assert not contains(one, *GAP, 0.0) and not contains(two, *GAP, 0.0)
    assert not contains(one, RA + 0.2, DEC, 0.0)


def test_wfc3_uvis_rows_have_one_polygon_each():
    # Recorded live: MAST gives one polygon for each WFC3/UVIS exposure, even
    # for a full frame with two CCDs (see the module docstring).
    t = 58154.38535466435  # t_min of idj554c5q
    window = TimeWindow(start_mjd=t - 0.03, end_mjd=t + 0.03)
    point = SkyRegion(ra_deg=28.6918, dec_deg=-0.1530, radius_deg=0.0)
    a, _ = mast(FakeResponse(200, raw_text=WFC3))
    exposures = a.find_exposures("250", window, point)
    assert sorted(e.exposure_id for e in exposures) == [
        "idj554bzq",
        "idj554c1q",
        "idj554c3q",
        "idj554c5q",
        "idj554c7q",
    ]
    assert {e.ccd for e in exposures} == {"1"}
    assert {e.extra["instrument"] for e in exposures} == {"WFC3/UVIS"}
    (c5q,) = [e for e in exposures if e.exposure_id == "idj554c5q"]
    assert (c5q.time_native, c5q.exptime_s) == ("58154.38535466435", 427.0)
    assert contains(c5q.coverage.footprint, 28.6918, -0.1530, 0.0)


def test_query_is_bounded_in_time_and_rows_not_sky():
    a, t = mast(FakeResponse(200, raw_text=EMPTY))
    assert a.find_exposures("250", WINDOW, POINT) == []
    req = t.requests[0]
    assert req["url"] == "https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync"
    p = req["params"]
    # Half the base class's limit, so two CCD rows per exposure never reach it.
    assert a.top == a.max_rows_per_query // 2
    assert (p["REQUEST"], p["LANG"], p["MAXREC"]) == ("doQuery", "ADQL", a.top)
    q = p["QUERY"]
    assert q.startswith(f"SELECT DISTINCT TOP {a.top} ")
    sent = a.query_window(WINDOW)
    assert f"t_min BETWEEN {sent.start_mjd!r} AND {sent.end_mjd!r}" in q
    # No sky condition (AGENTS.md rule 7, the one-spacecraft exception).
    assert "s_ra" not in q and "s_dec" not in q and "INTERSECTS" not in q
    assert "calib_level IN (2, 3)" in q
    assert "obs_id NOT LIKE 'hst%'" in q and "obs_id NOT LIKE '%0'" in q
    # Every calibration target is in the query's NOT IN list.
    listed = q.split("target_name NOT IN (", 1)[1].split(")", 1)[0]
    assert {name.strip(" '") for name in listed.split(",")} == set(CALIBRATION_TARGETS)


def test_the_sky_region_does_not_change_the_query():
    a = MastHstAdapter()
    far = SkyRegion(ra_deg=RA + 150.0, dec_deg=-DEC, radius_deg=5.0)
    assert a.build_query(WINDOW, POINT) == a.build_query(WINDOW, far)


def test_known_calibration_targets_are_listed_and_any_is_not():
    expected = {"BIAS", "DARK", "DARK-NM", "DEUTERIUM", "EARTH-CALIB", "TUNGSTEN"}
    expected |= {"DARK-EARTH-CALIB", "NONE"}  # found at calibration level 3
    assert expected <= set(CALIBRATION_TARGETS)
    assert "ANY" not in CALIBRATION_TARGETS


def test_mast_reports_overflow_without_top():
    # Recorded live: a query without TOP ends with QUERY_STATUS OVERFLOW,
    # even with only 2 rows. That is why the adapter always sends TOP.
    assert WITHOUT_TOP.count("<TR>") == 2
    assert 'value="OVERFLOW"' in WITHOUT_TOP
    a, _ = mast(FakeResponse(200, raw_text=WITHOUT_TOP))
    with pytest.raises(ResultTruncated):
        a.find_exposures("250", WINDOW, POINT)
    assert 'value="OVERFLOW"' not in ANSWER and 'value="OVERFLOW"' not in EMPTY


def test_answer_that_reaches_top_is_truncated():
    # TOP 2 cuts silently, so 2 rows must mean "maybe more". The adapter
    # counts the raw rows, before they become 4 CCD rows.
    a, _ = mast(FakeResponse(200, raw_text=ANSWER))
    a.max_rows_per_query = 4  # TOP is 2
    with pytest.raises(ResultTruncated, match="limit of 2"):
        a.find_exposures("250", WINDOW, POINT)


def test_answer_below_top_is_not_truncated():
    a, _ = mast(FakeResponse(200, raw_text=ANSWER))
    a.max_rows_per_query = 6  # TOP is 3; 2 rows become 4 Exposures
    assert len(a.find_exposures("250", WINDOW, POINT)) == 4


# jfcpaoatq (ACS/WFC, 91 s, 2025-06-22) is a parallel exposure. MAST's s_ra,
# s_dec for it is the prime target, IC 1613 (16.0854, 2.0579), 0.23 degrees from
# its farthest CCD corner. This position is on its CCD polygon 2, 0.21 degrees
# from s_ra, s_dec: a sky box of 0.1 degrees round the position missed it.
PARALLEL_POS = (16.28027, 1.97258)
PARALLEL_MID = "2025-06-22T00:11:17.987"  # t_min + 91 s / 2
PARALLEL_T = 60848.00732045139  # t_min of jfcpaoatq


def test_parallel_exposure_whose_centre_is_off_its_ccds_is_found():
    a, _ = mast(FakeResponse(200, raw_text=PARALLEL))
    window = TimeWindow(start_mjd=PARALLEL_T - 0.03, end_mjd=PARALLEL_T + 0.03)
    point = SkyRegion(ra_deg=PARALLEL_POS[0], dec_deg=PARALLEL_POS[1], radius_deg=0.0)
    exposures = a.find_exposures("250", window, point)
    # The prime WFC3/UVIS exposures and the ACS/WFC parallels are both there.
    assert {e.extra["instrument"] for e in exposures} == {"ACS/WFC", "WFC3/UVIS"}
    covering = {
        (e.exposure_id, e.ccd)
        for e in exposures
        if contains(e.coverage.footprint, *PARALLEL_POS, 0.0)
    }
    assert ("jfcpaoatq", "2") in covering


def test_parallel_exposure_confirms_end_to_end():
    c, _ = checker([FakeResponse(200, raw_text=PARALLEL)])
    r = c.check_observation("250", PARALLEL_MID, *PARALLEL_POS, now=NOW)
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)


@pytest.mark.parametrize("target", CALIBRATION_TARGETS)
def test_calibration_frame_raises_rather_than_confirming(target):
    # The query leaves calibration frames out. A dark has the outline of where
    # Hubble pointed but no image of the sky, so if one comes back anyway it
    # must not confirm an observation.
    a, _ = mast(
        FakeResponse(
            200, raw_text=ANSWER.replace("<TD>J0728+2607</TD>", f"<TD>{target}</TD>", 1)
        )
    )
    with pytest.raises(ArchiveAPIError, match="calibration frame"):
        a.find_exposures("250", WINDOW, POINT)


@pytest.mark.parametrize("empty", ["<TD></TD>", "<TD/>", "<TD>   </TD>"])
def test_row_without_target_name_raises(empty):
    # An empty name passes NOT IN, and a calibration frame could hide behind it.
    a, _ = mast(
        FakeResponse(200, raw_text=ANSWER.replace("<TD>J0728+2607</TD>", empty, 1))
    )
    with pytest.raises(ArchiveAPIError, match="no target_name"):
        a.find_exposures("250", WINDOW, POINT)


def test_calibration_check_ignores_case_and_spaces():
    a, _ = mast(
        FakeResponse(
            200, raw_text=ANSWER.replace("<TD>J0728+2607</TD>", "<TD> dark </TD>", 1)
        )
    )
    with pytest.raises(ArchiveAPIError, match=r"calibration frame \(DARK\)"):
        a.find_exposures("250", WINDOW, POINT)


def test_pure_parallel_target_any_is_sky():
    a, _ = mast(
        FakeResponse(
            200, raw_text=ANSWER.replace("<TD>J0728+2607</TD>", "<TD>ANY</TD>")
        )
    )
    assert len(a.find_exposures("250", WINDOW, POINT)) == 4


def test_bad_column_is_an_api_error():
    a, _ = mast(FakeResponse(400, raw_text=BAD))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("250", WINDOW, POINT)


def test_region_that_is_not_a_polygon_raises_rather_than_dropping():
    a, _ = mast(
        FakeResponse(200, raw_text=ANSWER.replace("<TD>POLYGON", "<TD>CIRCLE", 1))
    )
    with pytest.raises(ArchiveAPIError, match="polygon"):
        a.find_exposures("250", WINDOW, POINT)


def test_three_polygons_is_an_error():
    end = "26.139200244259445</TD>"  # the end of the first row's s_region
    third = " POLYGON 112.1 26.1 112.11 26.1 112.11 26.11 112.1 26.1"
    a, _ = mast(
        FakeResponse(200, raw_text=ANSWER.replace(end, end[:-5] + third + "</TD>", 1))
    )
    with pytest.raises(ArchiveAPIError, match="3 polygons"):
        a.find_exposures("250", WINDOW, POINT)


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("", "no polygon"),
        ("POLYGON 1.0 2.0 3.0", "odd number"),
        ("POLYGON 1.0 2.0 3.0 x", "unreadable"),
        ("POLYGON 1.0 2.0 3.0 4.0", "fewer than 3 corners"),
        ("POLYGON 1.0 2.0 3.0 4.0 1.0 2.0", "fewer than 3 corners"),
        ("POLYGON 1.0 nan 3.0 4.0 5.0 6.0", "not a number"),
        # A word that is not a frame name is never skipped. "nan" and "inf" are
        # letters only, but they are not frames. The first word is read as a number.
        ("POLYGON nan 1.0 2.0 3.0 4.0 5.0 6.0", "odd number"),
        ("POLYGON inf 1.0 2.0 3.0 4.0 5.0 6.0", "odd number"),
        ("POLYGON NaN 1.0 2.0 3.0 4.0 5.0 6.0", "odd number"),
        ("POLYGON nan 1.0 2.0 3.0 4.0 5.0", "not a number"),
        ("POLYGON -inf 1.0 2.0 3.0 4.0 5.0", "not a number"),
        ("POLYGON GALACTIC 1.0 2.0 3.0 4.0 5.0", "unreadable"),
    ],
)
def test_bad_polygons_raise(text, match):
    with pytest.raises(ArchiveAPIError, match=match):
        for part in split_polygons("x", text):
            polygon_footprint("x", part)


def test_frame_name_after_polygon_is_accepted():
    # Some MAST services write POLYGON ICRS ra1 dec1 ... .
    plain = "POLYGON 359.99 1.0 0.01 1.0 0.01 1.02 359.99 1.02"
    framed = "POLYGON ICRS 359.99 1.0 0.01 1.0 0.01 1.02 359.99 1.02"
    assert polygon_footprint("x", plain) == polygon_footprint("x", framed)
    for frame in ("FK5", "J2000", "icrs"):
        other = framed.replace("ICRS", frame)
        assert polygon_footprint("x", plain) == polygon_footprint("x", other)
    assert split_polygons("x", framed + " POLYGON ICRS 1 1 2 1 2 2") == [
        framed,
        "POLYGON ICRS 1 1 2 1 2 2",
    ]
    a, _ = mast(FakeResponse(200, raw_text=ANSWER.replace("POLYGON ", "POLYGON ICRS ")))
    framed_exposures = a.find_exposures("250", WINDOW, POINT)
    b, _ = mast(FakeResponse(200, raw_text=ANSWER))
    assert [e.coverage for e in framed_exposures] == [
        e.coverage for e in b.find_exposures("250", WINDOW, POINT)
    ]


def test_missing_time_raises_rather_than_dropping():
    a, _ = mast(
        FakeResponse(
            200, raw_text=ANSWER.replace("<TD>60567.24181284722</TD>", "<TD/>", 1)
        )
    )
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("250", WINDOW, POINT)


@pytest.mark.parametrize("exptime", ["-1.0", "0.0", "3600.5"])
def test_exposure_time_out_of_range_raises(exptime):
    a, _ = mast(
        FakeResponse(
            200, raw_text=ANSWER.replace("<TD>337.0</TD>", f"<TD>{exptime}</TD>", 1)
        )
    )
    with pytest.raises(ArchiveAPIError, match="exposure time"):
        a.find_exposures("250", WINDOW, POINT)


def test_start_time_that_is_not_finite_has_its_own_message():
    a, _ = mast(
        FakeResponse(
            200,
            raw_text=ANSWER.replace("<TD>60567.24181284722</TD>", "<TD>+InF</TD>", 1),
        )
    )
    with pytest.raises(ArchiveAPIError, match="start time is not a finite number"):
        a.find_exposures("250", WINDOW, POINT)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (
            'name="t_min" datatype="double" unit="d"',
            'name="t_min" datatype="double" unit="s"',
        ),
        (
            'name="t_exptime" datatype="double" unit="s"',
            'name="t_exptime" datatype="double" unit="d"',
        ),
    ],
)
def test_unexpected_time_unit_raises(old, new):
    # A time in days read as seconds could confirm a wrong time.
    assert ANSWER.count(old) == 1
    a, _ = mast(FakeResponse(200, raw_text=ANSWER.replace(old, new)))
    with pytest.raises(ArchiveAPIError, match="unit"):
        a.find_exposures("250", WINDOW, POINT)


def test_polygon_across_ra_zero_stays_in_one_piece():
    fp = polygon_footprint("x", "POLYGON 359.99 1.0 0.01 1.0 0.01 1.02 359.99 1.02")
    assert contains(fp, 0.0, 1.01, 0.0)
    assert not contains(fp, 180.0, 1.01, 0.0)


def test_packaged_registry_keeps_250_in_testing():
    c = Checker(registry=registry_for("250"), adapters={})
    r = c.check_observation("250", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.NOT_CHECKABLE, Reason.NOT_VALIDATED)


# ---------------------------------------------------------------- end to end, with 250 active


def checker(official):
    t = FakeTransport(official, repeat_last=True)
    adapters = {"mast_hst": MastHstAdapter(http=make_client(t))}
    return Checker(registry=all_active("250"), adapters=adapters), t


@pytest.mark.parametrize(
    ("time", "pos", "decision", "reason"),
    [
        (MID, (RA, DEC), Decision.PASS, Reason.MID_MATCH),
        # (EXPSTART + EXPEND) / 2, 0.47 s after start + EXPTIME / 2.
        (REPORTED, (RA, DEC), Decision.PASS, Reason.MID_MATCH),
        # The adapter covers only ACS/WFC and WFC3/UVIS, so it only confirms.
        (START, (RA, DEC), Decision.UNVERIFIED, Reason.INCONCLUSIVE),
        (MID, (RA + 1.0, DEC), Decision.UNVERIFIED, Reason.INCONCLUSIVE),
    ],
)
def test_official_answer_decides(time, pos, decision, reason):
    c, _ = checker([FakeResponse(200, raw_text=ANSWER)])
    r = c.check_observation("250", time, *pos, now=NOW)
    assert (r.decision, r.reason) == (decision, reason)


def test_bad_row_elsewhere_in_the_window_makes_it_unverified_never_rejected():
    # The query has no sky condition, so a bad row anywhere on the sky in the
    # same window spoils the whole answer (TODO.md). Here the first row, a
    # WFC3/UVIS prime exposure 0.2 degrees away, has an outline that is not a
    # polygon. The jfcpaoatq observation is then UNVERIFIED, never REJECT.
    assert PARALLEL.index("ifcpaoasq") < PARALLEL.index("<TD>POLYGON")
    bad = PARALLEL.replace("<TD>POLYGON", "<TD>CIRCLE", 1)
    c, _ = checker([FakeResponse(200, raw_text=bad)])
    r = c.check_observation("250", PARALLEL_MID, *PARALLEL_POS, now=NOW)
    assert r.decision == Decision.UNVERIFIED
    assert r.reason == Reason.API_ERROR


def test_observations_far_apart_in_one_window_share_one_query():
    # The query has no sky condition, so the planner need not split by sky
    # (max_region_deg = 360): one query serves both, 90 degrees apart.
    c, t = checker([FakeResponse(200, raw_text=PARALLEL)])
    ra, dec = PARALLEL_POS
    tracklets = [
        make_tracklet("250", [PARALLEL_MID], [ra], [dec], tracklet_id="near"),
        make_tracklet("250", [PARALLEL_MID], [ra + 90.0], [dec], tracklet_id="far"),
    ]
    res = c.check_batch(tracklets, now=NOW)
    assert len(t.requests) == 1 and res.n_archive_calls == 1
    near, far = (tr.observations[0] for tr in res.tracklets)
    assert near.decision == Decision.PASS
    assert far.decision == Decision.UNVERIFIED


def test_outage_is_unverified():
    c, _ = checker([FakeResponse(503)])
    r = c.check_observation("250", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)


# ---------------------------------------------------------------- calibration level 3


def test_a_single_exposure_at_level_3_confirms_a_published_observation():
    # (486958) 2014 MU69, published by the MPC. MAST gives this exposure level 3.
    c, _ = checker([FakeResponse(200, raw_text=LEVEL3)])
    r = c.check_observation(
        "250", "2016-10-24T06:24:02.880Z", MU69_RA, MU69_DEC, now=NOW
    )
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)
    assert r.match.exposure.exposure_id == "id5905buq"


def test_an_association_is_never_read_as_an_exposure():
    bad = LEVEL3.replace("id5905buq", "id5905010")
    a, _ = mast(FakeResponse(200, raw_text=bad))
    with pytest.raises(ArchiveAPIError, match="not a single exposure"):
        a.find_exposures("250", WINDOW, POINT)

"""mast_hst on answers recorded live from MAST's TAP service (2026-12-22).

The ACS/WFC exposures are two of visit jf560 (2024). Asteroid (327962) 2007 EJ151
is in the first one. The WFC3/UVIS exposures are five of visit idj554 (2018),
whose rows have one polygon each.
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

from archcheck import Checker, Decision, Reason
from archcheck.adapters.base import ArchiveAPIError, ResultTruncated, radec_box
from archcheck.adapters.mast_hst import (
    CALIBRATION_TARGETS,
    FIELD_REACH_DEG,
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
# Asteroid (327962) 2007 EJ151 in jf560redq, from JPL Horizons (observer: Hubble,
# @-48; astrometric) at EXPSTART + EXPTIME / 2 = 2024-09-14 05:51:01.130 UTC.
RA, DEC = 112.125867059, 26.104515196
START_MJD = 60567.24181284722  # t_min of jf560redq; EXPSTART is 60567.24181286
START = "2024-09-14T05:48:12.630"
MID = "2024-09-14T05:51:01.130"  # start + 337 s / 2
REPORTED = "2024-09-14T05:51:01.598"  # (EXPSTART + EXPEND) / 2, see the README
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


def test_query_is_bounded_in_time_sky_and_rows():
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
    assert f"s_dec BETWEEN {DEC - FIELD_REACH_DEG!r} AND {DEC + FIELD_REACH_DEG!r}" in q
    assert "calib_level = 2" in q and "obs_id NOT LIKE 'hst%'" in q
    assert (
        "target_name NOT IN ('BIAS', 'DARK', 'DARK-NM', 'DEUTERIUM', 'EARTH-CALIB',"
        " 'TUNGSTEN')" in q
    )
    assert "INTERSECTS" not in q  # MAST refuses it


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


# jfcpaoatq (ACS/WFC, 2025-06-22, a parallel to IC 1613), read from MAST on
# 2026-12-22: its s_ra, s_dec is the prime target, far from its own CCDs.
PARALLEL_CENTRE = (16.08538958333, 2.057905555556)
PARALLEL_REGION = (
    "POLYGON 16.246768535284527 2.0044327984149066 16.26368171034145"
    " 1.9509466534345439 16.23813613611415 1.940295768858743 16.221222248384397"
    " 1.993781654601757 16.246768535284527 2.0044327984149066 POLYGON"
    " 16.273523156978094 2.015700911484274 16.291350487639235 1.9618142630628777"
    " 16.264842299545833 1.9509945135378333 16.247014222428096 2.0048808768212503"
    " 16.273523156978094 2.015700911484274"
)


def test_search_box_reaches_a_parallel_whose_centre_is_off_its_ccds():
    # A position at any CCD corner of jfcpaoatq must find the exposure, so its
    # s_ra, s_dec must be inside the box around that position.
    ra0, dec0 = PARALLEL_CENTRE
    corners = []
    for part in split_polygons("jfcpaoatq", PARALLEL_REGION):
        corners += polygon_footprint("jfcpaoatq", part).vertices
    for ra, dec in corners:
        box = radec_box(
            SkyRegion(ra_deg=ra, dec_deg=dec, radius_deg=0.0), FIELD_REACH_DEG
        )
        assert box.dec_lo <= dec0 <= box.dec_hi
        assert any(lo <= ra0 <= hi for lo, hi in box.ra_ranges)
    # With the earlier reach of 0.1 degrees, the farthest corner missed it.
    ra, dec = max(corners, key=lambda c: abs(c[0] - ra0))
    old = radec_box(SkyRegion(ra_deg=ra, dec_deg=dec, radius_deg=0.0), 0.1)
    assert not any(lo <= ra0 <= hi for lo, hi in old.ra_ranges)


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


def test_outage_is_unverified():
    c, _ = checker([FakeResponse(503)])
    r = c.check_observation("250", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)

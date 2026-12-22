"""mast_hst on answers recorded live from MAST's TAP service (2026-12-20).

PROTOTYPE from HSTCheck. The exposures are the four ACS/WFC exposures of
the HSTCheck candidate CJHST10 (visit jffv42, program 17797).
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
from archcheck.adapters.base import ArchiveAPIError, ResultTruncated
from archcheck.adapters.mast_hst import FIELD_REACH_DEG, MastHstAdapter, _outline
from archcheck.footprint import contains as _contains
from archcheck.models import SkyRegion, TimeWindow

DIR = Path(__file__).parent / "cassettes" / "mast_hst"
ANSWER = (DIR / "tap_jffv42_162.413_10.931.xml").read_text()
EMPTY = (DIR / "tap_empty.xml").read_text()
WITHOUT_TOP = (DIR / "tap_without_top.xml").read_text()
BAD = (DIR / "tap_bad_column.xml").read_text()
# The first CJHST10 detection, as submitted to the MPC (jffv42k6q, F606W).
RA, DEC = 162.4132487, 10.9310847
START_MJD = 60731.495788622684  # t_min of jffv42k6q; EXPSTART is 60731.49578864
START = "2025-02-25T11:53:56.137"
MID = "2025-02-25T11:57:03.637"  # start + 375 s / 2
REPORTED = "2025-02-25T11:57:04.166"  # (EXPSTART + EXPEND) / 2, see the README
NOW = datetime(2026, 12, 20, tzinfo=UTC)
WINDOW = TimeWindow(start_mjd=START_MJD - 0.03, end_mjd=START_MJD + 0.03)
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)


def contains(fp, ra, dec, margin):
    return _contains(fp, ra, dec, margin)[0]


IDS = ["jffv42k6q", "jffv42k7q", "jffv42kaq", "jffv42kcq"]


def mast(*responses):
    t = FakeTransport(list(responses))
    return MastHstAdapter(http=make_client(t)), t


def test_parses_live_answer():
    a, _ = mast(FakeResponse(200, raw_text=ANSWER))
    exposures = a.find_exposures("250", WINDOW, POINT)
    assert [e.exposure_id for e in exposures] == IDS
    e = exposures[0]
    assert (e.time_native, e.time_format, e.time_scale, e.time_convention) == (
        "60731.495788622684",
        "mjd",
        "UTC",
        "START",
    )
    assert e.exptime_s == pytest.approx(375.0)
    assert e.coverage.kind == "area" and e.coverage.level == "field"
    assert e.extra["instrument"] == "ACS/WFC"
    t = exposure_times(e)
    assert (t.start_utc, t.mid_utc) == (START, MID)


def test_outline_covers_both_ccds_and_the_detections():
    a, _ = mast(FakeResponse(200, raw_text=ANSWER))
    fp = a.find_exposures("250", WINDOW, POINT)[0].coverage.footprint
    assert fp.kind == "polygon"
    # Corners of both CCD polygons of jffv42k6q.
    assert contains(fp, 162.41532606332444 + 1e-6, 10.986534759108984 - 1e-5, 0.0)
    assert contains(fp, 162.46143897694623 - 1e-5, 10.944677241345918, 0.0)
    assert contains(fp, RA, DEC, 0.0)
    assert not contains(fp, RA + 0.2, DEC, 0.0)


def test_query_is_bounded_in_time_sky_and_rows():
    a, t = mast(FakeResponse(200, raw_text=EMPTY))
    assert a.find_exposures("250", WINDOW, POINT) == []
    req = t.requests[0]
    assert req["url"] == "https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync"
    p = req["params"]
    assert (p["REQUEST"], p["LANG"], p["MAXREC"]) == (
        "doQuery",
        "ADQL",
        a.max_rows_per_query,
    )
    q = p["QUERY"]
    assert q.startswith(f"SELECT DISTINCT TOP {a.max_rows_per_query} ")
    sent = a.query_window(WINDOW)
    assert f"t_min BETWEEN {sent.start_mjd!r} AND {sent.end_mjd!r}" in q
    assert f"s_dec BETWEEN {DEC - FIELD_REACH_DEG!r} AND {DEC + FIELD_REACH_DEG!r}" in q
    assert "calib_level = 2" in q and "obs_id NOT LIKE 'hst%'" in q
    assert "INTERSECTS" not in q  # MAST refuses it


def test_mast_reports_overflow_without_top():
    # Recorded live: a query without TOP ends with QUERY_STATUS OVERFLOW,
    # even with only 4 rows. That is why the adapter always sends TOP.
    assert WITHOUT_TOP.count("<TR>") == 4
    assert 'value="OVERFLOW"' in WITHOUT_TOP
    a, _ = mast(FakeResponse(200, raw_text=WITHOUT_TOP))
    with pytest.raises(ResultTruncated):
        a.find_exposures("250", WINDOW, POINT)
    assert 'value="OVERFLOW"' not in ANSWER and 'value="OVERFLOW"' not in EMPTY


def test_answer_at_the_row_limit_is_truncated():
    a, _ = mast(FakeResponse(200, raw_text=ANSWER))
    a.max_rows_per_query = 4  # TOP 4 cuts silently, so 4 rows must mean "maybe more"
    with pytest.raises(ResultTruncated):
        a.find_exposures("250", WINDOW, POINT)


def test_bad_column_is_an_api_error():
    a, _ = mast(FakeResponse(400, raw_text=BAD))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("250", WINDOW, POINT)


def test_region_that_is_not_a_polygon_raises_rather_than_dropping():
    a, _ = mast(
        FakeResponse(200, raw_text=ANSWER.replace("<TD>POLYGON", "<TD>CIRCLE", 1))
    )
    with pytest.raises(ArchiveAPIError, match="region"):
        a.find_exposures("250", WINDOW, POINT)


def test_missing_time_raises_rather_than_dropping():
    a, _ = mast(
        FakeResponse(
            200, raw_text=ANSWER.replace("<TD>60731.495788622684</TD>", "<TD/>", 1)
        )
    )
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("250", WINDOW, POINT)


@pytest.mark.parametrize("exptime", ["-1.0", "3600.5"])
def test_exposure_time_out_of_range_raises(exptime):
    a, _ = mast(
        FakeResponse(
            200, raw_text=ANSWER.replace("<TD>375.0</TD>", f"<TD>{exptime}</TD>", 1)
        )
    )
    with pytest.raises(ArchiveAPIError, match="exposure time"):
        a.find_exposures("250", WINDOW, POINT)


def test_outline_across_ra_zero_stays_in_one_piece():
    fp = _outline("x", "POLYGON 359.99 1.0 0.01 1.0 0.01 1.02 359.99 1.02")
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
        # The time that HSTCheck submitted, 0.53 s after start + EXPTIME / 2.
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

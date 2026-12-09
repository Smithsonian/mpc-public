"""datalab_nsc on answers recorded live from Data Lab TAP (2026-12-09)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import FakeResponse, FakeTransport, make_client

from archcheck import Checker, Decision, Reason
from archcheck.adapters.base import ArchiveAPIError, ResultTruncated, SourceUnavailable
from archcheck.adapters.cadc_ssois import CadcSsoisAdapter
from archcheck.adapters.datalab_nsc import CCD_REACH_DEG, DatalabNscAdapter
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter
from archcheck.footprint import contains
from archcheck.models import SkyRegion, TimeWindow
from archcheck.registry import load_registry
from archcheck.timing import parse_utc

CASSETTES = Path(__file__).parent / "cassettes"
CSV = (CASSETTES / "datalab_nsc" / "tap_fixture_227.525_-27.026.csv").read_text()
BAD_COLUMN = (CASSETTES / "datalab_nsc" / "tap_bad_column.xml").read_text()
DB_DOWN = (CASSETTES / "datalab_nsc" / "sia_nsc_dr2_db_error.xml").read_text()
SSOIS_EMPTY = (CASSETTES / "cadc_ssois" / "fixed_empty_10.0_85.0.tsv").read_text()
RA, DEC = 227.5251615214173, -27.026013823449265
# CCD 26 of c4d_140428_080931_ooi_VR_v1: DATE-OBS 2014-04-28T08:07:52.434684, 40 s
START = "2014-04-28T08:07:52.434684"
MID = "2014-04-28T08:08:12.434684"
NOW = datetime(2026, 12, 9, tzinfo=UTC)
# The window the recording was made with (planner padding for a 1200 s exposure).
MID_MJD = parse_utc(MID)[1]
WINDOW = TimeWindow(start_mjd=MID_MJD - 1201 / 86400, end_mjd=MID_MJD + 1 / 86400)
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)


def nsc(*responses):
    t = FakeTransport(list(responses))
    return DatalabNscAdapter(http=make_client(t)), t


def ok():
    return FakeResponse(200, raw_text=CSV)


def test_parses_live_answer_with_ccd_corners_and_cutout_url():
    a, _ = nsc(ok())
    exps = a.find_exposures("W84", WINDOW, POINT)
    assert len(exps) == 9
    e = next(
        x
        for x in exps
        if (x.exposure_id, x.ccd) == ("c4d_140428_080931_ooi_VR_v1", "26")
    )
    assert (e.time_native, e.exptime_s, e.time_scale, e.time_convention) == (
        START,
        40.0,
        "UTC",
        "START",
    )
    assert e.extra["cutout_url"].startswith("https://datalab.noirlab.edu/svc/cutout?")
    assert e.footprint.kind == "polygon" and len(e.footprint.vertices) == 4


def test_only_ccds_whose_corners_contain_the_position_cover_it():
    a, _ = nsc(ok())
    covering = [
        (e.exposure_id, e.ccd)
        for e in a.find_exposures("W84", WINDOW, POINT)
        if contains(e.footprint, RA, DEC, 0.0)[0]
    ]
    # One CCD per exposure in the window covers the point.
    assert ("c4d_140428_080931_ooi_VR_v1", "26") in covering
    assert len({x for x, _ in covering}) == len(covering)


def test_query_is_bounded_in_time_sky_and_rows():
    a, t = nsc(ok())
    a.find_exposures("W84", WINDOW, POINT)
    req = t.requests[0]
    assert req["url"] == "https://datalab.noirlab.edu/tap/sync"
    p = req["params"]
    assert (p["LANG"], p["FORMAT"], p["MAXREC"]) == (
        "ADQL",
        "csv",
        a.max_rows_per_query,
    )
    q = p["QUERY"]
    assert f"mjd_obs BETWEEN {WINDOW.start_mjd!r} AND {WINDOW.end_mjd!r}" in q
    assert f"s_dec BETWEEN {DEC - CCD_REACH_DEG!r}" in q
    assert "s_ra BETWEEN" in q and "prodtype = 'image'" in q


def test_ra_wrap_uses_two_ranges():
    a, _ = nsc()
    q = a.build_query(WINDOW, SkyRegion(ra_deg=0.05, dec_deg=0.0, radius_deg=0.0))
    assert "(s_ra >= " in q and " OR s_ra <= " in q


def test_header_only_answer_is_empty_list():
    a, _ = nsc(FakeResponse(200, raw_text=CSV.splitlines()[0] + "\n"))
    assert a.find_exposures("W84", WINDOW, POINT) == []


def test_truncated_answer_raises():
    a, _ = nsc(ok())
    a.max_rows_per_query = 9  # type: ignore[misc]
    with pytest.raises(ResultTruncated):
        a.find_exposures("W84", WINDOW, POINT)


def test_live_query_error_is_api_error():
    # Recorded live: TAP answers HTTP 200 with a VOTable error, even for CSV.
    a, _ = nsc(FakeResponse(200, raw_text=BAD_COLUMN))
    with pytest.raises(ArchiveAPIError, match="does not exist"):
        a.find_exposures("W84", WINDOW, POINT)


def test_live_database_outage_is_source_unavailable():
    # Recorded live from Data Lab (SIA, same error format) on 2026-12-09.
    a, _ = nsc(FakeResponse(200, raw_text=DB_DOWN))
    with pytest.raises(SourceUnavailable):
        a.find_exposures("W84", WINDOW, POINT)


def test_missing_column_raises():
    body = CSV.replace("ra4,", "rax,", 1)
    a, _ = nsc(FakeResponse(200, raw_text=body))
    with pytest.raises(ArchiveAPIError, match="schema"):
        a.find_exposures("W84", WINDOW, POINT)


def test_row_with_missing_corner_raises_rather_than_dropping():
    header, first, *rest = CSV.splitlines()
    cells = first.split(",")
    cells[header.split(",").index("dec3")] = ""
    body = "\n".join([header, ",".join(cells), *rest]) + "\n"
    a, _ = nsc(FakeResponse(200, raw_text=body))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, POINT)


def test_garbage_raises():
    a, _ = nsc(FakeResponse(200, raw_text="<html>maintenance</html>"))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, POINT)


def test_wrong_obscode_refused():
    a, _ = nsc(ok())
    with pytest.raises(ValueError):
        a.find_exposures("G96", WINDOW, POINT)


# ---------------------------------------------------------------- end to end with the real registry


def checker(official, fallback, ssois=None):
    t_off = FakeTransport(official, repeat_last=True)
    t_fb = FakeTransport(fallback, repeat_last=True)
    t_ss = FakeTransport(
        ssois or [FakeResponse(200, raw_text=SSOIS_EMPTY)], repeat_last=True
    )
    adapters = {
        "noirlab_archive": NoirlabArchiveAdapter(http=make_client(t_off)),
        "datalab_nsc": DatalabNscAdapter(http=make_client(t_fb)),
        "cadc_ssois": CadcSsoisAdapter(http=make_client(t_ss)),
    }
    return Checker(registry=load_registry(), adapters=adapters), t_off, t_fb


def test_fallback_confirms_mid_time_while_official_down():
    c, _, _ = checker([FakeResponse(503)], [ok()])
    r = c.check_observation("W84", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason, r.decided_by) == (
        Decision.PASS,
        Reason.MID_MATCH,
        "datalab_nsc",
    )
    assert r.match.exposure.extra["cutout_url"]


def test_fallback_start_time_match_is_not_a_reject():
    c, _, _ = checker([FakeResponse(503)], [ok()])
    r = c.check_observation("W84", START, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)


def test_all_sources_down_is_unverified():
    c, _, _ = checker([FakeResponse(503)], [FakeResponse(503)], [FakeResponse(503)])
    r = c.check_observation("W84", MID, RA, DEC, now=NOW)
    assert r.decision is Decision.UNVERIFIED
    assert [a.outcome for a in r.attempts] == ["unavailable"] * 3


def test_fallback_not_called_when_official_answers(ok_empty):
    c, _, t_fb = checker([ok_empty], [ok()])
    r = c.check_observation("W84", MID, RA, DEC, now=NOW)
    assert r.reason is Reason.NO_EXPOSURE and t_fb.requests == []


def test_wide_group_is_split_into_fallback_queries():
    from archcheck import make_tracklet

    c, _, t_fb = checker([FakeResponse(503)], [ok()])
    trk = make_tracklet(
        "W84",
        [MID, MID, MID],
        [RA, RA + 1.0, RA + 2.0],
        [DEC, DEC, DEC],
        tracklet_id="w",
    )
    res = c.check_tracklet(trk, now=NOW)
    assert len(t_fb.requests) == 3  # 2 degrees exceeds the 1-degree region limit
    assert res.observations[0].decision is Decision.PASS

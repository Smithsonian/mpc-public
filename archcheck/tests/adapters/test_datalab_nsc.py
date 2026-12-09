"""NSC DR2 SIA fallback, on a real recorded response (see cassettes/datalab_nsc/README.md)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import FakeResponse, FakeTransport, make_client

from archcheck import Checker, Decision, Reason
from archcheck.adapters.base import ArchiveAPIError, SourceUnavailable
from archcheck.adapters.datalab_nsc import CCD_REACH_DEG, DatalabNscAdapter
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter
from archcheck.models import SkyRegion, TimeWindow
from archcheck.registry import load_registry
from archcheck.timing import parse_utc

XML_PATH = (
    Path(__file__).parent
    / "cassettes"
    / "datalab_nsc"
    / "sia_nsc_dr2_227.525_-27.026.xml"
)
XML = XML_PATH.read_text()
RA, DEC = 227.5251615214173, -27.026013823449265
# CCD 26 of c4d_140428_080931_ooi_VR_v1: DATE-OBS 2014-04-28T08:07:52.434684, 40 s
START = "2014-04-28T08:07:52.434684"
MID = "2014-04-28T08:08:12.434684"
NOW = datetime(2026, 12, 9, tzinfo=UTC)


def window_around(iso, days=0.5):
    mjd = parse_utc(iso)[1]
    return TimeWindow(start_mjd=mjd - days, end_mjd=mjd + days)


def nsc(*responses):
    t = FakeTransport(list(responses))
    return DatalabNscAdapter(http=make_client(t)), t


def test_parses_real_response_and_keeps_cutout_url():
    a, _ = nsc(FakeResponse(200, raw_text=XML))
    exps = a.find_exposures(
        "W84",
        window_around(MID, days=0.001),
        SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0),
    )
    assert [(e.exposure_id, e.ccd) for e in exps] == [
        ("c4d_140428_080931_ooi_VR_v1", "26")
    ]
    e = exps[0]
    assert (e.time_native, e.exptime_s, e.time_scale, e.time_convention) == (
        START,
        40.0,
        "UTC",
        "START",
    )
    assert e.extra["cutout_url"].startswith("https://datalab.noirlab.edu/svc/cutout?")
    assert e.footprint.kind == "polygon"


def test_query_is_bounded_box_with_maxrec():
    a, t = nsc(FakeResponse(200, raw_text=XML))
    a.find_exposures(
        "W84", window_around(MID), SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.01)
    )
    p = t.requests[0]["params"]
    assert t.requests[0]["url"] == "https://datalab.noirlab.edu/sia/nsc_dr2"
    assert p["INTERSECT"] == "OVERLAPS" and p["MAXREC"] == a.max_rows_per_query
    side = float(p["SIZE"].split(",")[0])
    # The service only searches CCDs whose centre is within SIZE/2 of POS, so
    # SIZE must reach past a CCD half-diagonal (0.167 deg), and stay small.
    assert 2 * 0.167 < side <= a.max_region_deg + 2 * CCD_REACH_DEG + 0.01


def test_window_returns_every_exposure_that_night():
    a, _ = nsc(FakeResponse(200, raw_text=XML))
    exps = a.find_exposures(
        "W84", window_around(MID), SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0)
    )
    assert len(exps) == 5


def test_rows_outside_window_dropped():
    a, _ = nsc(FakeResponse(200, raw_text=XML))
    exps = a.find_exposures(
        "W84",
        window_around("2010-01-01T00:00:00"),
        SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0),
    )
    assert exps == []


def test_query_status_error_raises():
    bad = XML.replace(
        'name="QUERY_STATUS" value="OK"', 'name="QUERY_STATUS" value="ERROR"'
    )
    a, _ = nsc(FakeResponse(200, raw_text=bad))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures(
            "W84", window_around(MID), SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0)
        )


def test_live_database_outage_is_source_unavailable():
    # Recorded live on 2026-12-09: QUERY_STATUS=ERROR "Cannot connect to database".
    down = (XML_PATH.parent / "sia_nsc_dr2_db_error.xml").read_text()
    a, _ = nsc(FakeResponse(200, raw_text=down))
    with pytest.raises(SourceUnavailable):
        a.find_exposures(
            "W84", window_around(MID), SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0)
        )


def test_garbage_raises():
    a, _ = nsc(FakeResponse(200, raw_text="<html>maintenance</html>"))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures(
            "W84", window_around(MID), SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0)
        )


def test_ccd_box_contains_the_position_it_was_found_for():
    from archcheck.footprint import contains

    a, _ = nsc(FakeResponse(200, raw_text=XML))
    for e in a.find_exposures(
        "W84",
        TimeWindow(start_mjd=50000, end_mjd=70000),
        SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0),
    ):
        assert contains(e.footprint, RA, DEC, 0.0)[0], e.exposure_id


# ---------------------------------------------------------------- end to end with the real registry


def checker(official, fallback):
    t_off = FakeTransport(official, repeat_last=True)
    t_fb = FakeTransport(fallback)
    adapters = {
        "noirlab_archive": NoirlabArchiveAdapter(http=make_client(t_off)),
        "datalab_nsc": DatalabNscAdapter(http=make_client(t_fb)),
    }
    return Checker(registry=load_registry(), adapters=adapters), t_off, t_fb


def test_fallback_confirms_mid_time_while_official_down():
    c, _, _ = checker([FakeResponse(503)], [FakeResponse(200, raw_text=XML)])
    r = c.check_observation("W84", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason, r.decided_by) == (
        Decision.PASS,
        Reason.MID_MATCH,
        "datalab_nsc",
    )
    assert r.match.exposure.extra["cutout_url"]


def test_fallback_start_time_match_is_not_a_reject():
    c, _, _ = checker([FakeResponse(503)], [FakeResponse(200, raw_text=XML)])
    r = c.check_observation("W84", START, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)


def test_fallback_down_too_is_unverified():
    c, _, _ = checker([FakeResponse(503)], [FakeResponse(503)] * 4)
    r = c.check_observation("W84", MID, RA, DEC, now=NOW)
    assert r.decision is Decision.UNVERIFIED
    assert [a.outcome for a in r.attempts] == ["unavailable", "unavailable"]


def test_fallback_not_called_when_official_answers(ok_empty):
    c, _, t_fb = checker([ok_empty], [FakeResponse(200, raw_text=XML)])
    r = c.check_observation("W84", MID, RA, DEC, now=NOW)
    assert r.reason is Reason.NO_EXPOSURE and t_fb.requests == []


def test_wide_group_is_split_into_small_fallback_queries():
    from archcheck import make_tracklet

    c, _, t_fb = checker([FakeResponse(503)], [FakeResponse(200, raw_text=XML)] * 3)
    trk = make_tracklet(
        "W84",
        [MID, MID, MID],
        [RA, RA + 1.0, RA + 2.0],
        [DEC, DEC, DEC],
        tracklet_id="w",
    )
    res = c.check_tracklet(trk, now=NOW)
    assert len(t_fb.requests) == 3
    assert res.observations[0].decision is Decision.PASS

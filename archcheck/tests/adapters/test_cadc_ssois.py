"""cadc_ssois on answers recorded live from CADC SSOIS (2026-12-09)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import FakeResponse, FakeTransport, all_active, make_client

from archcheck import Checker, Decision, Reason
from archcheck.adapters.base import ArchiveAPIError
from archcheck.adapters.cadc_ssois import CadcSsoisAdapter
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import parse_utc
from archcheck.verdicts import covers

DIR = Path(__file__).parent / "cassettes" / "cadc_ssois"
TSV = (DIR / "fixed_227.525_-27.026.tsv").read_text()
EMPTY = (DIR / "fixed_empty_10.0_85.0.tsv").read_text()
RA, DEC = 227.5251615214173, -27.026013823449265
MID = "2014-04-28T08:08:12.434684"  # raw c4d_140428_080931_ori, 40 s
NOW = datetime(2026, 12, 9, tzinfo=UTC)
MID_MJD = parse_utc(MID)
WINDOW = TimeWindow(start_mjd=MID_MJD - 1201 / 86400, end_mjd=MID_MJD + 1 / 86400)
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)


def ssois(*responses):
    t = FakeTransport(list(responses))
    return CadcSsoisAdapter(http=make_client(t)), t


def test_parses_live_answer_and_applies_window():
    a, _ = ssois(FakeResponse(200, raw_text=TSV))
    exps = a.find_exposures("W84", WINDOW, POINT)
    # 431 DECam images at this position over all dates; three exposures (raw
    # plus processed products) start in the window.
    assert {e.exposure_id[:17] for e in exps} == {
        "c4d_140428_075947",
        "c4d_140428_080440",
        "c4d_140428_080931",
    }
    raw = next(e for e in exps if e.exposure_id == "c4d_140428_080931_ori")
    assert (raw.time_native, raw.time_scale, raw.time_convention, raw.exptime_s) == (
        "2014-04-28T08:08:12",  # mid-time, truncated to whole seconds
        "UTC",
        "MID",
        40.0,
    )
    assert raw.extra["md5sum"] == "782fe4d679d87d50590ea5cc1fcb4148"
    assert raw.extra["datalink"].startswith("https://astroarchive.noirlab.edu/")


def test_coverage_is_the_queried_point():
    a, _ = ssois(FakeResponse(200, raw_text=TSV))
    e = a.find_exposures("W84", WINDOW, POINT)[0]
    assert (e.coverage.kind, e.coverage.position) == ("point", (RA, DEC))
    assert e.detection is None
    assert covers(e.coverage, RA, DEC, 10 / 3600)[0]
    assert not covers(e.coverage, RA, DEC + 20 / 3600, 10 / 3600)[0]


def test_request_names_position_and_instrument():
    a, t = ssois(FakeResponse(200, raw_text=EMPTY))
    a.find_exposures("W84", WINDOW, POINT)
    req = t.requests[0]
    assert req["url"].endswith("/cadcbin/ssos/fixedssos.pl")
    assert req["params"] == {"pos": f"{RA!r},{DEC!r}", "telinst": "CTIO-4m/DECam"}


def test_other_instrument_row_raises_rather_than_dropping():
    # The header does not contain this text, so only the first row changes.
    body = TSV.replace("CTIO-4m/DECam", "WISE", 2)
    a, _ = ssois(FakeResponse(200, raw_text=body))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, POINT)


def test_short_row_raises():
    a, _ = ssois(
        FakeResponse(200, raw_text=EMPTY + "c4d_x.fits.fz\t2014-04-28 08:08:12\n")
    )
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, POINT)


# ---------------------------------------------------------------- end to end, NSC not loaded


def checker(ssois_responses):
    t_off = FakeTransport([FakeResponse(503)], repeat_last=True)
    t_ss = FakeTransport(ssois_responses, repeat_last=True)
    adapters = {
        "noirlab_archive": NoirlabArchiveAdapter(http=make_client(t_off)),
        "cadc_ssois": CadcSsoisAdapter(http=make_client(t_ss)),
    }
    return Checker(registry=all_active("W84"), adapters=adapters), t_ss


def test_ssois_confirms_mid_time_while_official_down():
    c, _ = checker([FakeResponse(200, raw_text=TSV)])
    r = c.check_observation("W84", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason, r.decided_by) == (
        Decision.PASS,
        Reason.MID_MATCH,
        "cadc_ssois",
    )
    assert r.match.offset_from_mid_s == pytest.approx(0.434684, abs=1e-3)


def test_a_time_without_seconds_cannot_confirm():
    # Review of #122 (PerezHz): astropy would read 08:08 as 08:08:00, and a
    # report 12 s from the true mid-time would pass.
    body = TSV.replace("2014-04-28 08:08:12", "2014-04-28 08:08", 1)
    assert body != TSV
    c, _ = checker([FakeResponse(200, raw_text=body)])
    r = c.check_observation("W84", "2014-04-28T08:08:00.5", RA, DEC, now=NOW)
    assert r.decision is Decision.UNVERIFIED
    assert r.attempts[-1].outcome == "api_error"


def test_ssois_miss_is_not_a_reject():
    c, _ = checker([FakeResponse(200, raw_text=EMPTY)])
    r = c.check_observation("W84", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)


def test_tracklet_positions_get_one_query_each():
    from archcheck import make_tracklet

    c, t_ss = checker([FakeResponse(200, raw_text=TSV)])
    trk = make_tracklet("W84", [MID, MID], [RA, RA + 0.01], [DEC, DEC], tracklet_id="t")
    c.check_tracklet(trk, now=NOW)
    assert len(t_ss.requests) == 2  # 36 arcsec apart: beyond one point's margin


def test_nearby_positions_still_get_their_own_query():
    # 5 arcsec apart is inside the 10 arcsec edge margin. Each position is still
    # asked on its own, so SSOIS never confirms a position it was not asked about.
    from archcheck import make_tracklet

    c, t_ss = checker([FakeResponse(200, raw_text=TSV)])
    trk = make_tracklet(
        "W84", [MID, MID], [RA, RA + 5 / 3600], [DEC, DEC], tracklet_id="t"
    )
    c.check_tracklet(trk, now=NOW)
    assert len(t_ss.requests) == 2


def test_answer_for_a_position_is_reused_for_another_night():
    # SSOIS ignores dates, so a second night at the same position needs no request.
    a, t = ssois(FakeResponse(200, raw_text=TSV))
    first = a.find_exposures("W84", WINDOW, POINT)
    next_night = TimeWindow(start_mjd=WINDOW.start_mjd + 1, end_mjd=WINDOW.end_mjd + 1)
    a.find_exposures("W84", next_night, POINT)
    again = a.find_exposures("W84", WINDOW, POINT)
    assert len(t.requests) == 1 and again == first


def test_an_answer_with_a_bad_row_is_not_kept():
    # Review of #122 (PerezHz): the rows are checked after the answer is
    # cached, so a bad answer was reused for an hour.
    bad = TSV.replace("CTIO-4m/DECam", "WISE", 1)
    a, t = ssois(FakeResponse(200, raw_text=bad), FakeResponse(200, raw_text=TSV))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, POINT)
    assert a.find_exposures("W84", WINDOW, POINT)
    assert len(t.requests) == 2


def test_cached_answer_expires_and_errors_are_not_kept():
    from archcheck.adapters.cadc_ssois import CACHE_SECONDS

    now = [0.0]
    t = FakeTransport([FakeResponse(200, raw_text=""), FakeResponse(200, raw_text=TSV)])
    a = CadcSsoisAdapter(http=make_client(t))
    a.http.clock = lambda: now[0]
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, POINT)  # an empty body is an error
    assert a.find_exposures("W84", WINDOW, POINT)  # so the next call asks again
    now[0] = CACHE_SECONDS + 1
    t.queue.append(FakeResponse(200, raw_text=EMPTY))
    assert a.find_exposures("W84", WINDOW, POINT) == []  # expired: asked again
    assert len(t.requests) == 3


def test_times_are_cut_to_whole_seconds():
    a, _ = ssois(FakeResponse(200, raw_text=TSV))
    exps = a.find_exposures("W84", WINDOW, POINT)
    assert {e.time_resolution_s for e in exps} == {1.0}
    assert {e.coverage.level for e in exps} == {"field"}


def test_a_time_off_by_more_than_the_tolerance_is_not_confirmed():
    # The true mid-time is 08:08:12.434684, and SSOIS gives 08:08:12. A time
    # of 08:08:11.100 is 1.33 s from the true mid-time, so it must not pass.
    # It is only 0.9 s from the time SSOIS gives (found in review).
    c, _ = checker([FakeResponse(200, raw_text=TSV)])
    r = c.check_observation("W84", "2014-04-28T08:08:11.100", RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)

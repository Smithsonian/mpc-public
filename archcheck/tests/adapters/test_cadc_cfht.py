"""cadc_cfht on answers recorded live from CADC TAP (2026-12-09)."""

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
from archcheck.adapters.base import ArchiveAPIError
from archcheck.adapters.cadc_cfht import CadcCfhtAdapter
from archcheck.adapters.cadc_ssois import TELINST
from archcheck.models import SkyRegion, TimeWindow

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
    assert f"time_bounds_lower BETWEEN {sent.start_mjd!r} AND {sent.end_mjd!r}" in q
    assert f"CIRCLE('ICRS', {RA!r}, {DEC!r}, " in q
    assert "p.calibrationLevel = 1" in q and "o.type = 'OBJECT'" in q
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
    assert [s.adapter for s in all_active("T14").source] == ["cadc_cfht"]
    c, _ = checker([FakeResponse(503)])
    r = c.check_observation("T14", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)
    assert [a.outcome for a in r.attempts] == ["unavailable"]


def test_t14_is_registered_as_covering_every_telescope():
    (entry,) = all_active("T14").source
    assert entry.covers_all_telescopes is True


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

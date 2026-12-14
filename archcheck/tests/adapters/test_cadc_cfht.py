"""cadc_cfht on answers recorded live from CADC TAP (2026-12-09)."""

from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

import pytest
from conftest import (
    FakeResponse,
    FakeTransport,
    exposure_times,
    make_client,
    registry_for,
)

from archcheck import Checker, Decision, Reason
from archcheck.adapters.base import ArchiveAPIError
from archcheck.adapters.cadc_cfht import CadcCfhtAdapter
from archcheck.adapters.cadc_ssois import CadcSsoisAdapter
from archcheck.models import SkyRegion, TimeWindow
from archcheck.registry import load_registry

DIR = Path(__file__).parent / "cassettes" / "cadc_cfht"
ANSWER = (DIR / "tap_1605920_150.121_2.206.xml").read_text()
EMPTY = (DIR / "tap_empty.xml").read_text()
BAD = (DIR / "tap_bad_column.txt").read_text()
SSOIS = (
    Path(__file__).parent
    / "cassettes"
    / "cadc_ssois"
    / "fixed_568_150.121_2.206_excerpt.tsv"
).read_text()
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
    (e,) = a.find_exposures("568", WINDOW, POINT)
    assert e.exposure_id == "1605920o"
    assert (e.time_native, e.time_format, e.time_scale, e.time_convention) == (
        "56309.54866",
        "mjd",
        "UTC",
        "START",
    )
    assert e.exptime_s == pytest.approx(120.115)
    assert e.footprint.kind == "polygon" and len(e.footprint.vertices) == 4
    assert e.extra == {
        "observation_id": "1605920",
        "data_release": "2014-08-31T00:00:00.000",
        "proposal_id": "13AD99",
    }
    t = exposure_times(e)
    assert (t.start_utc, t.mid_utc) == (START, MID)


def test_query_is_bounded_in_time_sky_and_rows():
    a, t = cfht(FakeResponse(200, raw_text=EMPTY))
    a.find_exposures("568", WINDOW, POINT)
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
    assert "p.calibrationLevel = 1" in q and "o.intent = 'science'" in q


def test_bad_outline_raises_rather_than_dropping():
    a, _ = cfht(
        FakeResponse(200, raw_text=ANSWER.replace("<TD>polygon", "<TD>circle", 1))
    )
    with pytest.raises(ArchiveAPIError, match="outline"):
        a.find_exposures("568", WINDOW, POINT)


def test_missing_time_raises_rather_than_dropping():
    a, _ = cfht(
        FakeResponse(200, raw_text=ANSWER.replace("<TD>56309.54866</TD>", "<TD/>", 1))
    )
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("568", WINDOW, POINT)


def test_packaged_registry_keeps_568_in_testing():
    # Not checkable until the times are checked against raw headers.
    c = Checker(registry=registry_for("568"), adapters={})
    r = c.check_observation("568", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.NOT_CHECKABLE, Reason.NOT_VALIDATED)


# ---------------------------------------------------------------- end to end, with 568 active


def active_registry(tmp_path):
    text = resources.files("archcheck.registry").joinpath("obscodes.toml").read_text()
    text = text.replace(
        'status             = "testing"', 'status             = "active"'
    )
    path = tmp_path / "obscodes.toml"
    path.write_text(text)
    return load_registry(path)


def checker(tmp_path, official, ssois=None):
    t_off = FakeTransport(official, repeat_last=True)
    t_ss = FakeTransport(ssois or [FakeResponse(200, raw_text=SSOIS)], repeat_last=True)
    adapters = {
        "cadc_cfht": CadcCfhtAdapter(http=make_client(t_off)),
        "cadc_ssois": CadcSsoisAdapter(http=make_client(t_ss)),
    }
    registry = registry_for("568", active_registry(tmp_path))
    return Checker(registry=registry, adapters=adapters), t_ss


@pytest.mark.parametrize(
    ("time", "pos", "decision", "reason"),
    [
        (MID, (RA, DEC), Decision.PASS, Reason.MID_MATCH),
        # 568 is a shared site (Maunakea): another telescope may have taken
        # the observation, so CFHT can only confirm (README rule 2).
        (START, (RA, DEC), Decision.UNVERIFIED, Reason.INCONCLUSIVE),
        (MID, (RA + 3.0, DEC), Decision.UNVERIFIED, Reason.INCONCLUSIVE),
    ],
)
def test_official_answer_decides(tmp_path, time, pos, decision, reason):
    c, t_ss = checker(tmp_path, [FakeResponse(200, raw_text=ANSWER)])
    r = c.check_observation("568", time, *pos, now=NOW)
    assert (r.decision, r.reason) == (decision, reason)
    assert t_ss.requests == []  # fallback not consulted


def test_ssois_cannot_confirm_cadc_mid_time_while_cadc_tap_down(tmp_path):
    # Found live: SSOIS gives 13:11:03 (truncated) for 1605920o, CADC's start +
    # exptime/2 gives 13:11:04.28. The 1.3 s difference exceeds the 1 s
    # tolerance, so the fallback cannot confirm: UNVERIFIED, never REJECT.
    c, _ = checker(tmp_path, [FakeResponse(503)])
    r = c.check_observation("568", MID, RA, DEC, now=NOW)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)
    assert [a.outcome for a in r.attempts] == ["unavailable", "answered"]


def test_ssois_confirms_a_time_agreeing_with_its_own(tmp_path):
    c, _ = checker(tmp_path, [FakeResponse(503)])
    r = c.check_observation("568", "2013-01-17T13:11:03.5", RA, DEC, now=NOW)
    assert (r.decision, r.reason, r.decided_by) == (
        Decision.PASS,
        Reason.MID_MATCH,
        "cadc_ssois",
    )

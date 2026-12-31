"""irsa_ztf and fink_ztf (ZTF, I41) on answers recorded live on 2026-12-29."""

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from conftest import FakeResponse, FakeTransport, all_active, make_client

from archcheck import Checker, Decision, Reason
from archcheck.adapters.base import ArchiveAPIError
from archcheck.adapters.fink_ztf import FinkZtfAdapter
from archcheck.adapters.irsa_ztf import IrsaZtfAdapter
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import parse_utc

DIR = Path(__file__).parent / "cassettes"
SCI = (DIR / "irsa_ztf" / "sci_150.1_2.2.csv").read_text()
NONE = (DIR / "irsa_ztf" / "sci_empty.csv").read_text()
CONE = (DIR / "fink_ztf" / "cone_51.2995_19.1795.json").read_text()
NO_ALERT = (DIR / "fink_ztf" / "cone_empty.json").read_text()
NOW = datetime(2026, 12, 29, tzinfo=UTC)
RA, DEC = 150.1, 2.2
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)
START = parse_utc("2020-01-07T11:02:17.273")
WINDOW = TimeWindow(start_mjd=START - 0.01, end_mjd=START + 0.01)


def check(time, ra, dec, irsa=None, fink=None):
    """Check one I41 observation. ``irsa`` and ``fink`` are responses or exceptions."""
    irsa_t = FakeTransport([irsa] if irsa else [], repeat_last=True)
    fink_t = FakeTransport([fink] if fink else [], repeat_last=True)
    checker = Checker(
        registry=all_active("I41"),
        adapters={
            "irsa_ztf": IrsaZtfAdapter(http=make_client(irsa_t)),
            "fink_ztf": FinkZtfAdapter(http=make_client(fink_t)),
        },
    )
    return checker.check_observation("I41", time, ra, dec, now=NOW), irsa_t, fink_t


def test_irsa_row_is_one_quadrant_with_start_time():
    a = IrsaZtfAdapter(
        http=make_client(FakeTransport([FakeResponse(200, raw_text=SCI)]))
    )
    exps = a.find_exposures("I41", WINDOW, POINT)
    e = next(e for e in exps if e.ccd == "c03q2")
    assert (e.exposure_id, e.time_native, e.time_convention, e.exptime_s) == (
        "110145991",
        "2020-01-07T11:02:17.273",
        "START",
        30.0,
    )
    assert e.coverage.level == "detector"


def test_irsa_query_is_bounded_in_time_and_place():
    t = FakeTransport([FakeResponse(200, raw_text=NONE)])
    IrsaZtfAdapter(http=make_client(t)).find_exposures("I41", WINDOW, POINT)
    p = t.requests[0]["params"]
    assert p["POS"] == "150.1,2.2"
    assert float(p["SIZE"]) > 0
    lo, hi = (float(x.split("=")[1]) for x in p["WHERE"].split(" AND "))
    assert lo < WINDOW.start_mjd + 2400000.5 < WINDOW.end_mjd + 2400000.5 < hi


@pytest.mark.parametrize(
    ("time", "decision", "reason"),
    [
        ("2020-01-07T11:02:32.273Z", Decision.PASS, Reason.MID_MATCH),
        # The middle from obsjd, which is 0.27 s earlier.
        ("2020-01-07T11:02:32.002Z", Decision.PASS, Reason.MID_MATCH),
        # The middle from SHUTOPEN and SHUTCLSD in the image header.
        ("2020-01-07T11:02:32.746Z", Decision.PASS, Reason.MID_MATCH),
        # The error in many older ZTF reports: the start, not the middle.
        ("2020-01-07T11:02:17.273Z", Decision.REJECT, Reason.START_TIME),
        ("2020-01-07T11:02:17.002Z", Decision.REJECT, Reason.START_TIME),
    ],
)
def test_reported_time_against_irsa(time, decision, reason):
    r, _, fink = check(time, RA, DEC, irsa=FakeResponse(200, raw_text=SCI))
    assert (r.decision, r.reason) == (decision, reason)
    assert fink.requests == []


def test_no_exposure_rejects_old_dates_but_not_recent_ones():
    none = FakeResponse(200, raw_text=NONE)
    r, *_ = check("2020-01-08T11:02:32Z", RA, DEC, irsa=none)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.NO_EXPOSURE)
    r, *_ = check("2026-02-08T11:02:32Z", RA, DEC, irsa=none)
    assert r.decision is Decision.UNVERIFIED


def test_fink_confirms_and_rejects_only_a_start_time():
    ra, dec = 51.2995068, 19.179544
    hit = FakeResponse(200, raw_text=CONE)
    mid = "2026-12-24T08:57:30.0Z"  # the alert's jd is 08:57:15.0
    r, irsa, _ = check(mid, ra, dec, fink=hit)
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)
    assert irsa.requests == []  # IRSA has not released this night
    # A start time is the one thing that it can reject.
    r, *_ = check("2026-12-24T08:57:15.0Z", ra, dec, fink=hit)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.START_TIME)
    # Another wrong time is not rejected.
    r, *_ = check("2026-12-24T08:57:50.0Z", ra, dec, fink=hit)
    assert r.decision is Decision.UNVERIFIED
    r, *_ = check(mid, ra, dec, fink=FakeResponse(200, raw_text=NO_ALERT))
    assert r.decision is Decision.UNVERIFIED


def test_fink_always_sends_a_date_range():
    # Without one, the search misses detections and gives no warning.
    t = FakeTransport([FakeResponse(200, raw_text=NO_ALERT)])
    FinkZtfAdapter(http=make_client(t)).find_exposures("I41", WINDOW, POINT)
    body = t.requests[0]["json"]
    assert float(body["startdate"]) < float(body["stopdate"])


def test_fink_detection_id_gives_irsa_exposure_id():
    a = FinkZtfAdapter(
        http=make_client(FakeTransport([FakeResponse(200, raw_text=CONE)]))
    )
    t = parse_utc("2026-12-24T08:57:15")
    (e,) = a.find_exposures(
        "I41", TimeWindow(start_mjd=t - 0.01, end_mjd=t + 0.01), POINT
    )
    assert e.exposure_id == "364437309"
    assert e.extra["candid"] == "3644373094315015003"


@pytest.mark.parametrize(
    "change",
    [
        ("2020-01-07 11:02:17.273+00", "2020-01-07"),
        (",30.000,", ",,"),
        (",object,", ",dark,"),
        ("2.535993020000", ""),
    ],
)
def test_irsa_row_that_cannot_be_used_is_an_error(change):
    body = SCI.replace(*change)
    assert body != SCI
    a = IrsaZtfAdapter(
        http=make_client(FakeTransport([FakeResponse(200, raw_text=body)]))
    )
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("I41", WINDOW, POINT)


def test_registry_dates_leave_no_gap():
    reg = all_active("I41")
    first = {
        d: reg.sources_for("I41", date.fromisoformat(d))[0]
        for d in ("2018-04-01", "2021-08-31", "2021-09-01", "2026-10-31", "2026-11-01")
    }
    assert [s.adapter for s in first.values()] == ["irsa_ztf"] * 4 + ["fink_ztf"]
    assert [s.covers_all_telescopes for s in first.values()] == [True] * 2 + [False] * 3


def test_start_time_is_rejected_when_irsa_can_only_confirm():
    # The recorded answer, moved to 2022.
    later = FakeResponse(200, raw_text=SCI.replace("2020-01-07", "2022-01-07"))
    r, *_ = check("2022-01-07T11:02:17.273Z", RA, DEC, irsa=later)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.START_TIME)
    assert "110145991" in r.hint and "middle" in r.hint
    r, *_ = check("2022-01-07T11:02:50Z", RA, DEC, irsa=later)
    assert r.decision is Decision.UNVERIFIED


def test_fink_as_fallback_never_rejects_a_start_time():
    ra, dec = 51.2995068, 19.179544
    # The recorded alert, moved to 2025-12-24, when IRSA is the official source.
    old = FakeResponse(200, raw_text=CONE.replace("2461398.87", "2461033.87"))
    down = FakeResponse(503, raw_text="busy")
    r, _, fink = check("2025-12-24T08:57:15Z", ra, dec, irsa=down, fink=old)
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.SOURCE_DOWN)
    assert fink.requests

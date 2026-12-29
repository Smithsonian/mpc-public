"""rubin_dp2 on recorded answers.

DP2 rows may only be seen by Rubin data-rights holders, so no real DP2 row is
kept in this repository. The cassettes here are:

* live answers that contain no DP2 data (an empty result, a 400 error, a 401
  page), and
* one synthetic answer: the column definitions are copied from a live answer,
  the two rows are invented (visit numbers dated 2099).

Tests on real DP2 rows read a private cassette folder outside the repository
and are skipped when it is missing (see ``test_private_cassette_parses``).
"""

from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

import pytest
from astropy import units as u
from astropy.time import Time
from conftest import (
    FakeResponse,
    FakeTransport,
    exposure_times,
    make_client,
    registry_for,
)

from archcheck import Checker, Decision, Reason, make_tracklet
from archcheck.adapters.base import ArchiveAPIError, CredentialError, ResultTruncated
from archcheck.adapters.rubin_dp2 import TAP_URL, RubinDp2Adapter
from archcheck.models import SkyRegion, TimeWindow
from archcheck.registry import load_registry

DIR = Path(__file__).parent / "cassettes" / "rubin_dp2"
SYNTH = (DIR / "visitdetector_synthetic_two_detectors.xml").read_text()
EMPTY = (DIR / "visitdetector_empty_10.0_80.0.xml").read_text()
NO_TOKEN = (DIR / "no_token_401.html").read_text()
PRIVATE = Path("~/.config/archcheck/private-cassettes/rubin_dp2").expanduser()

START_TAI = 60900.1  # synthetic visit 2099010100001
START_UTC = Time(START_TAI, format="mjd", scale="tai").utc
MID_UTC = (START_UTC + 15.0 * u.s).isot
WINDOW = TimeWindow(start_mjd=START_UTC.mjd - 0.01, end_mjd=START_UTC.mjd + 0.01)
POINT = SkyRegion(ra_deg=180.0, dec_deg=-30.0, radius_deg=0.0)
NOW = datetime(2026, 12, 9, tzinfo=UTC)
TOKEN = "test-token"  # not a secret: a value for the fake transport


def dp2(*responses, credential=TOKEN):
    t = FakeTransport(list(responses))
    return RubinDp2Adapter(http=make_client(t), credential=credential), t


def test_parses_rows_and_keeps_native_tai_start():
    a, _ = dp2(FakeResponse(200, raw_text=SYNTH))
    exps = a.find_exposures("X05", WINDOW, POINT)
    assert [(e.exposure_id, e.ccd) for e in exps] == [
        ("2099010100001", "10"),
        ("2099010100001", "11"),
    ]
    e = exps[0]
    assert (e.time_native, e.time_format, e.time_scale, e.time_convention) == (
        "60900.1",
        "mjd",
        "TAI",
        "START",
    )
    assert e.exptime_s == 30.0
    fp = e.coverage.footprint
    assert fp.kind == "polygon" and len(fp.vertices) == 4
    assert e.coverage.level == "detector"
    assert exposure_times(e).mid_utc == MID_UTC  # TAI to UTC happens in timing.py


def test_token_is_sent_as_bearer_to_the_rubin_host_only():
    a, t = dp2(FakeResponse(200, raw_text=EMPTY))
    a.find_exposures("X05", WINDOW, POINT)
    (req,) = t.requests
    assert req["url"] == TAP_URL
    assert req["url"].startswith("https://data.lsst.cloud/")
    assert req["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_query_is_bounded_and_the_window_is_sent_as_it_is():
    # The window is not converted to TAI. The base class ends it late enough
    # for a TAI column, and then applies the planned window in UTC.
    a, t = dp2(FakeResponse(200, raw_text=EMPTY))
    a.find_exposures("X05", WINDOW, POINT)
    p = t.requests[0]["params"]
    assert p["MAXREC"] == a.max_rows_per_query
    q = p["QUERY"]
    sent = a.query_window(WINDOW)
    assert f"obsStartMJD BETWEEN {sent.start_mjd!r} AND {sent.end_mjd!r}" in q
    assert "dec BETWEEN -30.2 AND -29.8" in q
    assert "ra BETWEEN" in q


def test_query_wraps_at_ra_zero():
    a, _ = dp2()
    q = a.build_query(WINDOW, SkyRegion(ra_deg=0.05, dec_deg=-30.0, radius_deg=0.0))
    assert "(ra BETWEEN " in q and " OR ra BETWEEN 0.0 AND " in q


def test_live_401_is_credential_error():
    a, _ = dp2(FakeResponse(401, raw_text=NO_TOKEN))
    with pytest.raises(CredentialError):
        a.find_exposures("X05", WINDOW, POINT)


def test_no_token_configured_raises_before_any_request(monkeypatch, tmp_path):
    monkeypatch.delenv("ARCHCHECK_RUBIN_TOKEN", raising=False)
    monkeypatch.setenv("ARCHCHECK_CREDENTIALS", str(tmp_path / "none.toml"))
    a, t = dp2(FakeResponse(200, raw_text=EMPTY), credential=None)
    with pytest.raises(CredentialError):
        a.find_exposures("X05", WINDOW, POINT)
    assert t.requests == []


def test_error_status_in_a_200_answer_raises():
    text = EMPTY.replace(
        'name="QUERY_STATUS" value="OK" />',
        'name="QUERY_STATUS" value="ERROR">boom</INFO>',
    )
    a, _ = dp2(FakeResponse(200, raw_text=text))
    with pytest.raises(ArchiveAPIError, match="boom"):
        a.find_exposures("X05", WINDOW, POINT)


def test_overflow_status_is_truncation():
    text = SYNTH.replace('value="OK" />', 'value="OVERFLOW" />', 1)
    a, _ = dp2(FakeResponse(200, raw_text=text))
    with pytest.raises(ResultTruncated):
        a.find_exposures("X05", WINDOW, POINT)


def test_empty_corner_raises_rather_than_dropping():
    first_corner = SYNTH.split("<TD>")[7].split("</TD>")[0]
    a, _ = dp2(
        FakeResponse(
            200, raw_text=SYNTH.replace(f"<TD>{first_corner}</TD>", "<TD></TD>", 1)
        )
    )
    with pytest.raises(ArchiveAPIError, match="missing"):
        a.find_exposures("X05", WINDOW, POINT)


# ---------------------------------------------------------------- the registry


def test_x05_without_an_obs_sub_id_is_not_sent_to_dp2():
    r = Checker(registry=registry_for("X05"), adapters={}).check_observation(
        "X05", MID_UTC, 180.0, -30.0, now=NOW
    )
    assert (r.decision, r.reason) == (Decision.NOT_CHECKABLE, Reason.UNSUPPORTED_ID)


def dp2_registry(tmp_path):
    """The packaged registry with rubin_dp2 set to active (it ships as testing)."""
    text = resources.files("archcheck.registry").joinpath("obscodes.toml").read_text()
    anchor = 'adapter            = "rubin_dp2"'
    block = text[text.index(anchor) :].replace(
        'status             = "testing"', 'status             = "active"', 1
    )
    path = tmp_path / "obscodes.toml"
    path.write_text(text[: text.index(anchor)] + block)
    return load_registry(path)


DP2_ID = "LSST-pDP2-DS-1"  # placeholder form, see obscodes.toml


@pytest.mark.parametrize(
    ("sub_id", "time", "pos", "decision", "reason"),
    [
        (DP2_ID, MID_UTC, (180.0, -30.0), Decision.PASS, Reason.MID_MATCH),
        (DP2_ID, START_UTC.isot, (180.0, -30.0), Decision.REJECT, Reason.START_TIME),
        (DP2_ID, MID_UTC, (183.0, -30.0), Decision.REJECT, Reason.NO_EXPOSURE),
        ("", MID_UTC, (180.0, -30.0), Decision.NOT_CHECKABLE, Reason.UNSUPPORTED_ID),
    ],
)
def test_dp2_when_active(tmp_path, sub_id, time, pos, decision, reason):
    t = FakeTransport([FakeResponse(200, raw_text=SYNTH)], repeat_last=True)
    adapters = {"rubin_dp2": RubinDp2Adapter(http=make_client(t), credential=TOKEN)}
    c = Checker(registry=registry_for("X05", dp2_registry(tmp_path)), adapters=adapters)
    trk = make_tracklet(
        "X05", [time], [pos[0]], [pos[1]], tracklet_id="t", obs_sub_ids=[sub_id]
    )
    r = c.check_tracklet(trk, now=NOW).observations[0]
    assert (r.decision, r.reason) == (decision, reason)


def test_shipped_registry_keeps_dp2_in_testing():
    c = Checker(registry=registry_for("X05"), adapters={})
    trk = make_tracklet(
        "X05", [MID_UTC], [180.0], [-30.0], tracklet_id="t", obs_sub_ids=[DP2_ID]
    )
    r = c.check_tracklet(trk, now=NOW).observations[0]
    assert (r.decision, r.reason) == (Decision.NOT_CHECKABLE, Reason.NOT_VALIDATED)


# ---------------------------------------------------------------- real rows, private


@pytest.mark.credentialed
def test_private_cassette_parses():
    """Real DP2 rows, kept outside the repository; skipped where they are absent."""
    path = PRIVATE / "visitdetector_2025071100176_251.216_-31.690.xml"
    if not path.is_file():
        pytest.skip(f"private DP2 cassette not found at {path}")
    a, _ = dp2(FakeResponse(200, raw_text=path.read_text()))
    exps = a.find_exposures("X05", WINDOW, POINT)
    assert {e.exposure_id for e in exps} == {"2025071100176"}
    assert sorted(e.ccd for e in exps) == ["93", "94", "96", "97"]
    assert {exposure_times(e).mid_utc for e in exps} == {"2025-07-11T23:21:02.134"}

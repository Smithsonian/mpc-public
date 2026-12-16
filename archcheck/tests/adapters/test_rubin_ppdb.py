"""rubin_ppdb on recorded answers.

PPDB rows may only be seen by Rubin data-rights holders, so no real row is
kept in this repository. The cassettes here are live answers with no rows
(an empty lookup, a 400 error, a 401 page) and one synthetic answer: its
column definitions are copied from the live empty answer, and its three
detections are invented (visit 2099010100001). The third one is withdrawn.

Tests on real rows read a private cassette folder outside the repository and
are skipped when it is missing (see ``test_private_cassette_parses``).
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

from archcheck import Checker, Decision, Reason
from archcheck.adapters.base import ArchiveAPIError, CredentialError
from archcheck.adapters.rubin_ppdb import TAP_URL, RubinPpdbAdapter, dia_source_id
from archcheck.models import Observation, SkyRegion, TimeWindow, Tracklet
from archcheck.registry import load_registry
from archcheck.submissions import parse_submission
from archcheck.timing import parse_utc

DIR = Path(__file__).parent / "cassettes" / "rubin_ppdb"
SYNTH = (DIR / "diasource_synthetic_three.xml").read_text()
EMPTY = (DIR / "diasource_empty_ids_1_2.xml").read_text()
WRONG_TOKEN = (DIR / "wrong_token_401.html").read_text()
PRIVATE = Path("~/.config/archcheck/private-cassettes/rubin_ppdb").expanduser()

ID1, ID2, ID3 = (f"LSST-AP-DS-909901010000100000{i}" for i in (1, 2, 3))
MID_UTC = Time(60900.1, format="mjd", scale="tai").utc.isot  # the synthetic visit
WINDOW = TimeWindow(start_mjd=60900.0, end_mjd=60900.2)
POINT = SkyRegion(ra_deg=180.0, dec_deg=-30.0, radius_deg=0.0)
NOW = datetime(2026, 12, 10, tzinfo=UTC)
TOKEN = "test-token"  # not a secret: a value for the fake transport


def ppdb(*responses, credential=TOKEN):
    t = FakeTransport(list(responses))
    return RubinPpdbAdapter(http=make_client(t), credential=credential), t


# ---------------------------------------------------------------- the adapter


def test_parses_detections_with_their_ids_and_native_tai_mid():
    a, _ = ppdb(FakeResponse(200, raw_text=SYNTH))
    found = a.find_exposures("X05", WINDOW, POINT, [ID1, ID2, ID3])
    assert [e.source_id for e in found] == [ID1, ID2, ID3]
    e = found[0]
    assert (e.exposure_id, e.ccd) == ("2099010100001", "10")
    assert (e.time_native, e.time_format, e.time_scale, e.time_convention) == (
        "60900.1",
        "mjd",
        "TAI",
        "MID",
    )
    assert e.exptime_s == 0.0  # the PPDB leaves exposureTime empty
    assert (e.coverage.kind, e.coverage.position) == ("point", (180.0, -30.0))
    assert e.extra["band"] == "r"
    assert [x.detection.withdrawn for x in found] == [False, False, True]
    assert exposure_times(e).mid_utc == MID_UTC  # TAI to UTC happens in timing.py


def test_obs_sub_id_must_have_the_ap_ds_form():
    assert dia_source_id("LSST-AP-DS-170046089977660741") == 170046089977660741
    for other in ("LSST-AP-S-1", "LSST-AP-DS-", "LSST-AP-DS-12a", "", "1"):
        assert dia_source_id(other) is None


def test_query_holds_only_whole_numbers():
    a, _ = ppdb()
    q = a.build_query([ID2, ID1, ID1, "LSST-AP-DS-1) OR (1=1", "LSST-AP-S-5"])
    assert q.endswith(
        "FROM ppdb.DiaSource WHERE diaSourceId IN "
        "(9099010100001000001, 9099010100001000002)"
    )
    assert a.build_query(["LSST-AP-S-5"]).endswith("IN (-1)")


def test_token_is_sent_as_bearer_to_the_rubin_host_only():
    a, t = ppdb(FakeResponse(200, raw_text=EMPTY))
    assert a.find_exposures("X05", WINDOW, POINT, [ID1]) == []
    (req,) = t.requests
    assert req["url"] == TAP_URL
    assert req["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert req["params"]["MAXREC"] == a.max_rows_per_query


def test_uses_the_rubin_credential(monkeypatch):
    monkeypatch.setenv("ARCHCHECK_RUBIN_TOKEN", "from-the-environment")
    a, t = ppdb(FakeResponse(200, raw_text=EMPTY), credential=None)
    a.find_exposures("X05", WINDOW, POINT, [ID1])
    assert t.requests[0]["headers"]["Authorization"] == "Bearer from-the-environment"


def test_wrong_token_is_a_credential_error():
    a, _ = ppdb(FakeResponse(401, raw_text=WRONG_TOKEN))
    with pytest.raises(CredentialError):
        a.find_exposures("X05", WINDOW, POINT, [ID1])


def test_no_ids_sends_no_request_and_too_many_is_refused():
    a, t = ppdb()
    assert a.find_exposures("X05", WINDOW, POINT, []) == []
    too_many = [f"LSST-AP-DS-{i}" for i in range(a.max_rows_per_query)]
    with pytest.raises(ValueError):
        a.find_exposures("X05", WINDOW, POINT, too_many)
    assert t.requests == []


def test_row_without_a_position_is_an_error_not_dropped():
    body = SYNTH.replace("<TD>180.1</TD>", "<TD/>")
    a, _ = ppdb(FakeResponse(200, raw_text=body))
    with pytest.raises(ArchiveAPIError, match="missing"):
        a.find_exposures("X05", WINDOW, POINT, [ID1, ID2])


# ---------------------------------------------------------------- the core


def active_registry():
    """The packaged registry with rubin_ppdb set to active (it ships as testing)."""
    text = resources.files("archcheck.registry").joinpath("obscodes.toml").read_text()
    anchor = 'adapter            = "rubin_ppdb"'
    block = text[text.index(anchor) :]
    block = block.replace(
        'status             = "testing"', 'status             = "active"', 1
    )
    text = text[: text.index(anchor)] + block
    path = Path(__file__).parent / "_ppdb_active.toml"
    path.write_text(text)
    try:
        return load_registry(path)
    finally:
        path.unlink()


def obs(oid, sub_id, *, ra=180.0, dec=-30.0, time=MID_UTC):
    mjd = parse_utc(time)
    return Observation(
        obs_id=oid,
        obscode="X05",
        mjd_utc=mjd,
        ra_deg=ra,
        dec_deg=dec,
        obs_sub_id=sub_id,
    )


def check(observations, *responses):
    t = FakeTransport(list(responses))
    adapter = RubinPpdbAdapter(http=make_client(t), credential=TOKEN)
    registry = registry_for("X05", active_registry())
    c = Checker(registry=registry, adapters={"rubin_ppdb": adapter})
    tracklet = Tracklet(
        tracklet_id="t", obscode="X05", observations=tuple(observations)
    )
    batch = c.check_batch([tracklet], now=NOW)
    return {r.obs_id: r for r in batch.tracklets[0].observations}, batch, t


def test_detections_decide_in_one_query():
    late = (Time(MID_UTC) + 30 * u.s).isot
    results, batch, t = check(
        [
            obs("pass", ID1),
            obs("moved", ID2, ra=180.1 + 5 / 3600),  # 5 arcsec east of detection 2
            obs("late", ID2, ra=180.1, time=late),
            obs("withdrawn", ID3, ra=180.2),
            obs("unknown", "LSST-AP-DS-1"),
            obs("borrowed", ID1, ra=180.1),  # at detection 2, but quoting detection 1
        ],
        FakeResponse(200, raw_text=SYNTH),
    )
    assert batch.n_archive_calls == 1
    query = t.requests[0]["params"]["QUERY"]
    assert (
        "IN (1, 9099010100001000001, 9099010100001000002, 9099010100001000003)" in query
    )

    got = {k: (r.decision, r.reason) for k, r in results.items()}
    assert got == {
        "pass": (Decision.PASS, Reason.MID_MATCH),
        "moved": (Decision.REJECT, Reason.NO_DETECTION),
        "late": (Decision.REJECT, Reason.TIME_MISMATCH),
        "withdrawn": (Decision.REJECT, Reason.NO_DETECTION),
        "unknown": (Decision.REJECT, Reason.NO_DETECTION),
        "borrowed": (Decision.REJECT, Reason.NO_DETECTION),
    }
    assert results["pass"].decided_by == "rubin_ppdb"
    assert results["pass"].match.exposure.source_id == ID1
    assert results["pass"].coverage_level == "detector"
    route = {k: (r.answers.route, r.answers.signal) for k, r in results.items()}
    assert route["pass"] == ("detection_id", True)
    assert route["moved"] == ("detection_id", False)
    assert route["late"] == ("detection_id", True)  # found here, at the wrong time
    assert results["late"].answers.exposure is False
    assert "4.33 arcsec" in results["moved"].hint  # 5 arcsec of RA at Dec -30
    assert results["late"].match.offset_from_mid_s == pytest.approx(30.0, abs=1e-3)
    assert "withdrawn" in results["withdrawn"].hint
    assert "no detection with ID LSST-AP-DS-1" in results["unknown"].hint


UNSUPPORTED = (Decision.NOT_CHECKABLE, Reason.UNSUPPORTED_ID)


def test_other_ids_and_missing_ids_are_not_checkable():
    results, _, t = check([obs("ap-s", "LSST-AP-S-1"), obs("none", "")])
    assert {(r.decision, r.reason) for r in results.values()} == {UNSUPPORTED}
    assert t.requests == []


def test_trailed_source_rows_are_not_checkable_not_rejected():
    # A trailed source is submitted as two rows, "-A" and "-B". They must not
    # be looked up as unreadable IDs and rejected.
    results, _, t = check([obs("a", f"{ID1}-A"), obs("b", f"{ID1}-B")])
    assert {(r.decision, r.reason) for r in results.values()} == {UNSUPPORTED}
    assert t.requests == []


def test_ppdb_down_is_unverified():
    results, _, _ = check([obs("a", ID1)], *[FakeResponse(503)] * 4)
    assert (results["a"].decision, results["a"].reason) == (
        Decision.UNVERIFIED,
        Reason.SOURCE_DOWN,
    )


def test_many_observations_share_few_queries():
    many = [obs(f"o{i}", f"LSST-AP-DS-{i + 1}") for i in range(250)]
    results, batch, _ = check(many, *[FakeResponse(200, raw_text=EMPTY)] * 2)
    assert batch.n_archive_calls == 2  # 200 IDs a query
    assert {r.reason for r in results.values()} == {Reason.NO_DETECTION}


def test_shipped_registry_keeps_ppdb_in_testing():
    c = Checker(
        registry=registry_for("X05"),
        adapters={"rubin_ppdb": RubinPpdbAdapter(credential=TOKEN)},
    )
    tracklet = Tracklet(tracklet_id="t", obscode="X05", observations=(obs("a", ID1),))
    r = c.check_tracklet(tracklet, now=NOW).observations[0]
    assert (r.decision, r.reason) == (Decision.NOT_CHECKABLE, Reason.NOT_VALIDATED)


def test_reader_keeps_obs_sub_id():
    psv = (
        "# version=2022\n"
        "permID|stn|obsTime|ra|dec|mode|astCat|obsSubID\n"
        f"1|X05|{MID_UTC}Z|180.0|-30.0|CCD|Gaia3|{ID1}\n"
    )
    read = parse_submission(psv)
    (o,) = read.tracklets[0].observations
    assert o.obs_sub_id == ID1


# ---------------------------------------------------------------- real rows, private


def test_private_cassette_parses():
    """Real PPDB rows, kept outside the repository. Skipped where absent."""
    path = PRIVATE / "diasource_5_real.xml"
    if not path.is_file():
        pytest.skip(f"private PPDB cassette not found at {path}")
    ids = (PRIVATE / "diasource_5_real_ids.txt").read_text().split()
    a, _ = ppdb(FakeResponse(200, raw_text=path.read_text()))
    found = a.find_exposures("X05", WINDOW, POINT, ids)
    assert sorted(e.source_id for e in found) == sorted(ids)
    assert all(e.coverage.position is not None for e in found)


@pytest.mark.parametrize(
    ("seconds", "east_arcsec", "expected"),
    [
        (0.05, 0.0, (Decision.PASS, Reason.MID_MATCH)),
        # The largest shutter correction passes under the temporary 0.3 s.
        (0.24, 0.0, (Decision.PASS, Reason.MID_MATCH)),
        (-0.24, 0.0, (Decision.PASS, Reason.MID_MATCH)),
        (0.35, 0.0, (Decision.REJECT, Reason.TIME_MISMATCH)),
        (0.0, 0.08, (Decision.PASS, Reason.MID_MATCH)),
        (0.0, 0.15, (Decision.REJECT, Reason.NO_DETECTION)),
    ],
)
def test_x05_uses_its_own_tolerances(seconds, east_arcsec, expected):
    # X05 allows 0.3 s (temporary; the aim is 0.1 s) and 0.1 arcsec
    # (config.STATION_TOLERANCES). The time is checked against
    # DiaSource.midpointMjdTai.
    time = (Time(MID_UTC) + seconds * u.s).isot
    ra = 180.0 + east_arcsec / 3600 / 0.8660254037844387  # cos(-30 deg)
    results, _, _ = check(
        [obs("a", ID1, ra=ra, time=time)], FakeResponse(200, raw_text=SYNTH)
    )
    assert (results["a"].decision, results["a"].reason) == expected
    assert results["a"].time_tolerance_s == 0.3  # recorded in the result
    assert results["a"].edge_margin_deg == pytest.approx(0.1 / 3600)  # the one applied

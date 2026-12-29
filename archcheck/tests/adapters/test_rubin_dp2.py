"""rubin_dp2: DP2 detections looked up by their obsSubID.

The rows come from ``rubin_example.db.csv``: 18 real DP2 detections that Rubin
published as the example for submitters, with the values in its database.
``rubin_example.psv`` is the submission file made from them. See the cassette
README. The archive's answers are built here from those rows, because the live
service needs a token.
"""

import csv
import re
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

import pytest
from astropy import units as u
from astropy.time import Time
from conftest import FakeResponse, make_client, registry_for, votable

from archcheck import Checker, Decision, Reason
from archcheck.adapters.base import ArchiveAPIError, CredentialError
from archcheck.adapters.rubin_dp2 import TAP_URL, RubinDp2Adapter, product_and_id
from archcheck.models import Observation, SkyRegion, TimeWindow, Tracklet
from archcheck.registry import load_registry
from archcheck.submissions import parse_submission, read_submission

DIR = Path(__file__).parent / "cassettes" / "rubin_dp2"
ROWS = list(csv.DictReader((DIR / "rubin_example.db.csv").open()))
WINDOW = TimeWindow(start_mjd=60000.0, end_mjd=60001.0)  # an ID lookup ignores it
POINT = SkyRegion(ra_deg=0.0, dec_deg=0.0, radius_deg=0.0)
NOW = datetime(2026, 12, 28, tzinfo=UTC)
TOKEN = "test-token"  # not a secret: a value for the fake archive

DETECTION = {
    "visit": ("long", None),
    "detector": ("short", None),
    "ra": ("double", "deg"),
    "dec": ("double", "deg"),
    "raErr": ("float", "deg"),
    "decErr": ("float", "deg"),
    "band": ("char", None),
}
TABLES = {
    "dp2.DiaSource": {
        "diaSourceId": ("long", None),
        **DETECTION,
        "midpointMjdTai": ("double", "d"),
    },
    "dp2.Source": {"sourceId": ("long", None), **DETECTION},
    "dp2.Visit": {
        "visit": ("long", None),
        "expMidptMJD": ("double", "d"),
        "expTime": ("double", "s"),
    },
}


class FakeDp2:
    """Answers the adapter's queries from ``ROWS``.

    Rubin's example has only ``Source`` rows. The same rows are also served as
    ``DiaSource``, to test that route. The visit numbers, the detector and the
    exposure time of 30 s are invented, because the example does not give them.
    """

    def __init__(self, *, no_visits=False, blank=None):
        self.requests = []
        self.no_visits = no_visits
        self.blank = blank  # a column to leave empty

    def __call__(self, method, url, **kwargs):
        self.requests.append({"url": url, **kwargs})
        query = kwargs["params"]["QUERY"]
        columns, table, key, ids = re.fullmatch(
            r"SELECT (.+) FROM (\S+) WHERE (\w+) IN \(([\d, ]+)\)", query
        ).groups()
        wanted = {int(i) for i in ids.split(",")}
        rows = []
        for n, r in enumerate(ROWS):
            row = {
                **{c: float(r[c]) for c in ("ra", "dec", "raErr", "decErr")},
                "band": r["band"],
                "diaSourceId": int(r["id"]),
                "sourceId": int(r["id"]),
                "visit": 1000 + n,
                "detector": 94,
                "midpointMjdTai": float(r["midpointMjdTai"]),
                "expMidptMJD": float(r["midpointMjdTai"]),
                "expTime": 30.0,
            }
            if self.blank:
                row[self.blank] = None
            if row[key] in wanted and not (table == "dp2.Visit" and self.no_visits):
                rows.append(row)
        names = columns.split(", ")
        body = votable(
            {c: TABLES[table][c] for c in names}, [[r[c] for c in names] for r in rows]
        )
        return FakeResponse(200, raw_text=body)

    def queries(self):
        return [r["params"]["QUERY"] for r in self.requests]


def dp2(transport, credential=TOKEN):
    return RubinDp2Adapter(http=make_client(transport), credential=credential)


def lookup(ids, **kwargs):
    t = FakeDp2(**kwargs)
    return dp2(t).find_exposures("X05", WINDOW, POINT, ids), t


ID0 = ROWS[0]["id"]


# ---------------------------------------------------------------- the adapter


@pytest.mark.parametrize("product", ["DS", "S"])
def test_a_detection_has_its_id_position_and_native_tai_mid(product):
    (e,), t = lookup([f"LSST-DP2-{product}-{ID0}"])
    assert e.source_id == f"LSST-DP2-{product}-{ID0}"
    assert (e.exposure_id, e.ccd, e.exptime_s) == ("1000", "94", 30.0)
    assert (e.time_scale, e.time_convention, e.time_format) == ("TAI", "MID", "mjd")
    assert float(e.time_native) == float(ROWS[0]["midpointMjdTai"])
    assert e.coverage.position == (float(ROWS[0]["ra"]), float(ROWS[0]["dec"]))
    table = "dp2.DiaSource" if product == "DS" else "dp2.Source"
    first, second = t.queries()
    assert f"FROM {table} WHERE" in first
    assert "FROM dp2.Visit WHERE visit IN (1000)" in second


def test_both_products_in_one_lookup_keep_their_own_ids():
    found, t = lookup([f"LSST-DP2-DS-{ID0}", f"LSST-DP2-S-{ROWS[1]['id']}"])
    assert [e.source_id for e in found] == [
        f"LSST-DP2-DS-{ID0}",
        f"LSST-DP2-S-{ROWS[1]['id']}",
    ]
    assert len(t.requests) == 3


def test_only_dp2_ids_are_read():
    assert product_and_id("LSST-DP2-DS-745468951891804267") == (
        "DS",
        745468951891804267,
    )
    assert product_and_id("LSST-DP2-S-1") == ("S", 1)
    for other in (
        "LSST-AP-DS-1",
        "LSST-pDP2-DS-1",
        "LSST-DP1-DS-1",
        "LSST-DP2-DS-",
        "LSST-DP2-DS-1-A",
        "LSST-DP2-DS-1) OR (1=1",
        "LSST-DP2-DS-" + "9" * 19,
        "745468951891804267",
        "",
    ):
        assert product_and_id(other) is None
        assert dp2(FakeDp2()).build_queries([other]) == {}


def test_an_unknown_id_is_an_empty_answer_and_asks_for_no_visit():
    found, t = lookup(["LSST-DP2-DS-1"])
    assert found == []
    assert len(t.requests) == 1


def test_a_detection_whose_visit_is_missing_is_an_error():
    # An empty answer would reject the observation.
    with pytest.raises(ArchiveAPIError, match="no visit 1000"):
        lookup([f"LSST-DP2-S-{ID0}"], no_visits=True)


@pytest.mark.parametrize("column", ["visit", "ra", "midpointMjdTai", "expTime"])
def test_a_row_with_a_missing_value_is_an_error(column):
    with pytest.raises(ArchiveAPIError):
        lookup([f"LSST-DP2-DS-{ID0}"], blank=column)


def test_token_is_sent_with_every_query_to_the_rubin_host_only():
    _, t = lookup([f"LSST-DP2-DS-{ID0}"])
    assert len(t.requests) == 2
    for req in t.requests:
        assert req["url"] == TAP_URL
        assert req["headers"]["Authorization"] == f"Bearer {TOKEN}"
        assert req["params"]["MAXREC"] == RubinDp2Adapter.max_rows_per_query


def test_wrong_token_is_a_credential_error():
    def refuse(method, url, **kwargs):
        return FakeResponse(401, raw_text=(DIR / "no_token_401.html").read_text())

    with pytest.raises(CredentialError):
        dp2(refuse).find_exposures("X05", WINDOW, POINT, [f"LSST-DP2-DS-{ID0}"])


# ---------------------------------------------------------------- the core


@pytest.fixture(scope="module")
def active(tmp_path_factory):
    """The packaged registry with the X05 sources set to active (they ship as testing)."""
    text = resources.files("archcheck.registry").joinpath("obscodes.toml").read_text()
    head, *blocks = re.split(r"(?m)^\[\[source\]\]\n", text)
    blocks = [
        re.sub(r'(?m)^(status +)= "testing"', r'\1= "active"', b)
        if 'obscode            = "X05"' in b
        else b
        for b in blocks
    ]
    path = tmp_path_factory.mktemp("registry") / "active.toml"
    path.write_text("[[source]]\n".join([head, *blocks]))
    return registry_for("X05", load_registry(path))


def check(active, tracklets, transport=None):
    t = transport or FakeDp2()
    # The PPDB must not be asked about a DP2 detection.
    adapters = {"rubin_dp2": dp2(t), "rubin_ppdb": NeverAsked()}
    batch = Checker(registry=active, adapters=adapters).check_batch(tracklets, now=NOW)
    return {r.obs_id: r for tr in batch.tracklets for r in tr.observations}, t


def never(*args, **kwargs):
    raise AssertionError("this archive must not be asked")


def NeverAsked():
    from archcheck.adapters.rubin_ppdb import RubinPpdbAdapter

    return RubinPpdbAdapter(http=make_client(never), credential=TOKEN)


def obs(oid, *, n=0, sub_id=None, seconds=0.0, north_arcsec=0.0):
    r = ROWS[n]
    mid = Time(float(r["midpointMjdTai"]), format="mjd", scale="tai").utc
    return Observation(
        obs_id=oid,
        obscode="X05",
        mjd_utc=(mid + seconds * u.s).mjd,
        ra_deg=float(r["ra"]),
        dec_deg=float(r["dec"]) + north_arcsec / 3600,
        obs_sub_id=sub_id if sub_id is not None else f"LSST-DP2-S-{r['id']}",
    )


def one(active, observation):
    track = Tracklet(tracklet_id="t", obscode="X05", observations=(observation,))
    results, _ = check(active, [track])
    return results[observation.obs_id]


@pytest.mark.parametrize("product", ["DS", "S"])
def test_rubins_own_example_submission_passes(active, product):
    # Real positions and times, rounded as Rubin's guidance asks.
    text = (DIR / "rubin_example.psv").read_text()
    read = parse_submission(text.replace("LSST-DP2-S-", f"LSST-DP2-{product}-"))
    results, t = check(active, read.tracklets)
    assert len(results) == len(ROWS) == 18
    assert {(r.decision, r.reason) for r in results.values()} == {
        (Decision.PASS, Reason.MID_MATCH)
    }
    assert max(abs(r.match.offset_from_mid_s) for r in results.values()) < 0.001
    assert {r.time_tolerance_s for r in results.values()} == {0.005}
    assert len(t.requests) == 2  # one for the detections, one for the visits


@pytest.mark.parametrize(
    ("change", "decision", "reason"),
    [
        ({"seconds": 0.004}, Decision.PASS, Reason.MID_MATCH),
        ({"seconds": -0.004}, Decision.PASS, Reason.MID_MATCH),
        ({"seconds": 0.02}, Decision.REJECT, Reason.TIME_MISMATCH),
        ({"seconds": -15.0}, Decision.REJECT, Reason.START_TIME),
        ({"seconds": 86400.0}, Decision.REJECT, Reason.TIME_MISMATCH),
        ({"seconds": 400 * 86400.0}, Decision.REJECT, Reason.TIME_MISMATCH),
        ({"north_arcsec": 0.05}, Decision.PASS, Reason.MID_MATCH),
        ({"north_arcsec": 0.2}, Decision.REJECT, Reason.NO_DETECTION),
        ({"sub_id": "LSST-DP2-S-1"}, Decision.REJECT, Reason.NO_DETECTION),
        # The ID of another real detection.
        (
            {"sub_id": f"LSST-DP2-S-{ROWS[1]['id']}"},
            Decision.REJECT,
            Reason.NO_DETECTION,
        ),
    ],
)
def test_a_changed_observation(active, change, decision, reason):
    r = one(active, obs("a", **change))
    assert (r.decision, r.reason) == (decision, reason)


def test_a_time_copied_as_tai_is_named(active):
    # Some websites show the TAI time and call it UTC. It is 37 s late.
    r = one(active, obs("a", seconds=37.0))
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.TIME_MISMATCH)
    assert "looks like TAI rather than UTC" in r.hint
    # The hint is also given for a time that was cut to one decimal.
    assert "looks like TAI" in one(active, obs("a", seconds=37.05)).hint


@pytest.mark.parametrize(
    "sub_id", ["", ROWS[0]["id"], "LSST-DP1-DS-1", "LSST-DP2-S-1-A"]
)
def test_an_unsupported_id_is_not_checkable(active, sub_id):
    r = one(active, obs("a", sub_id=sub_id))
    assert (r.decision, r.reason) == (Decision.NOT_CHECKABLE, Reason.UNSUPPORTED_ID)


def test_dp2_down_is_unverified(active):
    track = Tracklet(tracklet_id="t", obscode="X05", observations=(obs("a"),))
    results, _ = check(active, [track], lambda *a, **k: FakeResponse(503))
    assert results["a"].decision is Decision.UNVERIFIED
    assert results["a"].reason is Reason.SOURCE_DOWN


def test_the_signature_in_a_file_is_not_used(active):
    # A signed file whose data are wrong is still rejected.
    text = (DIR / "rubin_example.psv").read_text()
    signed = text.replace(
        "! line Rubin DP2 Sources",
        "! line Rubin DP2 Sources\n! line X-ADES-SIG:v1",
    ).replace("2025-11-15T01:57:09.545Z", "2025-11-15T01:57:19.545Z")
    results, _ = check(active, parse_submission(signed).tracklets)
    decisions = [r.decision for r in results.values()]
    assert decisions.count(Decision.REJECT) == 1
    assert decisions.count(Decision.PASS) == 17


def test_the_packaged_source_is_testing():
    read = read_submission(DIR / "rubin_example.psv")
    adapters = {"rubin_dp2": dp2(never)}
    c = Checker(registry=registry_for("X05"), adapters=adapters)
    batch = c.check_batch(read.tracklets, now=NOW)
    reasons = {r.reason for t in batch.tracklets for r in t.observations}
    assert reasons == {Reason.NOT_VALIDATED}

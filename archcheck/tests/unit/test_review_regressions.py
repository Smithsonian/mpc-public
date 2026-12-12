"""Regression tests from the review of pull request #117 (2026-12-12).

Each test failed before the fix it names. The labels (R1, E3, D2, ...) are the
review's work items and decisions. ``RegionArchive`` (in ``conftest.py``)
honours the query window and region, as a real archive does.
"""

import logging
from datetime import UTC, datetime

import pytest
from conftest import (
    FakeArchive,
    FakeResponse,
    FakeTransport,
    RegionArchive,
    make_client,
    mid_exposure,
)

from archcheck import Checker, Decision, Reason, make_tracklet
from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    CredentialError,
    SourceUnavailable,
)
from archcheck.config import Settings
from archcheck.models import Exposure, Footprint, Observation, Tracklet
from archcheck.planner import build_plan
from archcheck.registry import Registry

CODE = "T01"  # a placeholder obscode
NOW = datetime(2026, 12, 12, tzinfo=UTC)
MID = "2017-08-16T09:58:42.000"
# A square chip, 0.2 deg on a side.
CHIP = Footprint(
    kind="polygon",
    vertices=((10.0, 10.0), (10.2, 10.0), (10.2, 10.2), (10.0, 10.2)),
)
CHIP_EXPOSURE = Exposure(
    archive="archive",
    exposure_id="e1",
    time_native=MID,
    time_scale="UTC",
    time_convention="MID",
    exptime_s=90.0,
    footprint=CHIP,
)
# 5 arcsec outside the top edge of CHIP: inside the 10 arcsec edge margin.
NEAR_EDGE = (10.1, 10.2 + 5.0 / 3600.0)
CHIP_CENTRE = (10.1, 10.1)


def source(adapter="archive", role="authoritative", priority=0, **changes):
    entry = {
        "obscode": CODE,
        "adapter": adapter,
        "role": role,
        "priority": priority,
        "status": "active",
        "coverage_start": "2012-09-01",
        "coverage_end": "open",
    }
    entry.update(changes)
    return entry


REGISTRY = Registry(registry_version="test", source=(source(),))
WITH_FALLBACK = Registry(
    registry_version="test", source=(source(), source("fallback", "fallback", 1))
)


def failing(label, error):
    """A fake archive that raises ``error`` on every call."""
    return FakeArchive(label, obscodes=(CODE,), error=error)


def region_checker():
    archive = RegionArchive("archive", [CHIP_EXPOSURE], obscodes=(CODE,))
    return Checker(registry=REGISTRY, adapters={"archive": archive}), archive


def five_fields():
    """Five single-observation tracklets, far apart: five query groups."""
    return [
        make_tracklet(CODE, [MID], [ra], [10.0], tracklet_id=f"t{i}")
        for i, ra in enumerate((10.0, 80.0, 150.0, 220.0, 290.0))
    ]


# ---------------------------------------------------------------- R1: edge margin


def test_r1_query_region_includes_the_edge_margin():
    obs = list(make_tracklet(CODE, [MID], [10.1], [10.1], tracklet_id="t").observations)
    plan = build_plan(obs, REGISTRY, {"archive": FakeArchive})
    assert plan.groups[0].region.radius_deg >= Settings().edge_margin_deg


def test_r1_position_inside_the_margin_passes_when_checked_alone():
    c, _ = region_checker()
    r = c.check_observation(CODE, MID, *NEAR_EDGE, now=NOW)
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)


def test_r1_single_check_and_batch_check_agree():
    # The rule: batch composition may turn a verdict into UNVERIFIED. It must
    # never switch a verdict between PASS and REJECT.
    c, _ = region_checker()
    alone = c.check_observation(CODE, MID, *NEAR_EDGE, now=NOW)
    batch = c.check_batch(
        [
            make_tracklet(CODE, [MID], [NEAR_EDGE[0]], [NEAR_EDGE[1]], tracklet_id="a"),
            make_tracklet(
                CODE, [MID], [CHIP_CENTRE[0]], [CHIP_CENTRE[1]], tracklet_id="b"
            ),
        ],
        now=NOW,
    )
    in_batch = batch.tracklets[0].observations[0]
    assert (alone.decision, alone.reason) == (in_batch.decision, in_batch.reason)


# ---------------------------------------------------------------- R2: leap second


def test_r2_time_inside_a_leap_second_does_not_stop_the_batch():
    c, _ = region_checker()
    r = c.check_observation(CODE, "2016-12-31T23:59:60.500Z", *CHIP_CENTRE, now=NOW)
    assert r.decision in set(Decision)


# ---------------------------------------------------------------- R3: bad footprints


@pytest.mark.parametrize(
    "vertices",
    [
        ((10.0, 10.0), (10.0, 10.0), (10.0, 10.0)),
        ((10.0, 10.0), (10.1, 10.0), (10.2, 10.0)),
        ((10.0, 10.0), (10.2, 10.0), (10.1, 95.0)),
        ((10.0, 10.0), (10.2, 10.2), (10.2, 10.0), (10.0, 10.2)),
        ((0.0, 0.0), (11.0, 0.0), (11.0, 1.0), (0.0, 1.0)),
    ],
    ids=[
        "identical vertices",
        "collinear vertices",
        "Dec above 90",
        "self-crossing",
        "wider than 10 deg (D5)",
    ],
)
def test_r3_unusable_polygons_are_refused(vertices):
    # A refused footprint makes the adapter fail, which gives UNVERIFIED.
    # If it were accepted, "not covered" would give REJECT.
    with pytest.raises(ValueError):
        Footprint(kind="polygon", vertices=vertices)


@pytest.mark.parametrize(
    ("center", "radius"),
    [((10.0, 95.0), 1.0), ((10.0, 10.0), 181.0)],
    ids=["Dec above 90", "radius above 180"],
)
def test_r3_unusable_circles_are_refused(center, radius):
    with pytest.raises(ValueError):
        Footprint(kind="circle", center=center, radius_deg=radius)


def test_r3_a_closed_ring_of_vertices_is_accepted():
    # Some archives repeat the first vertex at the end.
    ring = (*CHIP.vertices, CHIP.vertices[0])
    assert Footprint(kind="polygon", vertices=ring).vertices == ring


# ---------------------------------------------------------------- R4: configuration


@pytest.mark.parametrize(
    "changes",
    [
        {"time_tolerance_s": -1.0},
        {"time_tolerance_s": float("nan")},
        {"edge_margin_deg": -1.0},
        {"edge_margin_deg": float("inf")},
        {"retry_after_hours": -1.0},
        {"night_gap_hours": -1.0},
        {"max_split_depth": -1},
    ],
    ids=lambda c: "{}={}".format(*next(iter(c.items()))),
)
def test_r4_bad_settings_are_refused(changes):
    with pytest.raises(ValueError):
        Settings(**changes)


@pytest.mark.parametrize(
    "entries",
    [
        (source(), source("fallback", "fallback", -1)),
        (source(coverage_start="2020-01-01", coverage_end="2019-01-01"),),
        (
            source(),
            source("fallback", "fallback", 1),
            source("fallback", "fallback", 1),
        ),
    ],
    ids=["negative fallback priority", "coverage ends before it starts", "duplicate"],
)
def test_r4_bad_registry_entries_are_refused(entries):
    with pytest.raises(ValueError):
        Registry(registry_version="test", source=entries)


def test_r4_obscode_the_adapter_does_not_serve_is_refused_at_start():
    # Otherwise every check of that obscode is UNVERIFIED / API_ERROR for ever.
    other = FakeArchive("archive", obscodes=("W84",))
    with pytest.raises(ValueError):
        Checker(registry=REGISTRY, adapters={"archive": other})


# ---------------------------------------------------------------- R5: outages


def test_r5_an_archive_that_is_down_is_asked_once_per_batch():
    down = failing("archive", SourceUnavailable("HTTP 503"))
    c = Checker(registry=REGISTRY, adapters={"archive": down})
    res = c.check_batch(five_fields(), now=NOW)
    assert down.calls == 1
    reasons = {t.observations[0].reason for t in res.tracklets}
    assert reasons == {Reason.SOURCE_DOWN}
    assert res.counts["UNVERIFIED"] == 5


def test_r5_a_refused_credential_is_tried_once_per_batch():
    refused = failing("archive", CredentialError("HTTP 403"))
    c = Checker(registry=REGISTRY, adapters={"archive": refused})
    res = c.check_batch(five_fields(), now=NOW)
    assert refused.calls == 1
    reasons = {t.observations[0].reason for t in res.tracklets}
    assert reasons == {Reason.CREDENTIAL_FAILED}


def test_r5_fallbacks_are_still_asked_for_every_group():
    down = failing("archive", SourceUnavailable("HTTP 503"))
    everywhere = Exposure(
        archive="fallback",
        exposure_id="all-sky",
        time_native=MID,
        time_scale="UTC",
        time_convention="MID",
        exptime_s=90.0,
        footprint=Footprint(kind="circle", center=(0.0, 0.0), radius_deg=180.0),
    )
    fallback = FakeArchive("fallback", [everywhere], obscodes=(CODE,))
    c = Checker(
        registry=WITH_FALLBACK, adapters={"archive": down, "fallback": fallback}
    )
    res = c.check_batch(five_fields(), now=NOW)
    assert down.calls == 1 and fallback.calls == 5
    assert res.counts["PASS"] == 5


# ---------------------------------------------------------------- R6: window limit


class OneDay(ArchiveAdapter):
    """Only the limits the planner reads; it is never asked."""

    name = "archive"
    obscodes = frozenset({CODE})
    time_scale = "UTC"
    time_convention = "START"
    max_window_days = 1.0

    def _query(self, obscode, window, region):
        raise AssertionError("the planner never asks an archive")

    def _exposure(self, row, obscode, region):
        raise AssertionError("the planner never asks an archive")


def test_r6_padded_window_stays_within_the_adapter_limit():
    times = [58000.0 + i / 11.0 for i in range(12)]  # 12 times over exactly one day
    obs = list(
        make_tracklet(
            CODE, times, [10.0] * 12, [10.0] * 12, tracklet_id="t"
        ).observations
    )
    plan = build_plan(obs, REGISTRY, {"archive": OneDay})
    for g in plan.groups:
        length = g.window.end_mjd - g.window.start_mjd
        assert length <= OneDay.max_window_days + 1e-9
    assert sorted(o.obs_id for g in plan.groups for o in g.observations) == sorted(
        o.obs_id for o in obs
    )


class ShortWindow(FakeArchive):
    max_window_days = 0.03


def test_r6_fallback_with_a_shorter_window_is_asked_once_per_part():
    # One group: the two times are 0.03 d apart, and the window is padded by
    # the 3600 s maximum exposure time. That is 0.072 d, so 3 parts of 0.024 d.
    later = "2017-08-16T10:41:54.000"
    exposures = [
        mid_exposure("fallback", MID, CHIP_CENTRE, eid="a"),
        mid_exposure("fallback", later, CHIP_CENTRE, eid="b"),
    ]
    fallback = ShortWindow("fallback", exposures, obscodes=(CODE,))
    down = failing("archive", SourceUnavailable("HTTP 503"))
    c = Checker(
        registry=WITH_FALLBACK, adapters={"archive": down, "fallback": fallback}
    )
    trk = make_tracklet(CODE, [MID, later], [10.1] * 2, [10.1] * 2, tracklet_id="t")
    res = c.check_tracklet(trk, now=NOW)
    assert fallback.calls == 3
    assert res.decision is Decision.PASS


# ---------------------------------------------------------------- E3: logging


def test_e3_an_adapter_bug_is_logged_with_its_traceback(caplog):
    buggy = failing("archive", RuntimeError("adapter bug"))
    c = Checker(registry=REGISTRY, adapters={"archive": buggy})
    with caplog.at_level(logging.ERROR, logger="archcheck"):
        c.check_observation(CODE, MID, *CHIP_CENTRE, now=NOW)
    assert any(r.name.startswith("archcheck") and r.exc_info for r in caplog.records)


# ---------------------------------------------------------------- E4: audit trail


def test_e4_result_records_position_and_tolerances():
    # The field names are a proposal. Keep the names in step with models.py.
    c, _ = region_checker()
    r = c.check_observation(CODE, MID, *CHIP_CENTRE, now=NOW)
    assert (r.ra_deg, r.dec_deg) == pytest.approx(CHIP_CENTRE)
    assert r.time_tolerance_s == Settings().time_tolerance_s
    assert r.edge_margin_deg == Settings().edge_margin_deg


# ---------------------------------------------------------------- E5: tracklets


def test_e5_tracklet_and_observation_obscodes_must_agree():
    obs = Observation(
        obs_id="x", obscode=CODE, mjd_utc=58000.0, ra_deg=1.0, dec_deg=1.0
    )
    with pytest.raises(ValueError):
        Tracklet(tracklet_id="t", obscode="W84", observations=(obs,))


def test_d3_an_empty_tracklet_is_refused():
    with pytest.raises(ValueError):
        Tracklet(tracklet_id="t", obscode=CODE, observations=())


def test_d2_unverified_wins_over_not_checkable_in_a_tracklet():
    # 2010 is before the coverage starts (NOT_CHECKABLE). 2017 is checked,
    # but the archive is down (UNVERIFIED). The tracklet must be retried.
    down = failing("archive", SourceUnavailable("HTTP 503"))
    c = Checker(registry=REGISTRY, adapters={"archive": down})
    trk = make_tracklet(
        CODE, ["2010-01-01T00:00:00", MID], [10.1] * 2, [10.1] * 2, tracklet_id="t"
    )
    res = c.check_tracklet(trk, now=NOW)
    assert [o.decision for o in res.observations] == [
        Decision.NOT_CHECKABLE,
        Decision.UNVERIFIED,
    ]
    assert res.decision is Decision.UNVERIFIED


# ---------------------------------------------------------------- E6: HTTP


TOKEN = {"Authorization": "Bearer secret"}


@pytest.mark.parametrize("header", ["Authorization", "X-Api-Key", "X-Auth-Token"])
def test_e6_token_is_never_sent_over_plain_http(header):
    transport = FakeTransport([FakeResponse(200, {})])
    client = make_client(transport)
    with pytest.raises(ArchiveAPIError):
        client.request_json("GET", "http://a.example/q", headers={header: "secret"})
    assert transport.requests == []


def test_e6_token_stays_on_a_redirect_within_the_same_host():
    transport = FakeTransport(
        [
            FakeResponse(303, headers={"Location": "/results/1"}),
            FakeResponse(200, {}),
        ]
    )
    client = make_client(transport)
    client.request_json("GET", "https://a.example/q", headers=TOKEN)
    assert transport.requests[1]["headers"]["Authorization"] == "Bearer secret"


def test_e6_token_is_not_forwarded_to_another_host_on_redirect():
    transport = FakeTransport(
        [
            FakeResponse(302, headers={"Location": "https://b.example/q"}),
            FakeResponse(200, {}),
        ]
    )
    client = make_client(transport)
    client.allowed_hosts = frozenset({"a.example", "b.example"})
    client.request_json("GET", "https://a.example/q", headers=TOKEN)
    assert "Authorization" not in transport.requests[1]["headers"]


class HostA(OneDay):
    allowed_hosts = frozenset({"a.example"})


class HostB(OneDay):
    allowed_hosts = frozenset({"b.example"})


def test_e6_adapters_that_share_a_client_keep_their_own_hosts():
    shared = make_client(FakeTransport([]))
    try:
        a, b = HostA(http=shared), HostB(http=shared)
    except ValueError:
        return  # refusing a shared client is an acceptable fix
    assert a.http.allowed_hosts == HostA.allowed_hosts
    assert b.http.allowed_hosts == HostB.allowed_hosts

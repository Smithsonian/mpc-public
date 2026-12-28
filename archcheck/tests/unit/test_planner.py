import numpy as np

from archcheck.adapters.base import ArchiveAdapter
from archcheck.config import Settings
from archcheck.planner import build_plan
from archcheck.registry import Registry
from archcheck.tracklets import make_tracklet

CODE = "T01"  # a placeholder obscode


class Limits(ArchiveAdapter):
    """Only the limits the planner reads; it is never asked."""

    name = "archive"
    obscodes = frozenset({CODE})
    time_scale = "UTC"
    time_convention = "START"
    max_window_days = 1.0
    max_region_deg = 6.0
    max_exptime_s = 1200.0

    def _query(self, obscode, window, region):
        raise AssertionError("the planner never asks an archive")

    def _exposure(self, row, obscode, region):
        raise AssertionError("the planner never asks an archive")


ADAPTERS = {"archive": Limits}
REG = Registry(
    registry_version="test",
    source=(
        {
            "obscode": CODE,
            "adapter": "archive",
            "role": "authoritative",
            "priority": 0,
            "status": "active",
            "coverage_start": "2012-09-01",
            "coverage_end": "open",
        },
    ),
)


def obs_for(times, ras, decs, code=CODE, tid="t"):
    return list(make_tracklet(code, times, ras, decs, tracklet_id=tid).observations)


def test_one_night_one_field_is_one_group():
    rng = np.random.default_rng(1)
    n = 2000
    times = 57981.40 + rng.uniform(0, 0.2, n)
    obs = obs_for(times, 351 + rng.uniform(-1, 1, n), -1.5 + rng.uniform(-1, 1, n))
    plan = build_plan(obs, REG, ADAPTERS)
    assert len(plan.groups) == 1
    g = plan.groups[0]
    assert len(g.observations) == n
    assert g.window.start_mjd < times.min() and g.window.end_mjd > times.max()
    assert g.region.radius_deg <= Limits.max_region_deg / 2


def test_two_nights_split():
    obs = obs_for([57981.40, 57981.45, 57982.40], [351, 351, 351], [-1.5, -1.5, -1.5])
    assert len(build_plan(obs, REG, ADAPTERS).groups) == 2


def test_distant_fields_split():
    obs = obs_for([57981.40, 57981.41], [351, 100], [-1.5, 20])
    assert len(build_plan(obs, REG, ADAPTERS).groups) == 2


def test_unknown_obscode_not_checkable_and_no_query():
    obs = obs_for([57981.40], [351], [-1.5], code="ZZZ")
    plan = build_plan(obs, REG, ADAPTERS)
    assert plan.groups == [] and len(plan.not_checkable) == 1


def test_window_pads_for_start_time_search():
    obs = obs_for([57981.40], [351], [-1.5])
    g = build_plan(obs, REG, ADAPTERS).groups[0]
    assert (57981.40 - g.window.start_mjd) * 86400 >= Limits.max_exptime_s


def test_query_region_includes_the_edge_margin():
    obs = list(
        make_tracklet(CODE, [58000.0], [10.1], [10.1], tracklet_id="t").observations
    )
    plan = build_plan(obs, REG, ADAPTERS)
    assert plan.groups[0].region.radius_deg >= Settings().edge_margin_deg


def test_padded_window_stays_within_the_adapter_limit():
    times = [58000.0 + i / 11.0 for i in range(12)]  # 12 times over exactly one day
    obs = list(
        make_tracklet(
            CODE, times, [10.0] * 12, [10.0] * 12, tracklet_id="t"
        ).observations
    )
    plan = build_plan(obs, REG, ADAPTERS)
    for g in plan.groups:
        # The window sent to the archive ends later (query_window), and must
        # still fit in max_window_days.
        sent = g.window.end_mjd + Limits.query_lead_days() - g.window.start_mjd
        assert sent <= Limits.max_window_days + 1e-9
    planned = sorted(o.obs_id for g in plan.groups for o in g.observations)
    assert planned == sorted(o.obs_id for o in obs)

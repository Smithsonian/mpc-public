import numpy as np

from archcheck.adapters import ADAPTER_CLASSES
from archcheck.planner import build_plan
from archcheck.registry import load_registry
from archcheck.tracklets import make_tracklet

REG = load_registry()


def obs_for(times, ras, decs, code="W84", tid="t"):
    return list(make_tracklet(code, times, ras, decs, tracklet_id=tid).observations)


def test_one_night_one_field_is_one_group():
    rng = np.random.default_rng(1)
    n = 2000
    times = 57981.40 + rng.uniform(0, 0.2, n)
    obs = obs_for(times, 351 + rng.uniform(-1, 1, n), -1.5 + rng.uniform(-1, 1, n))
    plan = build_plan(obs, REG, ADAPTER_CLASSES)
    assert len(plan.groups) == 1
    g = plan.groups[0]
    assert len(g.observations) == n
    assert g.window.start_mjd < times.min() and g.window.end_mjd > times.max()
    assert g.region.radius_deg <= ADAPTER_CLASSES["noirlab_archive"].max_region_deg / 2


def test_two_nights_split():
    obs = obs_for([57981.40, 57981.45, 57982.40], [351, 351, 351], [-1.5, -1.5, -1.5])
    assert len(build_plan(obs, REG, ADAPTER_CLASSES).groups) == 2


def test_distant_fields_split():
    obs = obs_for([57981.40, 57981.41], [351, 100], [-1.5, 20])
    assert len(build_plan(obs, REG, ADAPTER_CLASSES).groups) == 2


def test_unknown_obscode_not_accepted_and_no_query():
    obs = obs_for([57981.40], [351], [-1.5], code="ZZZ")
    plan = build_plan(obs, REG, ADAPTER_CLASSES)
    assert plan.groups == [] and len(plan.not_accepted) == 1


def test_window_pads_for_start_time_search():
    obs = obs_for([57981.40], [351], [-1.5])
    g = build_plan(obs, REG, ADAPTER_CLASSES).groups[0]
    max_exp = ADAPTER_CLASSES["noirlab_archive"].max_exptime_s
    assert (57981.40 - g.window.start_mjd) * 86400 >= max_exp

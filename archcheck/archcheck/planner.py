"""Turn N observations into the fewest bounded archive queries.

First, the registry routes each observation. The route depends on obscode +
program code + observation date + age at receipt. An observation goes to a
source chain (an ordered list of sources), to EXEMPT, or to NOT_ACCEPTED.

The observations to check are then grouped in three steps:

1. Group them by obscode and source chain.
2. Split each group into time runs. A new run starts after a gap longer than
   ``night_gap_hours``. A new run also starts when a run would be longer than
   the adapter's ``max_window_days``.
3. Cluster each run on the sky, so that the region of each group fits within
   the adapter's ``max_region_deg``.

Each group becomes one adapter call. Many tracklets from one night and field
share one call.

A detection source (an adapter with ``lookup = "id"``) is asked by ID, not
by time and sky. So its observations are only split into groups small enough
for one query, in time order.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

from astropy.time import Time

from archcheck.adapters.base import ArchiveAdapter
from archcheck.config import Settings
from archcheck.footprint import angular_separation_deg
from archcheck.models import Observation, SkyRegion, TimeWindow
from archcheck.registry import Registry, Route, SourceEntry

SECONDS_PER_DAY = 86400.0


@dataclass
class QueryGroup:
    """One bounded question to ask each source in ``sources``. The authoritative source is first."""

    obscode: str
    sources: tuple[SourceEntry, ...]
    window: TimeWindow
    region: SkyRegion
    observations: list[Observation]


@dataclass
class QueryPlan:
    """The groups to query, plus observations that are exempt or not accepted."""

    groups: list[QueryGroup] = field(default_factory=list)
    not_accepted: list[Observation] = field(default_factory=list)
    exempt: list[Observation] = field(default_factory=list)
    routes: dict[str, Route] = field(default_factory=dict)
    registry_version: str = ""


def obs_datetime(obs: Observation) -> datetime:
    """UTC time of an observation, as a datetime that includes its time zone."""
    dt: datetime = Time(obs.mjd_utc, format="mjd", scale="utc").to_datetime()
    return dt.replace(tzinfo=UTC)


def build_plan(
    observations: Iterable[Observation],
    registry: Registry,
    adapter_classes: Mapping[str, type[ArchiveAdapter]],
    settings: Settings | None = None,
    received: datetime | None = None,
) -> QueryPlan:
    """Route observations, then group the ones to check into query groups.

    Args:
        observations: Every observation to check (any mix of obscodes and tracklets).
        registry: Source registry and routing rules.
        adapter_classes: Adapter name -> class, used for each adapter's query limits.
        settings: Tolerances. If None, the defaults are used.
        received: When the MPC received the submission. Age-based rules use
            it. If None, the current time is used.
    """
    settings = settings or Settings()
    received = received or datetime.now(UTC)
    plan = QueryPlan(registry_version=registry.registry_version)
    by_chain: dict[tuple[str, tuple[SourceEntry, ...]], list[Observation]] = (
        defaultdict(list)
    )
    for obs in observations:
        route = registry.resolve(
            obs.obscode,
            obs.program_code,
            obs_datetime(obs),
            received,
            obs.obs_sub_id,
        )
        plan.routes[obs.obs_id] = route
        if route.action == "exempt":
            plan.exempt.append(obs)
        elif route.action == "not_accepted":
            plan.not_accepted.append(obs)
        else:
            by_chain[(obs.obscode, route.sources)].append(obs)

    for (obscode, sources), obs_list in by_chain.items():
        if sources[0].adapter not in adapter_classes:
            raise KeyError(f"no adapter class registered for {sources[0].adapter}")
        # Groups are sized for the authoritative adapter. Some fallbacks have
        # smaller limits. The executor asks those once per sub-region, and only
        # when needed.
        auth = adapter_classes[sources[0].adapter]
        if auth.lookup == "id":
            plan.groups += _id_groups(obscode, sources, obs_list, auth, settings)
            continue
        max_window = auth.max_window_days
        max_region = auth.max_region_deg
        max_exptime = max(
            adapter_classes[s.adapter].max_exptime_s
            for s in sources
            if s.adapter in adapter_classes
        )
        for run in _time_runs(obs_list, settings.night_gap_hours / 24.0, max_window):
            for cluster in sky_clusters(run, max_region / 2.0):
                plan.groups.append(
                    _group(
                        obscode,
                        sources,
                        cluster,
                        max_exptime,
                        settings.time_tolerance_for(obscode),
                    )
                )
    return plan


def _id_groups(
    obscode: str,
    sources: tuple[SourceEntry, ...],
    obs: list[Observation],
    adapter: type[ArchiveAdapter],
    settings: Settings,
) -> list[QueryGroup]:
    size = adapter.max_rows_per_query - 1  # a full answer would count as truncated
    ordered = sorted(obs, key=lambda o: o.mjd_utc)
    chunks = [ordered[i : i + size] for i in range(0, len(ordered), size)]
    return [
        _group(
            obscode,
            sources,
            c,
            adapter.max_exptime_s,
            settings.time_tolerance_for(obscode),
        )
        for c in chunks
    ]


def _time_runs(
    obs: list[Observation], gap_days: float, max_window_days: float
) -> list[list[Observation]]:
    runs: list[list[Observation]] = []
    for o in sorted(obs, key=lambda o: o.mjd_utc):
        if (
            runs
            and o.mjd_utc - runs[-1][-1].mjd_utc <= gap_days
            and o.mjd_utc - runs[-1][0].mjd_utc <= max_window_days
        ):
            runs[-1].append(o)
        else:
            runs.append([o])
    return runs


def sky_clusters(
    obs: list[Observation], max_radius_deg: float
) -> list[list[Observation]]:
    """Group observations into clusters, in one pass.

    The first observation of each cluster is its seed. Every member lies within
    ``max_radius_deg`` of the seed.
    """
    seeds: list[tuple[float, float, list[Observation]]] = []
    for o in obs:
        for ra, dec, members in seeds:
            if angular_separation_deg(ra, dec, o.ra_deg, o.dec_deg) <= max_radius_deg:
                members.append(o)
                break
        else:
            seeds.append((o.ra_deg, o.dec_deg, [o]))
    return [m for _, _, m in seeds]


def region_of(obs: list[Observation]) -> SkyRegion:
    """The circle centred on the first observation that holds all of them."""
    ra0, dec0 = obs[0].ra_deg, obs[0].dec_deg
    radius = max(angular_separation_deg(ra0, dec0, o.ra_deg, o.dec_deg) for o in obs)
    return SkyRegion(ra_deg=ra0, dec_deg=dec0, radius_deg=radius)


def _group(
    obscode: str,
    sources: tuple[SourceEntry, ...],
    obs: list[Observation],
    max_exptime_s: float,
    tol_s: float,
) -> QueryGroup:
    t0 = min(o.mjd_utc for o in obs)
    t1 = max(o.mjd_utc for o in obs)
    # The archive is queried on exposure START. For a true mid-time t, the start
    # is in [t - exptime/2, t]. If the start or end time was reported by
    # mistake, the start can be anywhere in [t - exptime, t].
    pad_before = (max_exptime_s + tol_s) / SECONDS_PER_DAY
    pad_after = tol_s / SECONDS_PER_DAY
    window = TimeWindow(start_mjd=t0 - pad_before, end_mjd=t1 + pad_after)
    return QueryGroup(obscode, sources, window, region_of(obs), obs)

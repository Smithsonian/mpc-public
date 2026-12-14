"""Turn N observations into the fewest bounded archive queries.

First, the registry gives each observation its sources. An observation without
any is NOT_CHECKABLE. The others are grouped in three steps:

1. Group them by obscode and sources.
2. Split each group into time runs. A new run starts after a gap longer than
   ``night_gap_hours``. A new run also starts when a run would be longer than
   the adapter's ``max_window_days``.
3. Cluster each run on the sky, so that the region of each group fits within
   the adapter's ``max_region_deg``.

The time window and the region are padded. The window allows for the exposure
time and the time tolerance, and the padded window still fits within
``max_window_days``. The region is padded by the edge margin, so the archive
returns every exposure that the core could count as covering.

Each group becomes one adapter call. Many tracklets from one night and field
share one call.

A detection source (an adapter with ``route = "detection_id"``) is asked by ID, not
by time and sky. So its observations are only split into groups small enough
for one query, in time order.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date

from archcheck.adapters.base import ArchiveAdapter
from archcheck.config import Settings
from archcheck.footprint import angular_separation_deg
from archcheck.models import Observation, Reason, SkyRegion, TimeWindow
from archcheck.registry import Registry, SourceEntry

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
    """The groups to query, plus the observations that cannot be checked."""

    groups: list[QueryGroup] = field(default_factory=list)
    not_checkable: list[tuple[Observation, Reason]] = field(default_factory=list)
    registry_version: str = ""


MJD_ZERO_ORDINAL = date(1858, 11, 17).toordinal()  # MJD 0 is 1858-11-17


def obs_date(obs: Observation) -> date:
    """The UTC date of an observation.

    It comes from the MJD directly, so a time inside a leap second
    (23:59:60) also works.
    """
    return date.fromordinal(math.floor(obs.mjd_utc) + MJD_ZERO_ORDINAL)


def build_plan(
    observations: Iterable[Observation],
    registry: Registry,
    adapter_classes: Mapping[str, type[ArchiveAdapter]],
    settings: Settings | None = None,
) -> QueryPlan:
    """Find each observation's sources, then group the ones to check into query groups.

    Args:
        observations: Every observation to check (any mix of obscodes and tracklets).
        registry: The source registry.
        adapter_classes: Adapter name -> class, used for each adapter's query limits.
        settings: Tolerances. If None, the defaults are used.
    """
    settings = settings or Settings()
    plan = QueryPlan(registry_version=registry.registry_version)
    by_chain: dict[tuple[str, tuple[SourceEntry, ...]], list[Observation]] = (
        defaultdict(list)
    )
    for obs in observations:
        day = obs_date(obs)
        sources = registry.sources_for(obs.obscode, day, obs.obs_sub_id)
        if sources:
            by_chain[(obs.obscode, sources)].append(obs)
        else:
            reason = registry.not_checkable_reason(obs.obscode, day, obs.obs_sub_id)
            plan.not_checkable.append((obs, reason))

    for (obscode, sources), obs_list in by_chain.items():
        if sources[0].adapter not in adapter_classes:
            raise KeyError(f"no adapter class registered for {sources[0].adapter}")
        # Groups are sized for the authoritative adapter. Some fallbacks have
        # smaller limits. The executor asks those once per sub-region, and only
        # when needed.
        auth = adapter_classes[sources[0].adapter]
        if auth.route == "detection_id":
            plan.groups += _id_groups(obscode, sources, obs_list, auth, settings)
            continue
        max_exptime = max(
            adapter_classes[s.adapter].max_exptime_s
            for s in sources
            if s.adapter in adapter_classes
        )
        pad_before, pad_after = window_padding(
            max_exptime, settings.time_tolerance_for(obscode)
        )
        # The padded window, with the later end the adapter adds
        # (query_window), must fit in max_window_days.
        max_span = max(auth.planned_window_days() - pad_before - pad_after, 0.0)
        margin = settings.edge_margin_deg
        for run in _time_runs(obs_list, settings.night_gap_hours / 24.0, max_span):
            for cluster in sky_clusters(
                run, cluster_radius(auth.max_region_deg, margin)
            ):
                window = TimeWindow(
                    start_mjd=min(o.mjd_utc for o in cluster) - pad_before,
                    end_mjd=max(o.mjd_utc for o in cluster) + pad_after,
                )
                plan.groups.append(
                    QueryGroup(
                        obscode, sources, window, region_of(cluster, margin), cluster
                    )
                )
    return plan


def window_padding(max_exptime_s: float, tol_s: float) -> tuple[float, float]:
    """Days to add before and after the reported times, to get the query window.

    The archive is queried on exposure START. For a true mid-time t, the start
    is in [t - exptime/2, t]. If the start or end time was reported by mistake,
    the start can be anywhere in [t - exptime, t].
    """
    return (max_exptime_s + tol_s) / SECONDS_PER_DAY, tol_s / SECONDS_PER_DAY


def cluster_radius(max_region_deg: float, margin_deg: float) -> float:
    """The largest cluster radius whose padded region still fits in ``max_region_deg``."""
    return max(max_region_deg / 2.0 - margin_deg, 0.0)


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
    pad_before, pad_after = window_padding(
        adapter.max_exptime_s, settings.time_tolerance_for(obscode)
    )
    margin = settings.edge_margin_deg
    return [
        QueryGroup(
            obscode,
            sources,
            TimeWindow(
                start_mjd=c[0].mjd_utc - pad_before, end_mjd=c[-1].mjd_utc + pad_after
            ),
            region_of(c, margin),
            c,
        )
        for c in chunks
    ]


def _time_runs(
    obs: list[Observation], gap_days: float, max_span_days: float
) -> list[list[Observation]]:
    runs: list[list[Observation]] = []
    for o in sorted(obs, key=lambda o: o.mjd_utc):
        if (
            runs
            and o.mjd_utc - runs[-1][-1].mjd_utc <= gap_days
            and o.mjd_utc - runs[-1][0].mjd_utc <= max_span_days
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


def region_of(obs: list[Observation], margin_deg: float) -> SkyRegion:
    """The circle centred on the first observation that holds all of them, plus the margin.

    With the margin, the archive also returns an exposure whose edge is just
    outside a position. The core counts such a position as covered (README.md,
    rule 7), so a query without the margin could wrongly reject it.
    """
    ra0, dec0 = obs[0].ra_deg, obs[0].dec_deg
    radius = max(angular_separation_deg(ra0, dec0, o.ra_deg, o.dec_deg) for o in obs)
    return SkyRegion(ra_deg=ra0, dec_deg=dec0, radius_deg=radius + margin_deg)

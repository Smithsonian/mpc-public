"""Turn N observations into the fewest bounded archive queries.

Observations are grouped by obscode and source chain, then split into time
runs (a gap longer than ``night_gap_hours`` or a run longer than the adapter's
``max_window_days`` starts a new run), then clustered on the sky so that each
group's region fits within the adapter's ``max_region_deg``. Each group becomes
one adapter call. Many tracklets from one night and field share one call.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date

from astropy.time import Time

from archcheck.adapters.base import ArchiveAdapter
from archcheck.config import Settings
from archcheck.footprint import angular_separation_deg
from archcheck.models import Observation, SkyRegion, TimeWindow
from archcheck.registry import Registry, SourceEntry

SECONDS_PER_DAY = 86400.0


@dataclass
class QueryGroup:
    """One bounded question to ask each source in ``sources`` (authoritative first)."""

    obscode: str
    sources: tuple[SourceEntry, ...]
    window: TimeWindow
    region: SkyRegion
    observations: list[Observation]


@dataclass
class QueryPlan:
    """The groups to query, plus observations no source accepts."""

    groups: list[QueryGroup] = field(default_factory=list)
    not_accepted: list[Observation] = field(default_factory=list)
    registry_version: str = ""

    @property
    def n_groups(self) -> int:
        """Number of authoritative calls the plan needs (before splitting)."""
        return len(self.groups)


def obs_date(obs: Observation) -> date:
    """UTC calendar date of an observation."""
    return Time(obs.mjd_utc, format="mjd", scale="utc").to_datetime().date()  # type: ignore[no-any-return]


def build_plan(
    observations: Iterable[Observation],
    registry: Registry,
    adapter_classes: Mapping[str, type[ArchiveAdapter]],
    settings: Settings | None = None,
) -> QueryPlan:
    """Group observations into query groups.

    Args:
        observations: Every observation to check (any mix of obscodes and tracklets).
        registry: Source registry.
        adapter_classes: Adapter name -> class, used for each adapter's query limits.
        settings: Tolerances; defaults if None.
    """
    settings = settings or Settings()
    plan = QueryPlan(registry_version=registry.registry_version)
    by_chain: dict[tuple[str, tuple[SourceEntry, ...]], list[Observation]] = (
        defaultdict(list)
    )
    for obs in observations:
        sources = tuple(registry.accepted_sources(obs.obscode, obs_date(obs)))
        if not sources or sources[0].role != "authoritative":
            plan.not_accepted.append(obs)
            continue
        by_chain[(obs.obscode, sources)].append(obs)

    for (obscode, sources), obs_list in by_chain.items():
        if sources[0].adapter not in adapter_classes:
            raise KeyError(f"no adapter class registered for {sources[0].adapter}")
        # Groups are sized for the authoritative adapter. Fallbacks with smaller
        # limits are asked per sub-region by the executor, only when needed.
        auth = adapter_classes[sources[0].adapter]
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
                        settings.time_tolerance_s,
                    )
                )
    return plan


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
    """Greedy clusters whose members lie within ``max_radius_deg`` of a seed."""
    seeds: list[tuple[float, float, list[Observation]]] = []
    for o in obs:
        for ra, dec, members in seeds:
            if angular_separation_deg(ra, dec, o.ra_deg, o.dec_deg) <= max_radius_deg:
                members.append(o)
                break
        else:
            seeds.append((o.ra_deg, o.dec_deg, [o]))
    return [m for _, _, m in seeds]


def _group(
    obscode: str,
    sources: tuple[SourceEntry, ...],
    obs: list[Observation],
    max_exptime_s: float,
    tol_s: float,
) -> QueryGroup:
    ra0, dec0 = obs[0].ra_deg, obs[0].dec_deg
    radius = max(angular_separation_deg(ra0, dec0, o.ra_deg, o.dec_deg) for o in obs)
    t0 = min(o.mjd_utc for o in obs)
    t1 = max(o.mjd_utc for o in obs)
    # The archive is queried on exposure START. A true mid-time t has its start in
    # [t - exptime/2, t]; a mis-reported start or end time widens that to [t - exptime, t].
    pad_before = (max_exptime_s + tol_s) / SECONDS_PER_DAY
    pad_after = tol_s / SECONDS_PER_DAY
    window = TimeWindow(start_mjd=t0 - pad_before, end_mjd=t1 + pad_after)
    return QueryGroup(
        obscode,
        sources,
        window,
        SkyRegion(ra_deg=ra0, dec_deg=dec0, radius_deg=radius),
        obs,
    )

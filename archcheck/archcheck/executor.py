"""Run a QueryPlan against the sources: authoritative first, fallbacks only if it fails.

Policy (decided with the MPC, Dec 2026):

* When the authoritative archive can be asked, its answer decides.
* Fallbacks are called only for groups where the authoritative source could
  not be asked. This means it was unreachable, the API failed, or the
  credential failed. A fallback answer can only confirm. It can never reject.
* When a result reaches the row limit, the time window is split in two and
  each half is asked again. This can happen up to ``Settings.max_split_depth``
  times. After that, the group counts as an API failure.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    CredentialError,
    ResultTruncated,
    SourceUnavailable,
)
from archcheck.cache import ExposureCache
from archcheck.config import Settings
from archcheck.footprint import angular_separation_deg
from archcheck.models import Exposure, SkyRegion, SourceAttempt, TimeWindow
from archcheck.planner import QueryGroup, QueryPlan, sky_clusters
from archcheck.registry import SourceEntry


@dataclass
class SourceAnswer:
    """What one source said for one group. ``exposures`` is None if the call failed."""

    entry: SourceEntry
    attempt: SourceAttempt
    exposures: list[Exposure] | None


@dataclass
class GroupEvidence:
    """Everything the sources said about one group."""

    group: QueryGroup
    answers: list[SourceAnswer] = field(default_factory=list)

    @property
    def authoritative(self) -> SourceAnswer:
        """The authoritative source's answer. It is always asked first."""
        return self.answers[0]


@dataclass
class ExecutionResult:
    """Evidence for every group, plus the number of archive calls made."""

    plan: QueryPlan
    evidence: list[GroupEvidence]
    n_archive_calls: int


def execute(
    plan: QueryPlan,
    adapters: Mapping[str, ArchiveAdapter],
    settings: Settings | None = None,
    cache: ExposureCache | None = None,
) -> ExecutionResult:
    """Run every group in the plan.

    Args:
        plan: From :func:`archcheck.planner.build_plan`.
        adapters: Adapter name -> instance.
        settings: Tolerances. If None, the defaults are used.
        cache: Optional cache of earlier answers. Only successful answers are cached.
    """
    settings = settings or Settings()
    cache = cache if cache is not None else ExposureCache()
    calls_before = sum(a.http.n_requests for a in adapters.values())
    evidence = []
    for group in plan.groups:
        ev = GroupEvidence(group)
        for entry in group.sources:
            answer = _ask(entry, group, adapters, settings, cache)
            ev.answers.append(answer)
            if entry.role == "authoritative" and answer.exposures is not None:
                break  # the official archive answered, so do not ask the fallbacks
        evidence.append(ev)
    calls = sum(a.http.n_requests for a in adapters.values()) - calls_before
    return ExecutionResult(plan, evidence, calls)


def _ask(
    entry: SourceEntry,
    group: QueryGroup,
    adapters: Mapping[str, ArchiveAdapter],
    settings: Settings,
    cache: ExposureCache,
) -> SourceAnswer:
    adapter = adapters.get(entry.adapter)
    if adapter is None:
        attempt = SourceAttempt(
            source=entry.adapter,
            role=entry.role,
            outcome="skipped",
            detail="adapter not loaded",
        )
        return SourceAnswer(entry, attempt, None)
    key = (entry.adapter, group.obscode, group.window, group.region)
    cached = cache.get(key)
    if cached is not None:
        attempt = SourceAttempt(
            source=entry.adapter,
            role=entry.role,
            outcome="answered",
            n_exposures=len(cached),
            from_cache=True,
        )
        return SourceAnswer(entry, attempt, cached)
    try:
        exposures = _find_regions(adapter, group, settings.max_split_depth)
    except CredentialError as exc:
        return _failed(entry, "credential_failed", exc)
    except SourceUnavailable as exc:
        return _failed(entry, "unavailable", exc)
    except (ArchiveAPIError, ResultTruncated) as exc:
        return _failed(entry, "api_error", exc)
    cache.put(key, exposures)
    attempt = SourceAttempt(
        source=entry.adapter,
        role=entry.role,
        outcome="answered",
        n_exposures=len(exposures),
    )
    return SourceAnswer(entry, attempt, exposures)


def _find_regions(
    adapter: ArchiveAdapter, group: QueryGroup, depth: int
) -> list[Exposure]:
    """Ask once for the group.

    If the adapter's region limit is smaller than the group, ask once per sub-region.
    """
    if 2.0 * group.region.radius_deg <= adapter.max_region_deg:
        return _find_split(adapter, group, group.window, depth)
    seen: dict[tuple[str, str | None], Exposure] = {}
    for members in sky_clusters(group.observations, adapter.max_region_deg / 2.0):
        ra0, dec0 = members[0].ra_deg, members[0].dec_deg
        radius = max(
            angular_separation_deg(ra0, dec0, o.ra_deg, o.dec_deg) for o in members
        )
        sub = QueryGroup(
            group.obscode,
            group.sources,
            group.window,
            SkyRegion(ra_deg=ra0, dec_deg=dec0, radius_deg=radius),
            members,
        )
        for e in _find_split(adapter, sub, sub.window, depth):
            seen.setdefault((e.exposure_id, e.ccd), e)
    return list(seen.values())


def _find_split(
    adapter: ArchiveAdapter, group: QueryGroup, window: TimeWindow, depth: int
) -> list[Exposure]:
    try:
        return adapter.find_exposures(group.obscode, window, group.region)
    except ResultTruncated:
        if depth <= 0:
            raise
    mid = (window.start_mjd + window.end_mjd) / 2.0
    left = _find_split(
        adapter, group, TimeWindow(start_mjd=window.start_mjd, end_mjd=mid), depth - 1
    )
    right = _find_split(
        adapter, group, TimeWindow(start_mjd=mid, end_mjd=window.end_mjd), depth - 1
    )
    seen: dict[tuple[str, str | None], Exposure] = {}
    for e in left + right:
        seen.setdefault((e.exposure_id, e.ccd), e)
    return list(seen.values())


def _failed(entry: SourceEntry, outcome: str, exc: Exception) -> SourceAnswer:
    attempt = SourceAttempt(
        source=entry.adapter,
        role=entry.role,
        outcome=outcome,
        detail=f"{type(exc).__name__}: {exc}"[:300],
    )
    return SourceAnswer(entry, attempt, None)

"""Run a QueryPlan: ask the authoritative source, and the fallbacks only if it fails.

The rules for what the answers mean are in :mod:`archcheck.verdicts`. Here:

* A query that reaches the row limit is split in two by time, up to
  ``Settings.max_split_depth`` times. After that, it counts as an API failure.
* A fallback with smaller limits than the group is asked once per piece of
  the group: per sub-region, and per part of the time window. An answer for
  one sub-region is evidence only for that sub-region's observations.
* An API failure, even an unexpected exception or a row with an unreadable
  time, counts for that source and that group only. (The exposure times are
  converted to UTC here, inside the error handling.) A failure can lead to
  UNVERIFIED, never to REJECT. An unexpected exception is logged with its
  traceback.
* A source that is down, or that refuses the credential, is not asked again
  in the same batch. Its later groups get the same failure. Fallbacks are
  still asked for every group.
* No answer is cached. An archive can add an exposure to a past window later,
  so an old empty answer could wrongly reject a resubmission.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    CredentialError,
    ResultTruncated,
    SourceUnavailable,
)
from archcheck.config import Settings
from archcheck.models import Exposure, SourceAttempt, TimeWindow
from archcheck.planner import (
    QueryGroup,
    QueryPlan,
    cluster_radius,
    region_of,
    sky_clusters,
)
from archcheck.registry import SourceEntry
from archcheck.timing import ExposureTimes, exposure_times_many

log = logging.getLogger(__name__)

# After these outcomes, a source is not asked again in the same batch.
_TRIPS = ("unavailable", "credential_failed")


@dataclass
class SourceAnswer:
    """What one source said for one group. ``exposures`` is None if the call failed.

    ``times`` holds the UTC start and mid of each exposure, in the same order.
    ``evidence`` maps an obs_id to the indexes of the exposures from that
    observation's own query. It is None when one query covered the whole
    group, so every exposure is evidence for every observation.
    """

    entry: SourceEntry
    attempt: SourceAttempt
    exposures: list[Exposure] | None
    times: list[ExposureTimes] = field(default_factory=list)
    evidence: dict[str, list[int]] | None = None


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
) -> ExecutionResult:
    """Run every group in the plan.

    Args:
        plan: From :func:`archcheck.planner.build_plan`.
        adapters: Adapter name -> instance.
        settings: Tolerances. If None, the defaults are used.
    """
    settings = settings or Settings()
    calls_before = sum(a.http.n_requests for a in adapters.values())
    evidence = []
    tripped: dict[str, SourceAttempt] = {}
    for group in plan.groups:
        ev = GroupEvidence(group)
        for entry in group.sources:
            if entry.adapter in tripped:
                answer = _not_asked_again(entry, tripped[entry.adapter])
            else:
                answer = _ask(entry, group, adapters, settings)
                if answer.attempt.outcome in _TRIPS:
                    tripped[entry.adapter] = answer.attempt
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
    try:
        exposures, evidence = _find_regions(adapter, group, settings)
        times = _times(exposures)
    except CredentialError as exc:
        return _failed(entry, "credential_failed", exc)
    except SourceUnavailable as exc:
        return _failed(entry, "unavailable", exc)
    except (ArchiveAPIError, ResultTruncated) as exc:
        return _failed(entry, "api_error", exc)
    except Exception as exc:
        log.exception("%s raised an unexpected error", entry.adapter)
        return _failed(entry, "api_error", exc)
    attempt = SourceAttempt(
        source=entry.adapter,
        role=entry.role,
        outcome="answered",
        n_exposures=len(_unique(exposures)),
    )
    return SourceAnswer(entry, attempt, exposures, times=times, evidence=evidence)


def _times(exposures: list[Exposure]) -> list[ExposureTimes]:
    """Convert every exposure time to UTC. Raise ArchiveAPIError if one is not a number."""
    try:
        times = exposure_times_many(exposures)
    except ValueError as exc:
        raise ArchiveAPIError(f"an exposure time cannot be read: {exc}") from exc
    for e, t in zip(exposures, times, strict=True):
        if not (math.isfinite(t.start_tai_mjd) and math.isfinite(t.mid_tai_mjd)):
            raise ArchiveAPIError(
                f"{e.archive} {e.exposure_id}: time {e.time_native!r} is not a number"
            )
    return times


def _find_regions(
    adapter: ArchiveAdapter, group: QueryGroup, settings: Settings
) -> tuple[list[Exposure], dict[str, list[int]] | None]:
    """Ask once for the group, or once per piece if the adapter's limits are smaller.

    The pieces are sub-regions (``max_region_deg``) and parts of the time
    window (``max_window_days``). Return the exposures, and which of them
    came from each observation's own sub-region (None if there was one).
    """
    if 2.0 * group.region.radius_deg <= adapter.max_region_deg:
        return _find_windows(adapter, group, settings), None
    # An answer for one sub-region says nothing about another one. This
    # matters for a position lookup with no footprint, such as SSOIS (review
    # N1). See TODO.md, "separate records for each kind of archive answer".
    radius = cluster_radius(adapter.max_region_deg, settings.edge_margin_deg)
    exposures: list[Exposure] = []
    evidence: dict[str, list[int]] = {}
    for members in sky_clusters(group.observations, radius):
        sub = QueryGroup(
            group.obscode,
            group.sources,
            group.window,
            region_of(members, settings.edge_margin_deg),
            members,
        )
        found = _find_windows(adapter, sub, settings)
        own = list(range(len(exposures), len(exposures) + len(found)))
        exposures += found
        for o in members:
            evidence[o.obs_id] = own
    return exposures, evidence


def _find_windows(
    adapter: ArchiveAdapter, group: QueryGroup, settings: Settings
) -> list[Exposure]:
    """Ask for one region, once per part of the time window."""
    found: list[Exposure] = []
    for window in _pieces(group.window, adapter.max_window_days):
        found += _find_split(adapter, group, window, settings.max_split_depth)
    return _unique(found)


def _pieces(window: TimeWindow, max_days: float) -> list[TimeWindow]:
    """Split ``window`` into equal parts that are each at most ``max_days`` long."""
    length = window.end_mjd - window.start_mjd
    n = max(1, math.ceil(length / max_days - 1e-9))
    step = length / n
    return [
        TimeWindow(
            start_mjd=window.start_mjd + i * step,
            end_mjd=window.end_mjd if i == n - 1 else window.start_mjd + (i + 1) * step,
        )
        for i in range(n)
    ]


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
    return _unique(left + right)


def _unique(exposures: list[Exposure]) -> list[Exposure]:
    """Drop repeats of the same (exposure_id, ccd), keeping the first."""
    seen: dict[tuple[str, str | None], Exposure] = {}
    for e in exposures:
        seen.setdefault((e.exposure_id, e.ccd), e)
    return list(seen.values())


def _not_asked_again(entry: SourceEntry, first: SourceAttempt) -> SourceAnswer:
    attempt = SourceAttempt(
        source=entry.adapter,
        role=entry.role,
        outcome=first.outcome,
        detail=f"not asked again in this batch after: {first.detail}"[:300],
    )
    return SourceAnswer(entry, attempt, None)


def _failed(entry: SourceEntry, outcome: str, exc: Exception) -> SourceAnswer:
    attempt = SourceAttempt(
        source=entry.adapter,
        role=entry.role,
        outcome=outcome,
        detail=f"{type(exc).__name__}: {exc}"[:300],
    )
    return SourceAnswer(entry, attempt, None)

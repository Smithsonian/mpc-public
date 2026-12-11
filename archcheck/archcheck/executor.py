"""Run a QueryPlan against the sources: authoritative first, fallbacks only if it fails.

Policy (decided with the MPC, Dec 2026):

* When the authoritative archive can be asked, its answer decides.
* Fallbacks are called only for groups where the authoritative source could
  not be asked. This means it was unreachable, the API failed, or the
  credential failed. A fallback answer can only confirm. It can never reject.
* When a result reaches the row limit, the time window is split in two and
  each half is asked again. This can happen up to ``Settings.max_split_depth``
  times. After that, the group counts as an API failure.
* Any other failure of a source, even an unexpected exception, counts as an
  API failure. A failure can only lead to UNVERIFIED, never to REJECT.
* A detection source (``lookup = "id"``) is asked once per group, with the
  ``obsSubID`` of every observation in the group. Such a query is bounded by
  its IDs, so it is never split.
* The executor caches no answers. An archive can add an exposure to a past
  window later, so an old answer could wrongly reject a resubmission. A
  fallback adapter may keep its own cache (``cadc_ssois`` does), because a
  fallback answer can only confirm.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from archcheck.adapters.base import (
    ArchiveAdapter,
    CredentialError,
    ResultTruncated,
    SourceUnavailable,
)
from archcheck.config import Settings
from archcheck.models import Exposure, SourceAttempt, TimeWindow
from archcheck.planner import QueryGroup, QueryPlan, region_of, sky_clusters
from archcheck.registry import SourceEntry


@dataclass
class SourceAnswer:
    """What one source said for one group. ``exposures`` is None if the call failed."""

    entry: SourceEntry
    attempt: SourceAttempt
    exposures: list[Exposure] | None
    detections: bool = False  # True if the source looks up detections by ID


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
    for group in plan.groups:
        ev = GroupEvidence(group)
        for entry in group.sources:
            answer = _ask(entry, group, adapters, settings)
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
        if adapter.lookup == "id":
            ids = sorted({o.obs_sub_id for o in group.observations if o.obs_sub_id})
            exposures = adapter.find_exposures(
                group.obscode, group.window, group.region, ids
            )
        else:
            exposures = _find_regions(adapter, group, settings.max_split_depth)
    except CredentialError as exc:
        return _failed(entry, "credential_failed", exc)
    except SourceUnavailable as exc:
        return _failed(entry, "unavailable", exc)
    except Exception as exc:  # noqa: BLE001 (ArchiveAPIError, ResultTruncated, or a bug)
        return _failed(entry, "api_error", exc)
    attempt = SourceAttempt(
        source=entry.adapter,
        role=entry.role,
        outcome="answered",
        n_exposures=len(exposures),
    )
    return SourceAnswer(entry, attempt, exposures, adapter.lookup == "id")


def _find_regions(
    adapter: ArchiveAdapter, group: QueryGroup, depth: int
) -> list[Exposure]:
    """Ask once for the group.

    If the adapter's region limit is smaller than the group, ask once per sub-region.
    """
    if 2.0 * group.region.radius_deg <= adapter.max_region_deg:
        return _find_split(adapter, group, group.window, depth)
    found: list[Exposure] = []
    for members in sky_clusters(group.observations, adapter.max_region_deg / 2.0):
        sub = QueryGroup(
            group.obscode, group.sources, group.window, region_of(members), members
        )
        found += _find_split(adapter, sub, sub.window, depth)
    return _unique(found)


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


def _failed(entry: SourceEntry, outcome: str, exc: Exception) -> SourceAnswer:
    attempt = SourceAttempt(
        source=entry.adapter,
        role=entry.role,
        outcome=outcome,
        detail=f"{type(exc).__name__}: {exc}"[:300],
    )
    return SourceAnswer(entry, attempt, None)

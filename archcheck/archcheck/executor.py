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
* A fallback that is asked once per sub-region keeps the answers that
  worked when another sub-region's query fails. The observations of the
  failed sub-region get no confirmation. The authoritative source is
  never split by region (the planner sizes groups for it), and any failure
  in its answer fails the whole group.
* A source that refuses the credential is not asked again in the same
  batch. Nor is a source that is down (``SourceUnavailable``, for example a
  timeout) for the ``Settings.max_source_failures``-th time in the batch.
  Before that, a failure fails only its own query. The source's later groups
  get the same failure. Fallbacks are still asked for every group while
  the authoritative source is down.
* Fallbacks may make at most ``Settings.max_fallback_calls`` queries in one
  batch, all fallbacks together. After that, no fallback is asked, and the
  observations stay UNVERIFIED. This keeps a long outage of the official
  archive from sending thousands of queries to a fallback.
* Within the answer for one region, two rows for the same exposure and CCD
  must agree on time, exposure time and footprint. If they do not, the
  answer is an API failure. Otherwise the decision could depend on the order
  of the rows.
* An authoritative source must give exact times (``time_resolution_s`` of
  0). A time cut to whole seconds can only be used to confirm.
* A detection source (``route = "detection_id"``) is asked once per group, with the
  ``obsSubID`` of every observation in the group. Such a query is bounded by
  its IDs, so it is never split.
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
    unique_exposures,
)
from archcheck.config import Settings
from archcheck.footprint import ImageProjectionError, edge_distance_deg
from archcheck.models import Exposure, Route, SourceAttempt, TimeWindow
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


class SourceDown(SourceUnavailable):
    """The source was unavailable ``Settings.max_source_failures`` times in this batch."""


@dataclass
class _Health:
    """How often each source has been unavailable in this batch."""

    limit: int
    failures: dict[str, int] = field(default_factory=dict)

    def failed(self, source: str, exc: SourceUnavailable) -> SourceUnavailable:
        """Count one failure. Return ``exc``, or SourceDown at the limit."""
        if isinstance(exc, SourceDown):
            return exc
        n = self.failures[source] = self.failures.get(source, 0) + 1
        if n < self.limit:
            return exc
        return SourceDown(f"unavailable {n} times in this batch; last: {exc}")


class FallbackLimitReached(Exception):
    """The fallbacks have made ``Settings.max_fallback_calls`` queries in this batch."""


@dataclass
class _Budget:
    """How many more fallback queries this batch may make."""

    left: int

    def spend(self) -> None:
        if self.left <= 0:
            raise FallbackLimitReached(
                "the fallbacks reached their limit of queries for this batch"
                " (Settings.max_fallback_calls)"
            )
        self.left -= 1


# The exceptions that an adapter or the limits raise on purpose.
_KNOWN = (
    CredentialError,
    SourceUnavailable,
    ArchiveAPIError,
    ResultTruncated,
    FallbackLimitReached,
)


@dataclass
class SourceAnswer:
    """What one source said for one group. ``exposures`` is None if the call failed.

    ``times`` holds the UTC start and mid of each exposure, in the same order.
    ``evidence`` maps an obs_id to the indexes of the exposures from that
    observation's own query. It is None when one query covered the whole
    group, so every exposure is evidence for every observation. An
    observation whose own query failed is not in ``evidence``.
    ``trip`` is set when the source went down or refused the credential
    part of the way through, so it is not asked again in this batch.
    """

    entry: SourceEntry
    attempt: SourceAttempt
    exposures: list[Exposure] | None
    times: list[ExposureTimes] = field(default_factory=list)
    evidence: dict[str, list[int]] | None = None
    trip: SourceAttempt | None = None
    can_reject: bool = True
    route: Route = "exposure_search"  # how the source answers (models.Route)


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
    budget = _Budget(settings.max_fallback_calls)
    health = _Health(settings.max_source_failures)
    for group in plan.groups:
        ev = GroupEvidence(group)
        for entry in group.sources:
            if entry.adapter in tripped:
                answer = _not_asked_again(entry, tripped[entry.adapter])
            else:
                answer = _ask(entry, group, adapters, settings, budget, health)
                if answer.trip is not None:
                    tripped[entry.adapter] = answer.trip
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
    budget: _Budget,
    health: _Health,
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
    fallback = entry.role == "fallback"
    q = _Query(
        adapter, settings, budget if fallback else None, health, exact=not fallback
    )
    try:
        if adapter.route == "detection_id":
            exposures, times, evidence, partial = _find_ids(q, group)
        else:
            exposures, times, evidence, partial = _find_regions(q, group, fallback)
        # A failed WCS inversion is a failure of the archive evidence.
        # Check it while we can still record a failed attempt.
        for exp in exposures:
            fp = exp.coverage.footprint
            if fp is not None and fp.kind == "image":
                for obs in group.observations:
                    edge_distance_deg(fp, obs.ra_deg, obs.dec_deg)
    except (*_KNOWN, ImageProjectionError) as exc:
        failed = _failed(entry, _outcome(exc), exc)
        if isinstance(exc, (SourceDown, CredentialError)):
            failed.trip = failed.attempt
        return failed
    except Exception as exc:
        log.exception("%s raised an unexpected error", entry.adapter)
        return _failed(entry, "api_error", exc)
    attempt = SourceAttempt(
        source=entry.adapter,
        role=entry.role,
        outcome="answered",
        n_exposures=len({(e.exposure_id, e.ccd, e.source_id) for e in exposures}),
        detail=partial.detail if partial else "",
    )
    trip = None
    if partial and partial.stop is not None:
        trip = _failed(entry, _outcome(partial.stop), partial.stop).attempt
    return SourceAnswer(
        entry,
        attempt,
        exposures,
        times=times,
        evidence=evidence,
        trip=trip,
        can_reject=adapter.can_reject,
        route=adapter.route,
    )


def _outcome(exc: Exception) -> str:
    """The SourceAttempt outcome for an exception."""
    if isinstance(exc, CredentialError):
        return "credential_failed"
    if isinstance(exc, SourceUnavailable):
        return "unavailable"
    if isinstance(exc, FallbackLimitReached):
        return "skipped"
    return "api_error"


@dataclass
class _Query:
    """One adapter, with the settings and limits that apply to its queries."""

    adapter: ArchiveAdapter
    settings: Settings
    budget: _Budget | None  # None for the authoritative source: it has no limit
    health: _Health
    exact: bool  # True for the authoritative source: times must be exact


@dataclass
class _Partial:
    """Some sub-region queries of a fallback failed, and others worked."""

    detail: str
    stop: Exception | None  # set if the source went down or refused the credential


def _find_ids(
    q: _Query, group: QueryGroup
) -> tuple[list[Exposure], list[ExposureTimes], None, None]:
    """Ask a detection source once for the group, with every obsSubID.

    Each row names its own obsSubID (``source_id``), so every row is evidence
    for the whole group (``evidence`` is None).
    """
    ids = sorted({o.obs_sub_id for o in group.observations if o.obs_sub_id})
    if q.budget is not None:
        q.budget.spend()
    found = q.adapter.find_exposures(group.obscode, group.window, group.region, ids)
    found = _checked(q, found)
    return found, _times(found), None, None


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
    q: _Query, group: QueryGroup, partial: bool
) -> tuple[
    list[Exposure], list[ExposureTimes], dict[str, list[int]] | None, _Partial | None
]:
    """Ask once for the group, or once per piece if the adapter's limits are smaller.

    The pieces are sub-regions (``max_region_deg``) and parts of the time
    window (``max_window_days``). Return the exposures, their times, which of
    them came from each observation's own sub-region (None if there was one
    region), and what failed. With ``partial`` (for a fallback), a failed
    sub-region loses only its own observations' evidence.
    """
    if 2.0 * group.region.radius_deg <= q.adapter.max_region_deg:
        whole = _find_windows(q, group)
        return whole, _times(whole), None, None
    # An answer for one sub-region says nothing about another one. This
    # matters for a position lookup with no footprint, such as SSOIS (review
    # N1). See TODO.md, "separate records for each kind of archive answer".
    settings = q.settings
    radius = cluster_radius(q.adapter.max_region_deg, settings.edge_margin_deg)
    exposures: list[Exposure] = []
    times: list[ExposureTimes] = []
    evidence: dict[str, list[int]] = {}
    failures: list[Exception] = []
    stop: Exception | None = None
    n_ok = 0
    clusters = sky_clusters(group.observations, radius)
    for members in clusters:
        if stop is not None:
            break
        sub = QueryGroup(
            group.obscode,
            group.sources,
            group.window,
            region_of(members, settings.edge_margin_deg),
            members,
        )
        try:
            found = _find_windows(q, sub)
            found_times = _times(found)
        except Exception as exc:
            if not partial:
                raise
            failures.append(exc)
            if isinstance(exc, (SourceDown, CredentialError, FallbackLimitReached)):
                stop = exc
            elif not isinstance(exc, _KNOWN):
                log.exception("%s raised an unexpected error", q.adapter.name)
            continue
        n_ok += 1
        own = list(range(len(exposures), len(exposures) + len(found)))
        exposures += found
        times += found_times
        for o in members:
            evidence[o.obs_id] = own
    # Rows from different sub-regions are not compared. Each observation uses
    # only its own sub-region's rows, and a position lookup gives the same
    # image a different footprint for each position.
    if not failures:
        return exposures, times, evidence, None
    if not evidence:
        raise stop if stop is not None else failures[0]
    first = failures[0]
    n_failed = len(clusters) - n_ok
    detail = (
        f"{n_failed} of {len(clusters)} sub-region queries got no answer;"
        f" first problem: {type(first).__name__}: {first}"
    )[:300]
    # A source that tripped is not asked again. The budget is shared, so it
    # is not a reason to stop asking this source in later groups by itself.
    trip = stop if isinstance(stop, (SourceDown, CredentialError)) else None
    return exposures, times, evidence, _Partial(detail, trip)


def _find_windows(q: _Query, group: QueryGroup) -> list[Exposure]:
    """Ask for one region, once per part of the time window."""
    found: list[Exposure] = []
    for window in _pieces(group.window, q.adapter.planned_window_days()):
        found += _find_split(q, group, window, q.settings.max_split_depth)
    return _checked(q, found)


def _checked(q: _Query, found: list[Exposure]) -> list[Exposure]:
    """Merge repeated rows, and refuse cut times from an authoritative source."""
    found = unique_exposures(found)
    if q.exact:
        for e in found:
            if e.time_resolution_s > 0:
                raise ArchiveAPIError(
                    f"{e.archive} {e.exposure_id}: an authoritative source must give"
                    f" exact times, but this one is cut to {e.time_resolution_s:g} s"
                )
    return found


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
    q: _Query, group: QueryGroup, window: TimeWindow, depth: int
) -> list[Exposure]:
    if q.budget is not None:
        q.budget.spend()
    try:
        return q.adapter.find_exposures(group.obscode, window, group.region)
    except SourceUnavailable as exc:
        raise q.health.failed(q.adapter.name, exc) from exc
    except ResultTruncated:
        if depth <= 0:
            raise
    mid = (window.start_mjd + window.end_mjd) / 2.0
    left = _find_split(
        q, group, TimeWindow(start_mjd=window.start_mjd, end_mjd=mid), depth - 1
    )
    right = _find_split(
        q, group, TimeWindow(start_mjd=mid, end_mjd=window.end_mjd), depth - 1
    )
    return unique_exposures(left + right)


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

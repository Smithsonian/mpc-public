"""Part A decision rules, and the combined results for tracklets and batches.

This module is MPC policy, and the one place where the rules are written in
full. README.md gives the same rules in plain language. Adapters never import
this module.

* An observation with no active authoritative source for its obscode and
  date gives NOT_CHECKABLE: NO_ADAPTER, OUT_OF_COVERAGE or NOT_VALIDATED.
* If the authoritative archive answered, the first case that applies gives
  the result:
    - an exposure covers the position and its UTC mid-time matches: PASS / MID_MATCH;
    - a covering exposure's start or end matches: REJECT / START_TIME or END_TIME;
    - a covering exposure was open at the reported time: REJECT / TIME_MISMATCH;
    - in every other case: REJECT / NO_EXPOSURE. There is no allowance for
      ingest lag (the delay before new data appear in the archive).
* An authoritative source whose registry entry does not say
  ``covers_all_telescopes`` can only confirm. Instead of REJECT, its result
  is UNVERIFIED / INCONCLUSIVE, with the same match and hint. At a shared
  site, another telescope may have taken the observation.
* If the authoritative archive could not be asked, a MID match from a fallback
  gives PASS. Anything else is UNVERIFIED (SOURCE_DOWN, API_ERROR or
  CREDENTIAL_FAILED). If a fallback finds nothing, this never counts against
  the observation.
* A fallback whose times are cut (``time_resolution_s`` > 0) confirms only if
  the reported time matches every possible true mid-time. For example, SSOIS
  gives 08:08:12 for a true mid-time anywhere from 08:08:12.0 to 08:08:13.0.
* Each result records ``coverage_level`` from the matched exposure: "field"
  or "detector".

A fallback can only be wrong by giving a false PASS. Each fallback's adapter
must keep that risk small.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from archcheck._version import __version__
from archcheck.config import Settings
from archcheck.executor import ExecutionResult, GroupEvidence, SourceAnswer
from archcheck.footprint import contains
from archcheck.models import (
    Decision,
    Exposure,
    ExposureMatch,
    Observation,
    ObservationResult,
    Reason,
    TimeMatch,
    Tracklet,
    TrackletResult,
)
from archcheck.timing import (
    TOLERANCE_GUARD_S,
    ExposureTimes,
    classify,
    timescale_hint,
    utc_mjd_to_tai_mjd,
)

_RANK = {
    TimeMatch.MID: 0,
    TimeMatch.START: 1,
    TimeMatch.END: 2,
    TimeMatch.IN_WINDOW: 3,
    TimeMatch.OUTSIDE: 4,
}
_REASON = {
    TimeMatch.MID: (Decision.PASS, Reason.MID_MATCH),
    TimeMatch.START: (Decision.REJECT, Reason.START_TIME),
    TimeMatch.END: (Decision.REJECT, Reason.END_TIME),
    TimeMatch.IN_WINDOW: (Decision.REJECT, Reason.TIME_MISMATCH),
    TimeMatch.OUTSIDE: (Decision.REJECT, Reason.NO_EXPOSURE),
}
_FAILURE = {
    "unavailable": Reason.SOURCE_DOWN,
    "api_error": Reason.API_ERROR,
    "credential_failed": Reason.CREDENTIAL_FAILED,
    "skipped": Reason.SOURCE_DOWN,
}

Timed = Sequence[tuple[Exposure, ExposureTimes]]


def with_times(answer: SourceAnswer) -> list[tuple[Exposure, ExposureTimes]]:
    """Pair each exposure with its UTC start and mid (converted by the executor)."""
    return list(zip(answer.exposures or [], answer.times, strict=True))


def evidence_for(
    obs: Observation, answer: SourceAnswer, timed: Timed
) -> list[tuple[Exposure, ExposureTimes]]:
    """The exposures from ``obs``'s own query. ``timed`` is ``with_times(answer)``."""
    if answer.evidence is None:
        return list(timed)
    return [timed[i] for i in answer.evidence.get(obs.obs_id, [])]


def best_match(
    obs: Observation, timed: Timed, settings: Settings
) -> ExposureMatch | None:
    """Return the covering exposure that best explains the reported time.

    "Best" means the best time match (MID, then START, END, IN_WINDOW, OUTSIDE),
    then the smallest offset from the mid-time, then the exposure ID and CCD,
    so the result does not depend on the order of the archive's rows. Return
    None if no exposure covers the position.

    The exposures are sorted by time first. The footprint test, which costs
    more, then runs only until the first covering exposure is found. A MID
    match that is not certain for every possible true time (``_certain``) is
    passed over.
    """
    reported_tai = utc_mjd_to_tai_mjd(obs.mjd_utc)
    ranked = []
    for exp, t in timed:
        match, offset = classify(reported_tai, t, settings.time_tolerance_s)
        key = (_RANK[match], abs(offset), exp.exposure_id, exp.ccd or "")
        ranked.append((key, exp, t, match, offset))
    ranked.sort(key=lambda r: r[0])
    for _, exp, t, match, offset in ranked:
        covered, edge = contains(
            exp.footprint, obs.ra_deg, obs.dec_deg, settings.edge_margin_deg
        )
        if covered:
            candidate = ExposureMatch(
                exposure=exp,
                mid_utc=t.mid_utc,
                start_utc=t.start_utc,
                time_match=match,
                offset_from_mid_s=offset,
                edge_distance_deg=edge,
            )
            # A cut time (a fallback only) may not be a certain MID match.
            # Then another exposure may still be one.
            if match is TimeMatch.MID and not _certain(candidate, settings):
                continue
            return candidate
    return None


def decide_group(
    ev: GroupEvidence, settings: Settings, stamp: dict[str, Any], retry_after: str
) -> list[ObservationResult]:
    """Apply the Part A rules to every observation in one group.

    ``stamp`` holds the fields that every result carries: versions, check time
    and tolerances.
    """
    stamp = {**stamp, "query_window": ev.group.window, "query_region": ev.group.region}
    attempts = tuple(a.attempt for a in ev.answers)
    auth = ev.authoritative
    out = []
    if auth.exposures is not None:
        timed = with_times(auth)
        for obs in ev.group.observations:
            m = best_match(obs, evidence_for(obs, auth, timed), settings)
            decision, reason = _REASON[m.time_match if m else TimeMatch.OUTSIDE]
            hint = ""
            if m and decision is Decision.REJECT:
                hint = timescale_hint(
                    m.offset_from_mid_s, obs.mjd_utc, settings.time_tolerance_s
                )
            if decision is Decision.REJECT and not auth.entry.covers_all_telescopes:
                decision, reason = Decision.UNVERIFIED, Reason.INCONCLUSIVE
                limited = (
                    f"{auth.entry.adapter} may not hold every telescope that"
                    f" reports under {obs.obscode}, so it can only confirm."
                )
                hint = f"{limited} {hint}" if hint else limited
            out.append(
                _result(
                    obs,
                    decision,
                    reason,
                    stamp,
                    attempts=attempts,
                    decided_by=auth.entry.adapter,
                    match=m,
                    coverage_level=m.exposure.coverage_level if m else None,
                    hint=hint,
                )
            )
        return out
    fallbacks = [
        (ans, with_times(ans)) for ans in ev.answers[1:] if ans.exposures is not None
    ]
    for obs in ev.group.observations:
        confirmed = _confirm(obs, fallbacks, settings)
        if confirmed:
            out.append(
                _result(
                    obs,
                    Decision.PASS,
                    Reason.MID_MATCH,
                    stamp,
                    attempts=attempts,
                    decided_by=confirmed[0],
                    match=confirmed[1],
                    coverage_level=confirmed[1].exposure.coverage_level,
                    hint="confirmed by a fallback while the authoritative archive was unavailable",
                )
            )
        else:
            reason = _FAILURE[auth.attempt.outcome]
            out.append(
                _result(
                    obs,
                    Decision.UNVERIFIED,
                    reason,
                    stamp,
                    attempts=attempts,
                    retry_after=retry_after,
                )
            )
    return out


def _confirm(
    obs: Observation,
    fallbacks: Sequence[tuple[SourceAnswer, Timed]],
    settings: Settings,
) -> tuple[str, ExposureMatch] | None:
    """Return the first fallback whose best match is a certain MID match, or None."""
    for answer, timed in fallbacks:
        m = best_match(obs, evidence_for(obs, answer, timed), settings)
        if m and m.time_match is TimeMatch.MID and _certain(m, settings):
            return answer.entry.adapter, m
    return None


def _certain(m: ExposureMatch, settings: Settings) -> bool:
    """True if the MID match holds for every possible true mid-time.

    The archive time may be cut (``time_resolution_s``). Then the true
    mid-time is up to that much later, and the true offset is up to that
    much smaller than ``offset_from_mid_s``.
    """
    limit = settings.time_tolerance_s + TOLERANCE_GUARD_S
    smallest = m.offset_from_mid_s - m.exposure.time_resolution_s
    return abs(m.offset_from_mid_s) <= limit and abs(smallest) <= limit


def _result(
    obs: Observation,
    decision: Decision,
    reason: Reason,
    stamp: dict[str, Any],
    **fields: Any,
) -> ObservationResult:
    return ObservationResult(
        obs_id=obs.obs_id,
        obscode=obs.obscode,
        mjd_utc=obs.mjd_utc,
        ra_deg=obs.ra_deg,
        dec_deg=obs.dec_deg,
        decision=decision,
        reason=reason,
        **stamp,
        **fields,
    )


def decide(
    result: ExecutionResult,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> dict[str, ObservationResult]:
    """Decide every observation in an executed plan. Return a mapping obs_id -> result."""
    settings = settings or Settings()
    now = now or datetime.now(UTC)
    stamp = {
        "registry_version": result.plan.registry_version,
        "package_version": __version__,
        "checked_at": now.isoformat(),
        "time_tolerance_s": settings.time_tolerance_s,
        "edge_margin_deg": settings.edge_margin_deg,
    }
    retry_after = (now + timedelta(hours=settings.retry_after_hours)).isoformat()
    out: dict[str, ObservationResult] = {}
    for obs, reason in result.plan.not_checkable:
        out[obs.obs_id] = _result(
            obs, Decision.NOT_CHECKABLE, reason, stamp, hint=_NOT_CHECKABLE_HINT[reason]
        )
    for ev in result.evidence:
        for r in decide_group(ev, settings, stamp, retry_after):
            out[r.obs_id] = r
    return out


_NOT_CHECKABLE_HINT = {
    Reason.NO_ADAPTER: (
        "archcheck has no adapter for this obscode's archive yet."
        " README.md explains how to help write one"
    ),
    Reason.OUT_OF_COVERAGE: (
        "the observation date is outside the dates that the archive for this"
        " obscode covers"
    ),
    Reason.NOT_VALIDATED: (
        "the adapter for this obscode's archive is built but not yet validated"
    ),
}


def roll_up_tracklet(
    tracklet: Tracklet, results: dict[str, ObservationResult]
) -> TrackletResult:
    """Combine the observation results into one tracklet decision.

    The first rule that applies gives the decision:

    1. PASS if every observation passes.
    2. REJECT if any observation is rejected.
    3. UNVERIFIED if any observation is unverified, so that the retry is not lost.
    4. NOT_CHECKABLE in every other case.
    """
    obs_results = tuple(results[o.obs_id] for o in tracklet.observations)
    decisions = {r.decision for r in obs_results}
    if decisions == {Decision.PASS}:
        decision = Decision.PASS
    elif Decision.REJECT in decisions:
        decision = Decision.REJECT
    elif Decision.UNVERIFIED in decisions:
        decision = Decision.UNVERIFIED
    else:
        decision = Decision.NOT_CHECKABLE
    return TrackletResult(
        submission_id=tracklet.submission_id,
        tracklet_id=tracklet.tracklet_id,
        obscode=tracklet.obscode,
        decision=decision,
        observations=obs_results,
    )


def count_decisions(tracklets: Iterable[TrackletResult]) -> dict[str, int]:
    """Counts of tracklet decisions, for a batch summary."""
    c: Counter[str] = Counter(t.decision.value for t in tracklets)
    return {d.value: c.get(d.value, 0) for d in Decision}

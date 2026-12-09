"""Part A decision rules and roll-ups. This is MPC policy; adapters never import it.

Rules (decided with the MPC, Dec 2026):

* No active source for the obscode and date: NOT_ACCEPTED.
* The authoritative archive answered:
    - an exposure covers the position and its UTC mid-time matches: PASS / MID_MATCH;
    - otherwise a covering exposure whose start or end matches: REJECT / START_TIME or END_TIME;
    - otherwise a covering exposure that was open at the reported time: REJECT / TIME_MISMATCH;
    - otherwise: REJECT / NO_EXPOSURE. No allowance for ingest lag.
* The authoritative archive could not be asked: a fallback MID match gives PASS;
  anything else is UNVERIFIED (SOURCE_DOWN, API_ERROR or CREDENTIAL_FAILED).
  A fallback's miss never counts against the observation.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from archcheck import __version__
from archcheck.config import Settings
from archcheck.executor import ExecutionResult, GroupEvidence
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
    ExposureTimes,
    classify,
    exposure_times,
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


def best_match(
    obs: Observation,
    exposures: Iterable[Exposure],
    settings: Settings,
    _times: dict[int, ExposureTimes] | None = None,
) -> ExposureMatch | None:
    """The covering exposure that best explains the reported time, or None if none covers the position."""
    times_cache = _times if _times is not None else {}
    reported_tai = utc_mjd_to_tai_mjd(obs.mjd_utc)
    best: tuple[tuple[int, float], ExposureMatch] | None = None
    for exp in exposures:
        covered, edge = contains(
            exp.footprint, obs.ra_deg, obs.dec_deg, settings.edge_margin_deg
        )
        if not covered:
            continue
        t = times_cache.get(id(exp))
        if t is None:
            t = times_cache[id(exp)] = exposure_times(exp)
        match, offset = classify(reported_tai, t, settings.time_tolerance_s)
        m = ExposureMatch(
            exposure=exp,
            mid_utc=t.mid_utc,
            start_utc=t.start_utc,
            time_match=match,
            offset_from_mid_s=offset,
            edge_distance_deg=edge,
        )
        key = (_RANK[match], abs(offset))
        if best is None or key < best[0]:
            best = (key, m)
    return best[1] if best else None


def decide_group(
    ev: GroupEvidence, settings: Settings, stamp: dict[str, str], retry_after: str
) -> list[ObservationResult]:
    """Apply the Part A rules to every observation in one group."""
    attempts = tuple(a.attempt for a in ev.answers)
    auth = ev.authoritative
    times: dict[int, ExposureTimes] = {}
    out = []
    for obs in ev.group.observations:
        if auth.exposures is not None:
            m = best_match(obs, auth.exposures, settings, times)
            match_type = m.time_match if m else TimeMatch.OUTSIDE
            decision, reason = _REASON[match_type]
            hint = ""
            if m and decision is Decision.REJECT:
                hint = timescale_hint(
                    m.offset_from_mid_s, obs.mjd_utc, settings.time_tolerance_s
                )
            out.append(
                ObservationResult(
                    obs_id=obs.obs_id,
                    obscode=obs.obscode,
                    decision=decision,
                    reason=reason,
                    decided_by=auth.entry.adapter,
                    match=m,
                    attempts=attempts,
                    hint=hint,
                    **stamp,
                )
            )
            continue
        confirmed = None
        for ans in ev.answers[1:]:
            if ans.exposures is None:
                continue
            m = best_match(obs, ans.exposures, settings, times)
            if m and m.time_match is TimeMatch.MID:
                confirmed = (ans.entry.adapter, m)
                break
        if confirmed:
            out.append(
                ObservationResult(
                    obs_id=obs.obs_id,
                    obscode=obs.obscode,
                    decision=Decision.PASS,
                    reason=Reason.MID_MATCH,
                    decided_by=confirmed[0],
                    match=confirmed[1],
                    attempts=attempts,
                    hint="confirmed by a fallback while the authoritative archive was unavailable",
                    **stamp,
                )
            )
        else:
            out.append(
                ObservationResult(
                    obs_id=obs.obs_id,
                    obscode=obs.obscode,
                    decision=Decision.UNVERIFIED,
                    reason=_FAILURE[auth.attempt.outcome],
                    attempts=attempts,
                    retry_after=retry_after,
                    **stamp,
                )
            )
    return out


def decide(
    result: ExecutionResult,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> dict[str, ObservationResult]:
    """Decide every observation in an executed plan. Returns obs_id -> result."""
    settings = settings or Settings()
    now = now or datetime.now(UTC)
    stamp = {
        "registry_version": result.plan.registry_version,
        "package_version": __version__,
        "checked_at": now.isoformat(),
    }
    retry_after = (now + timedelta(hours=settings.retry_after_hours)).isoformat()
    out: dict[str, ObservationResult] = {}
    for obs in result.plan.not_accepted:
        out[obs.obs_id] = ObservationResult(
            obs_id=obs.obs_id,
            obscode=obs.obscode,
            decision=Decision.NOT_ACCEPTED,
            reason=Reason.NOT_ACCEPTED,
            hint="no public archive with an archcheck adapter is registered for this obscode and date",
            **stamp,
        )
    for ev in result.evidence:
        for r in decide_group(ev, settings, stamp, retry_after):
            out[r.obs_id] = r
    return out


def roll_up_tracklet(
    tracklet: Tracklet, results: dict[str, ObservationResult]
) -> TrackletResult:
    """PASS only if every observation passes; REJECT if any is rejected; then NOT_ACCEPTED; else UNVERIFIED."""
    obs_results = tuple(results[o.obs_id] for o in tracklet.observations)
    decisions = {r.decision for r in obs_results}
    if decisions == {Decision.PASS}:
        decision = Decision.PASS
    elif Decision.REJECT in decisions:
        decision = Decision.REJECT
    elif Decision.NOT_ACCEPTED in decisions:
        decision = Decision.NOT_ACCEPTED
    else:
        decision = Decision.UNVERIFIED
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

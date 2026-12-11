"""Part A decision rules, and the combined results for tracklets and batches.

This module is MPC policy. Adapters never import it.

Rules (decided with the MPC, Dec 2026):

* Routing comes first. Routing uses the registry rules on obscode + program
  code + observation date + age at receipt.
    - An ``exempt`` rule gives EXEMPT.
    - A ``not_accepted`` rule gives NOT_ACCEPTED. So does a case with no
      matching rule, or with no active authoritative source for the date.
    - Every result records the id of the matched rule in ``route``.
* If the authoritative archive answered, the first case that applies gives
  the result:
    - an exposure covers the position and its UTC mid-time matches: PASS / MID_MATCH;
    - a covering exposure's start or end matches: REJECT / START_TIME or END_TIME;
    - a covering exposure was open at the reported time: REJECT / TIME_MISMATCH;
    - in every other case: REJECT / NO_EXPOSURE. There is no allowance for
      ingest lag (the delay before new data appear in the archive).
* A detection source (for example the Rubin PPDB) is asked for the detection
  with the ID that the submitter quoted (ADES ``obsSubID``). It is judged
  like an exposure, with three differences:
    - only the detection with that ID can match, and only if the archive has
      not withdrawn it;
    - its "footprint" is its position, and the reported position must lie
      within the obscode's detection tolerance of it
      (``Settings.detection_margin_for``);
    - if no detection matches: REJECT / NO_DETECTION. If the detection
      matches but its time does not: REJECT / TIME_MISMATCH.
  A PASS from a detection source shows that the exposure exists (Part A) and
  that a source was measured in it at that position (Part B).
* If the authoritative archive could not be asked, a MID match from a fallback
  gives PASS. Anything else is UNVERIFIED (SOURCE_DOWN, API_ERROR or
  CREDENTIAL_FAILED). If a fallback finds nothing, this never counts against
  the observation.

A fallback can only be wrong by giving a false PASS. Each fallback's adapter
must keep that risk small. For example, ``cadc_ssois`` sends one query for
each reported position, so an image only confirms the position that SSOIS
says it contains.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from archcheck._version import __version__
from archcheck.config import Settings
from archcheck.executor import ExecutionResult, GroupEvidence
from archcheck.footprint import angular_separation_deg, contains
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
from archcheck.registry import Route
from archcheck.timing import (
    ExposureTimes,
    classify,
    exposure_times_many,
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


def with_times(exposures: Sequence[Exposure]) -> list[tuple[Exposure, ExposureTimes]]:
    """Pair each exposure with its UTC start and mid, converted in one call."""
    return list(zip(exposures, exposure_times_many(exposures), strict=True))


def best_match(
    obs: Observation, timed: Timed, settings: Settings
) -> ExposureMatch | None:
    """Return the covering exposure that best explains the reported time.

    "Best" means the best time match (MID, then START, END, IN_WINDOW, OUTSIDE),
    then the smallest offset from the mid-time. Return None if no exposure
    covers the position.

    The exposures are sorted by time first. The footprint test, which costs
    more, then runs only until the first covering exposure is found.

    A detection (``source_id`` set) can only match the observation that quotes
    its ID, and only within the obscode's detection tolerance. A withdrawn
    exposure or detection never matches.
    """
    reported_tai = utc_mjd_to_tai_mjd(obs.mjd_utc)
    time_tol = settings.time_tolerance_for(obs.obscode)
    ranked = []
    for i, (exp, t) in enumerate(timed):
        if exp.withdrawn or exp.source_id not in (None, obs.obs_sub_id):
            continue
        match, offset = classify(reported_tai, t, time_tol)
        ranked.append(((_RANK[match], abs(offset), i), exp, t, match, offset))
    ranked.sort(key=lambda r: r[0])
    for _, exp, t, match, offset in ranked:
        margin = (
            settings.edge_margin_deg
            if exp.source_id is None
            else settings.detection_margin_for(obs.obscode)
        )
        covered, edge = contains(exp.footprint, obs.ra_deg, obs.dec_deg, margin)
        if covered:
            return ExposureMatch(
                exposure=exp,
                mid_utc=t.mid_utc,
                start_utc=t.start_utc,
                time_match=match,
                offset_from_mid_s=offset,
                edge_distance_deg=edge,
            )
    return None


Stamp = Callable[[Observation], dict[str, Any]]


def decide_group(
    ev: GroupEvidence, settings: Settings, stamp: Stamp, retry_after: str
) -> list[ObservationResult]:
    """Apply the Part A rules to every observation in one group.

    ``stamp`` gives the fields that every result of an observation carries:
    versions, check time and route.
    """
    attempts = tuple(a.attempt for a in ev.answers)
    auth = ev.authoritative
    out = []
    if auth.exposures is not None:
        timed = with_times(auth.exposures)
        for obs in ev.group.observations:
            m = best_match(obs, timed, settings)
            decision, reason = _REASON[m.time_match if m else TimeMatch.OUTSIDE]
            hint = ""
            if m and decision is Decision.REJECT:
                hint = timescale_hint(
                    m.offset_from_mid_s,
                    obs.mjd_utc,
                    settings.time_tolerance_for(obs.obscode),
                )
            if auth.detections and m is None:
                reason = Reason.NO_DETECTION
                hint = _detection_hint(obs, auth.exposures)
            elif auth.detections and m and m.time_match is TimeMatch.OUTSIDE:
                reason = Reason.TIME_MISMATCH
            out.append(
                _result(
                    obs,
                    decision,
                    reason,
                    stamp(obs),
                    attempts=attempts,
                    decided_by=auth.entry.adapter,
                    match=m,
                    hint=hint,
                )
            )
        return out
    fallbacks = [
        (ans.entry.adapter, with_times(ans.exposures))
        for ans in ev.answers[1:]
        if ans.exposures is not None
    ]
    for obs in ev.group.observations:
        confirmed = _confirm(obs, fallbacks, settings)
        if confirmed:
            out.append(
                _result(
                    obs,
                    Decision.PASS,
                    Reason.MID_MATCH,
                    stamp(obs),
                    attempts=attempts,
                    decided_by=confirmed[0],
                    match=confirmed[1],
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
                    stamp(obs),
                    attempts=attempts,
                    retry_after=retry_after,
                )
            )
    return out


def _detection_hint(obs: Observation, exposures: Sequence[Exposure]) -> str:
    """Say why no detection matched the observation."""
    if not obs.obs_sub_id:
        return "no obsSubID was given; this source can only look up detections by ID"
    found = [e for e in exposures if e.source_id == obs.obs_sub_id]
    if not found:
        return f"the archive has no detection with ID {obs.obs_sub_id}"
    live = [e for e in found if not e.withdrawn]
    if not live:
        return f"the archive has withdrawn detection {obs.obs_sub_id}"
    center = live[0].footprint.center or (float("nan"), float("nan"))
    sep = angular_separation_deg(center[0], center[1], obs.ra_deg, obs.dec_deg)
    return (
        f"detection {obs.obs_sub_id} is {sep * 3600:.2f} arcsec"
        " from the reported position"
    )


def _confirm(
    obs: Observation, fallbacks: Sequence[tuple[str, Timed]], settings: Settings
) -> tuple[str, ExposureMatch] | None:
    """Return the first fallback whose best match is a MID match, or None."""
    for adapter, timed in fallbacks:
        m = best_match(obs, timed, settings)
        if m and m.time_match is TimeMatch.MID:
            return adapter, m
    return None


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
    routes = result.plan.routes
    base = {
        "registry_version": result.plan.registry_version,
        "package_version": __version__,
        "checked_at": now.isoformat(),
    }

    def stamp(obs: Observation) -> dict[str, Any]:
        route = routes.get(obs.obs_id)
        return {**base, "route": route.rule_id if route else None}

    retry_after = (now + timedelta(hours=settings.retry_after_hours)).isoformat()
    out: dict[str, ObservationResult] = {}
    for obs in result.plan.exempt:
        rule = routes[obs.obs_id].rule
        out[obs.obs_id] = _result(
            obs,
            Decision.EXEMPT,
            Reason.EXEMPT,
            stamp(obs),
            hint=rule.note if rule else "",
        )
    for obs in result.plan.not_accepted:
        hint, resubmit_after = _not_accepted_hint(routes.get(obs.obs_id))
        out[obs.obs_id] = _result(
            obs,
            Decision.NOT_ACCEPTED,
            Reason.NOT_ACCEPTED,
            stamp(obs),
            hint=hint,
            resubmit_after=resubmit_after,
        )
    for ev in result.evidence:
        for r in decide_group(ev, settings, stamp, retry_after):
            out[r.obs_id] = r
    return out


def _not_accepted_hint(route: Route | None) -> tuple[str, str | None]:
    if route is None or route.rule is None:
        return "no routing rule accepts this obscode, program code and date", None
    if route.rule.action == "not_accepted":
        hint = route.rule.note or "this obscode, program code and date are not accepted"
        when = route.resubmit_after.isoformat() if route.resubmit_after else None
        if when:
            hint += f"; the data can be checked once they are archived, after {when}"
        return hint, when
    return (
        "no public archive with an archcheck adapter is registered for this obscode and date",
        None,
    )


def roll_up_tracklet(
    tracklet: Tracklet, results: dict[str, ObservationResult]
) -> TrackletResult:
    """Combine the observation results into one tracklet decision.

    The first rule that applies gives the decision:

    1. EXEMPT if every observation is exempt.
    2. PASS if every observation passes or is exempt.
    3. REJECT if any observation is rejected.
    4. NOT_ACCEPTED if any observation is not accepted.
    5. UNVERIFIED in every other case.
    """
    obs_results = tuple(results[o.obs_id] for o in tracklet.observations)
    decisions = {r.decision for r in obs_results}
    if decisions == {Decision.EXEMPT}:
        decision = Decision.EXEMPT
    elif decisions <= {Decision.PASS, Decision.EXEMPT}:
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

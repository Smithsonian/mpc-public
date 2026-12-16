"""Part A decision rules, and the combined results for tracklets and batches.

This module is MPC policy, and the one place where the rules are written in
full. README.md gives the same rules in plain language. Adapters never import
this module.

* An observation with no active authoritative source for its obscode and
  date gives NOT_CHECKABLE: NO_ADAPTER, OUT_OF_COVERAGE, NOT_VALIDATED or
  UNSUPPORTED_ID.
* If the authoritative archive answered, the first case that applies gives
  the result:
    - an exposure covers the position and its UTC mid-time matches: PASS / MID_MATCH;
    - a covering exposure's start or end matches: REJECT / START_TIME or END_TIME;
    - a covering exposure was open at the reported time: REJECT / TIME_MISMATCH;
    - in every other case: REJECT / NO_EXPOSURE. There is no allowance for
      ingest lag (the delay before new data appear in the archive).
* The questions are answered from the records that each route gives
  (``models.Route``). Question 1 (exposure) uses the exposure's times.
  Question 2 (coverage) uses its ``Coverage``: an area, with the edge margin,
  or a point that the archive confirmed. A point counts only for a reported
  position within the edge margin of it. Question 3 (signal) uses the
  ``Detection``.
* A wrong time is rejected; archcheck never corrects a submission (README.md
  rule 17). Where the evidence shows the correct time, the hint gives it.
* A source with can_reject=False can only confirm a match, because its index
  can miss exposures or releases. Not finding a match gives UNVERIFIED /
  INCONCLUSIVE, with the closest evidence. But positive evidence of a wrong
  time still gives REJECT: the reported time matches the start or end of a
  covering exposure (START_TIME, END_TIME), or its mid-time shifted by
  TAI - UTC or TT - UTC (TIME_MISMATCH with a time-scale hint). A missed
  exposure cannot make such a time right.
* Superseded data releases (README.md rule 17). An exposure marked
  ``superseded`` comes from an earlier release that the archive has replaced,
  for example because its times were wrong. It never gives PASS, and a
  fallback cannot confirm with it. If the authoritative archive's current
  release gives no PASS, but the reported time matches the mid-time of a
  superseded exposure that covers the position, the result is REJECT /
  SUPERSEDED_TIME. The hint, and ``corrected_mid_utc``, give the mid-time of
  the same image in the current release.
* A detection source (for example the Rubin PPDB) is asked for the detection
  with the ID that the submitter quoted (ADES ``obsSubID``). It is judged
  like an exposure, with three differences:
    - only the detection with that ID can match, and only if the archive has
      not withdrawn it;
    - its coverage is its position, and the reported position must lie
      within the obscode's detection tolerance of it
      (``Settings.detection_margin_for``);
    - if no detection matches: REJECT / NO_DETECTION. If the detection
      matches but its time does not: REJECT / TIME_MISMATCH.
  A PASS from a detection source shows that the exposure exists (Part A) and
  that a source was measured in it at that position (Part B).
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
  or "detector". It also records ``answers``: how the deciding source
  answered each question (``models.Answers``).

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
from archcheck.footprint import angular_separation_deg, contains
from archcheck.models import (
    ROUTE_ANSWERS,
    Answers,
    Coverage,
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
    parse_utc,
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

# Positive evidence of a wrong time (README.md rule 17): REJECT even from a
# source that can only confirm a match.
_WRONG_TIME = {
    Reason.START_TIME: "The reported time matches the start of the exposure, not its mid-time.",
    Reason.END_TIME: "The reported time matches the end of the exposure, not its mid-time.",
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
    obs: Observation, timed: Timed, settings: Settings, *, superseded: bool = False
) -> ExposureMatch | None:
    """Return the covering exposure that best explains the reported time.

    See :func:`assess`, which also says whether any exposure is at mid-time.
    """
    return assess(obs, timed, settings, superseded=superseded)[0]


def assess(
    obs: Observation, timed: Timed, settings: Settings, *, superseded: bool = False
) -> tuple[ExposureMatch | None, bool]:
    """Answer questions 1 and 2 for one observation, from one source's exposures.

    Return the covering exposure that best explains the reported time (or
    None if no exposure covers the position), and whether any exposure's
    mid-time matches the reported time, wherever it points.

    "Best" means the best time match (MID, then START, END, IN_WINDOW, OUTSIDE),
    then the smallest offset from the mid-time, then the exposure ID and CCD,
    so the result does not depend on the order of the archive's rows.

    The exposures are sorted by time first. The coverage test, which costs
    more, then runs only until the first covering exposure is found. A MID
    match that is not certain for every possible true time (``_certain``) is
    passed over.

    A detection can only match the observation that quotes its ID, and only
    within the obscode's detection tolerance. A withdrawn detection never
    matches. Only current-release exposures are considered, unless
    ``superseded`` is True; then only superseded ones are.
    """
    reported_tai = utc_mjd_to_tai_mjd(obs.mjd_utc)
    time_tol = settings.time_tolerance_for(obs.obscode)
    ranked = []
    blind_at_mid = False
    for exp, t in timed:
        det = exp.detection
        if exp.superseded is not superseded or (
            det is not None and (det.withdrawn or det.source_id != obs.obs_sub_id)
        ):
            continue
        match, offset = classify(reported_tai, t, time_tol)
        if exp.coverage.kind == "unknown":
            # It answers question 1, but never question 2 (rule 18).
            blind_at_mid |= match is TimeMatch.MID
            continue
        key = (_RANK[match], abs(offset), exp.exposure_id, exp.ccd or "")
        ranked.append((key, exp, t, match, offset))
    ranked.sort(key=lambda r: r[0])
    at_mid = blind_at_mid or (bool(ranked) and ranked[0][3] is TimeMatch.MID)
    for _, exp, t, match, offset in ranked:
        margin = (
            settings.edge_margin_deg
            if exp.detection is None
            else settings.detection_margin_for(obs.obscode)
        )
        covered, edge = covers(exp.coverage, obs.ra_deg, obs.dec_deg, margin)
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
            if match is TimeMatch.MID and not _certain(
                candidate, settings, obs.obscode
            ):
                continue
            return candidate, at_mid
    return None, at_mid


def covers(
    coverage: Coverage, ra_deg: float, dec_deg: float, margin_deg: float
) -> tuple[bool, float]:
    """Question 2 for one exposure: (covered, signed distance from the edge).

    An area covers the positions inside it, and within ``margin_deg`` of its
    edge. A point covers only the positions within ``margin_deg`` of it. Its
    "edge distance" is minus the distance to it.
    """
    if coverage.kind == "area":
        assert coverage.footprint is not None  # checked by Coverage
        return contains(coverage.footprint, ra_deg, dec_deg, margin_deg)
    assert coverage.position is not None  # checked by Coverage
    sep = angular_separation_deg(*coverage.position, ra_deg, dec_deg)
    return sep <= margin_deg, -sep


def _answers(
    answer: SourceAnswer,
    m: ExposureMatch | None,
    at_mid: bool,
    *,
    blind: bool = False,
) -> Answers:
    """Record how one source answered each question for one observation.

    ``blind``: the reported time falls in an exposure whose coverage is
    unknown (rule 18), so the coverage answer is unknown too.
    """
    questions = ROUTE_ANSWERS[answer.route]
    return Answers(
        source=answer.entry.adapter,
        route=answer.route,
        exposure=at_mid,
        coverage=None if blind and m is None else m is not None,
        signal=(m is not None) if "signal" in questions else None,
    )


def decide_group(
    ev: GroupEvidence, settings: Settings, stamp: dict[str, Any], retry_after: str
) -> list[ObservationResult]:
    """Apply the Part A rules to every observation in one group.

    ``stamp`` holds the fields that every result carries: versions, check time
    and tolerances.
    """
    stamp = {
        **stamp,
        "time_tolerance_s": settings.time_tolerance_for(ev.group.obscode),
        "query_window": ev.group.window,
        "query_region": ev.group.region,
    }
    attempts = tuple(a.attempt for a in ev.answers)
    auth = ev.authoritative
    out = []
    if auth.exposures is not None:
        timed = with_times(auth)
        if auth.route == "detection_id":  # record the margin that was applied
            stamp = {
                **stamp,
                "edge_margin_deg": settings.detection_margin_for(ev.group.obscode),
            }
        for obs in ev.group.observations:
            evidence = evidence_for(obs, auth, timed)
            m, at_mid = assess(obs, evidence, settings)
            decision, reason = _REASON[m.time_match if m else TimeMatch.OUTSIDE]
            hint = ""
            if m and decision is Decision.REJECT:
                hint = timescale_hint(
                    m.offset_from_mid_s,
                    obs.mjd_utc,
                    settings.time_tolerance_for(obs.obscode),
                )
            detections = auth.route == "detection_id"
            if detections and m is None:
                reason = Reason.NO_DETECTION
                hint = _detection_hint(obs, auth.exposures)
            elif detections and m and m.time_match is TimeMatch.OUTSIDE:
                reason = Reason.TIME_MISMATCH
            elif m is None and at_mid:
                hint = (
                    "the archive has an exposure at the reported time, but it"
                    " does not cover the reported position"
                )
            wrong_time = m is not None and (
                reason in _WRONG_TIME or (reason is Reason.TIME_MISMATCH and bool(hint))
            )
            if wrong_time and m is not None:
                hint = _sentences(
                    _WRONG_TIME.get(reason, ""),
                    hint,
                    f"The exposure mid-time is {m.mid_utc} UTC.",
                )
            elif decision is Decision.REJECT and not auth.can_reject:
                decision, reason = Decision.UNVERIFIED, Reason.INCONCLUSIVE
                hint = (
                    "This index can miss exposures or releases. Check the original product."
                    + (" " + hint if hint else "")
                )
            blind = None
            if decision is not Decision.PASS and not wrong_time:
                blind = _unknown_coverage(obs, evidence, settings)
            if blind is not None:
                decision, reason, m = Decision.UNVERIFIED, Reason.INCONCLUSIVE, None
                hint = (
                    f"The reported time falls within {blind.exposure_id}, but"
                    " that image has no sky coordinates in its header, so"
                    " whether it covers the position is not known."
                )
            corrected = None
            if decision is not Decision.PASS:
                old = best_match(obs, evidence, settings, superseded=True)
                if old and old.time_match is TimeMatch.MID:
                    corrected = _current_mid(old.exposure, timed)
                    decision, reason = Decision.REJECT, Reason.SUPERSEDED_TIME
                    hint = _superseded_hint(obs, old, corrected)
                    m = old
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
                    coverage_level=m.exposure.coverage.level if m else None,
                    answers=_answers(auth, m, at_mid, blind=blind is not None),
                    hint=hint,
                    corrected_mid_utc=corrected,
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
                    coverage_level=confirmed[1].exposure.coverage.level,
                    answers=confirmed[2],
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


def _unknown_coverage(
    obs: Observation, timed: Timed, settings: Settings
) -> Exposure | None:
    """A current exposure of unknown footprint that contains the reported time.

    README.md rule 18. The first by time match, then offset, then ID.
    """
    reported_tai = utc_mjd_to_tai_mjd(obs.mjd_utc)
    time_tol = settings.time_tolerance_for(obs.obscode)
    found = []
    for exp, t in timed:
        if (
            exp.coverage.kind != "unknown"
            or exp.superseded
            or exp.detection is not None
        ):
            continue
        match, offset = classify(reported_tai, t, time_tol)
        if match is not TimeMatch.OUTSIDE:
            found.append(
                ((_RANK[match], abs(offset), exp.exposure_id, exp.ccd or ""), exp)
            )
    return min(found, key=lambda f: f[0])[1] if found else None


def _current_mid(old: Exposure, timed: Timed) -> str | None:
    """The UTC mid-time of the current release of a superseded exposure, if found."""
    for exp, t in timed:
        if (
            not exp.superseded
            and exp.exposure_id == old.superseded_by
            and exp.ccd == old.ccd
        ):
            return t.mid_utc
    return None


def _sentences(*parts: str) -> str:
    """Join hint parts as sentences, skipping empty ones."""
    out = [p[0].upper() + p[1:] for p in parts if p]
    return " ".join(p if p.endswith(".") else p + "." for p in out)


def _superseded_hint(
    obs: Observation, old: ExposureMatch, corrected: str | None
) -> str:
    """Explain a SUPERSEDED_TIME result (README.md rule 17)."""
    text = (
        f"The reported time is the mid-time of {old.exposure.exposure_id}, from an"
        " earlier data release whose times the archive has since corrected."
    )
    if corrected is None:
        return (
            text + " The current release of this image was not found, so the"
            " correct time is not known here."
        )
    shift = (parse_utc(corrected) - obs.mjd_utc) * 86400.0
    return (
        text + f" In the current release ({old.exposure.superseded_by}) its"
        f" mid-time is {corrected} UTC, {shift:+.3f} s from the reported time."
    )


def _detection_hint(obs: Observation, exposures: Sequence[Exposure]) -> str:
    """Say why no detection matched the observation."""
    if not obs.obs_sub_id:
        return "no obsSubID was given; this source can only look up detections by ID"
    found = [e for e in exposures if e.source_id == obs.obs_sub_id]
    if not found:
        return f"the archive has no detection with ID {obs.obs_sub_id}"
    live = [e for e in found if e.detection and not e.detection.withdrawn]
    if not live:
        return f"the archive has withdrawn detection {obs.obs_sub_id}"
    center = live[0].coverage.position or (float("nan"), float("nan"))
    sep = angular_separation_deg(center[0], center[1], obs.ra_deg, obs.dec_deg)
    return (
        f"detection {obs.obs_sub_id} is {sep * 3600:.2f} arcsec"
        " from the reported position"
    )


def _confirm(
    obs: Observation,
    fallbacks: Sequence[tuple[SourceAnswer, Timed]],
    settings: Settings,
) -> tuple[str, ExposureMatch, Answers] | None:
    """Return the first fallback whose best match is a certain MID match, or None."""
    for answer, timed in fallbacks:
        m, at_mid = assess(obs, evidence_for(obs, answer, timed), settings)
        if m and m.time_match is TimeMatch.MID and _certain(m, settings, obs.obscode):
            return answer.entry.adapter, m, _answers(answer, m, at_mid)
    return None


def _certain(m: ExposureMatch, settings: Settings, obscode: str) -> bool:
    """True if the MID match holds for every possible true mid-time.

    The archive time may be cut (``time_resolution_s``). Then the true
    mid-time is up to that much later, and the true offset is up to that
    much smaller than ``offset_from_mid_s``.
    """
    limit = settings.time_tolerance_for(obscode) + TOLERANCE_GUARD_S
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
            obs,
            Decision.NOT_CHECKABLE,
            reason,
            {**stamp, "time_tolerance_s": settings.time_tolerance_for(obs.obscode)},
            hint=_NOT_CHECKABLE_HINT[reason],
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
    Reason.UNSUPPORTED_ID: (
        "the archive for this obscode can look up only detections whose obsSubID"
        " has a supported form, and this one does not"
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

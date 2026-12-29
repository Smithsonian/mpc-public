"""Use both rules to decide what happens to a whole set of detections."""

from collections import Counter
from collections.abc import Collection

from association_validation.iod import IodCountRule, IodRule
from association_validation.itf import ItfCountRule, ItfResult, ItfRule
from association_validation.models import Grade, Selection, SetResult, Tracklets

DEFAULT_ITF_RULE: ItfRule = ItfCountRule()
DEFAULT_IOD_RULE: IodRule = IodCountRule()


def grade_set(
    tracklets: Tracklets,
    *,
    iod_failed: bool = False,
    already_in_itf: Collection[str] = (),
    itf_rule: ItfRule = DEFAULT_ITF_RULE,
    iod_rule: IodRule = DEFAULT_IOD_RULE,
) -> SetResult:
    """Decide what happens to a set of detections that may be one unknown object.

    1. If the set is worth an IOD, the grade is IOD. All detections are kept, in one group.
    2. If it is not worth an IOD, the ITF rule judges the whole set.
    3. If an IOD was tried and failed (`iod_failed`), the detections probably do not all belong
       to one object. So the set is split, and the ITF rule judges each tracklet alone.

    Args:
        tracklets: The set: each tracklet's ID, and its detections. Give one tracklet for each
            night (see `split_into_nights`).
        iod_failed: True if an orbit fit of this set was done, and gave no acceptable orbit. Do
            not use it if the fit could not be done, for example because software crashed.
        already_in_itf: The IDs of tracklets that are in the ITF now. If the set does not get
            an IOD, they are kept as they are, and the ITF rule does not see them.
        itf_rule: The rule that decides which detections are worth keeping in the ITF.
        iod_rule: The rule that decides if the set is worth an IOD.

    Returns:
        One grade for the set, the groups of detections to keep, and the detections to reject.

    Raises:
        ValueError: If there are no detections, if a tracklet is empty, if `already_in_itf` has
            an unknown ID, or if the ITF rule gives an impossible answer.
        TypeError: If `already_in_itf` is one string.
    """
    _check_input(tracklets, already_in_itf)

    if not iod_failed:
        iod = iod_rule.check(tracklets)
        if iod.passed:
            return SetResult(
                Grade.IOD, (_all_of(tracklets),), {}, iod.reason, iod_rule.name
            )

    to_judge = {t: d for t, d in tracklets.items() if t not in already_in_itf}
    kept: list[Selection] = [
        _all_of({t: tracklets[t]}) for t in tracklets if t in already_in_itf
    ]
    reasons = (
        [f"already in the ITF: {', '.join(t for g in kept for t in g)}"] if kept else []
    )

    if iod_failed:
        reasons.append("the IOD failed, so each tracklet was judged alone")
        parts = [{t: d} for t, d in to_judge.items()]
    else:
        parts = [to_judge] if to_judge else []
    for part in parts:
        answer = itf_rule.check(part)
        _check_answer(answer, part)
        kept.extend(answer.kept)
        reasons.append(answer.reason)

    rejected = _the_rest(tracklets, kept)
    if not kept:
        grade = Grade.REJECT
    elif rejected:
        grade = Grade.ITF_WITH_PARTIAL_REJECTION
    else:
        grade = Grade.ITF
    return SetResult(grade, tuple(kept), rejected, "; ".join(reasons), itf_rule.name)


def _all_of(tracklets: Tracklets) -> Selection:
    """Select every detection."""
    return {
        trkid: tuple(range(len(detections))) for trkid, detections in tracklets.items()
    }


def _the_rest(tracklets: Tracklets, kept: Collection[Selection]) -> Selection:
    """Select every detection that is not kept."""
    kept_detections = {
        (t, i) for group in kept for t, positions in group.items() for i in positions
    }
    rest = {
        trkid: tuple(
            i for i in range(len(detections)) if (trkid, i) not in kept_detections
        )
        for trkid, detections in tracklets.items()
    }
    return {trkid: positions for trkid, positions in rest.items() if positions}


def _check_input(tracklets: Tracklets, already_in_itf: Collection[str]) -> None:
    if isinstance(already_in_itf, str):
        raise TypeError("already_in_itf must be a collection of IDs, not one string")
    if not tracklets:
        raise ValueError("there are no detections")
    empty = sorted(trkid for trkid, detections in tracklets.items() if not detections)
    if empty:
        raise ValueError(f"tracklets without detections: {', '.join(empty)}")
    unknown = sorted(set(already_in_itf) - set(tracklets))
    if unknown:
        raise ValueError(f"already_in_itf has unknown tracklets: {', '.join(unknown)}")


def _check_answer(answer: ItfResult, tracklets: Tracklets) -> None:
    """Check that the rule kept only detections that exist, and each one only once."""
    count = Counter(
        (t, i) for g in answer.kept for t, positions in g.items() for i in positions
    )
    known = {
        (t, i) for t, detections in tracklets.items() for i in range(len(detections))
    }
    wrong = sorted(d for d, n in count.items() if n > 1 or d not in known)
    if wrong:
        raise ValueError(f"the ITF rule kept unknown or repeated detections: {wrong}")
    if not all(any(g.values()) for g in answer.kept):
        raise ValueError("the ITF rule kept an empty group")

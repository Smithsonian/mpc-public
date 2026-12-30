"""Use both rules to decide what happens to a whole set of detections."""

from collections import Counter
from collections.abc import Collection

from association_validation.iod import IodPatternRule, IodRule
from association_validation.itf import ItfCountRule, ItfResult, ItfRule
from association_validation.models import Grade, Selection, SetResult, Tracklets

DEFAULT_ITF_RULE: ItfRule = ItfCountRule()
DEFAULT_IOD_RULE: IodRule = IodPatternRule()


def grade_set(
    tracklets: Tracklets,
    *,
    iod_failed: bool = False,
    already_in_itf: Collection[str] = (),
    itf_rule: ItfRule = DEFAULT_ITF_RULE,
    iod_rule: IodRule = DEFAULT_IOD_RULE,
) -> SetResult:
    """Decide what happens to a set of detections that may be one unknown object.

    1. If the set is worth an IOD, the grade is IOD, and the whole set is one group.
    2. If it is not, try the smaller sets that the IOD rule gives (for example, the set without
       a single detection at its end, or each apparition alone). Test each one in the same way,
       with even smaller sets if needed. If one or more are worth an IOD, the grade is IOD,
       or IOD_WITH_PARTIAL_REJECTION if step 3 rejects something.
    3. The ITF rule judges all the tracklets that do not get an IOD.

    If an IOD of this set was tried and failed (`iod_failed`), the detections probably do not
    all belong to one object. So step 1 is left out, and in step 3 the ITF rule judges each
    tracklet alone.

    So ask again after each failed IOD, with only the tracklets of the group that failed. Each
    time the sets are smaller, until only single nights are left.

    Args:
        tracklets: The set: each tracklet's ID, and its detections. Give one tracklet for each
            night (see `split_into_nights`).
        iod_failed: True if an orbit fit of exactly this set was done, and gave no acceptable
            orbit. Do not use it if the fit could not be done, for example because software
            crashed. Give only the tracklets of the group that was fitted, and use the same
            `iod_rule`.
        already_in_itf: The IDs of tracklets that are in the ITF now. If they do not get an
            IOD, they are kept as they are, and the ITF rule does not see them.
        itf_rule: The rule that decides which detections are worth keeping in the ITF.
        iod_rule: The rule that decides if a set is worth an IOD.

    Returns:
        One grade for the set, the groups of detections to send for an IOD, the groups to keep
        in the ITF, and the detections to reject.

    Raises:
        ValueError: If there are no detections, if a tracklet is empty, if `already_in_itf` has
            an unknown ID, if a rule gives an impossible answer, or if `iod_failed` is True for a
            set that is not worth an IOD.
        TypeError: If `already_in_itf` is one string.
    """
    _check_input(tracklets, already_in_itf)

    reasons: list[str] = []
    if iod_failed:
        answer = iod_rule.check(tracklets)
        if not answer.passed:
            raise ValueError(
                "iod_failed is True, but the IOD rule says that this set is not worth an IOD. "
                f"Give only the group that was fitted. {answer.reason}"
            )
        reasons.append("the IOD of this set failed")
        to_iod = _search_smaller_sets(tracklets, iod_rule, reasons)
    else:
        answer = iod_rule.check(tracklets)
        reasons.append(answer.reason)
        if answer.passed:
            to_iod = [_all_of(tracklets)]
        else:
            to_iod = _search_smaller_sets(tracklets, iod_rule, reasons)

    in_an_iod = {trkid for group in to_iod for trkid in group}
    rest = {t: d for t, d in tracklets.items() if t not in in_an_iod}
    if not rest:
        return SetResult(
            Grade.IOD, tuple(to_iod), (), {}, "; ".join(reasons), iod_rule.name
        )

    kept: list[Selection] = [_all_of({t: rest[t]}) for t in rest if t in already_in_itf]
    if kept:
        reasons.append(f"already in the ITF: {', '.join(t for g in kept for t in g)}")
    to_judge = {t: d for t, d in rest.items() if t not in already_in_itf}
    if iod_failed:
        if to_judge:
            reasons.append("each remaining tracklet was judged alone")
        parts = [{t: d} for t, d in to_judge.items()]
    else:
        parts = [to_judge] if to_judge else []
    for part in parts:
        itf_answer = itf_rule.check(part)
        _check_answer(itf_answer, part)
        kept.extend(itf_answer.kept)
        reasons.append(itf_answer.reason)

    rejected = _the_rest(rest, kept)
    rule = itf_rule.name
    if to_iod:
        grade = Grade.IOD_WITH_PARTIAL_REJECTION if rejected else Grade.IOD
        rule = f"{iod_rule.name}, {itf_rule.name}"
    elif not kept:
        grade = Grade.REJECT
    elif rejected:
        grade = Grade.ITF_WITH_PARTIAL_REJECTION
    else:
        grade = Grade.ITF
    return SetResult(
        grade, tuple(to_iod), tuple(kept), rejected, "; ".join(reasons), rule
    )


def _search_smaller_sets(
    tracklets: Tracklets, iod_rule: IodRule, reasons: list[str]
) -> list[Selection]:
    """Find the smaller sets that are worth an IOD, and add the reasons to `reasons`.

    If a smaller set is not worth an IOD, this function calls itself to try even smaller sets.
    It always stops, because each set must be smaller than the one before.
    """
    smaller_sets = iod_rule.smaller_sets(tracklets)
    _check_smaller_sets(smaller_sets, tracklets)
    found: list[Selection] = []
    for trkids in smaller_sets:
        part = {trkid: tracklets[trkid] for trkid in trkids}
        answer = iod_rule.check(part)
        reasons.append(f"only {', '.join(part)}: {answer.reason}")
        if answer.passed:
            found.append(_all_of(part))
        else:
            found.extend(_search_smaller_sets(part, iod_rule, reasons))
    return found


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


def _check_smaller_sets(
    smaller_sets: Collection[Collection[str]], tracklets: Tracklets
) -> None:
    """Check that the smaller sets are smaller, and that no tracklet is in two of them."""
    count = Counter(t for part in smaller_sets for t in part)
    if any(n > 1 or t not in tracklets for t, n in count.items()):
        raise ValueError("the IOD rule gave unknown or repeated tracklets")
    if not all(0 < len(part) < len(tracklets) for part in smaller_sets):
        raise ValueError("the IOD rule gave a set that is empty or not smaller")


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

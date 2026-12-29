"""Use both rules to choose between IOD, ITF and REJECT."""

from collections.abc import Collection

from association_validation.iod import IodCountRule, IodRule
from association_validation.itf import ItfCountRule, ItfRule
from association_validation.models import Grade, GradedTracklet, Tracklets

DEFAULT_ITF_RULE: ItfRule = ItfCountRule()
DEFAULT_IOD_RULE: IodRule = IodCountRule()


def grade_tracklets(
    tracklets: Tracklets,
    *,
    already_in_itf: Collection[str] = (),
    itf_rule: ItfRule = DEFAULT_ITF_RULE,
    iod_rule: IodRule = DEFAULT_IOD_RULE,
) -> dict[str, GradedTracklet]:
    """Grade each tracklet of a group that may be one unknown object.

    1. If the whole group is worth an IOD, every tracklet gets IOD. This includes small
       tracklets, because a short night can still help an orbit fit.
    2. If not, each tracklet is graded alone: ITF if it is worth keeping, or else REJECT.

    Args:
        tracklets: The group: each tracklet's ID, and its detections.
        already_in_itf: The IDs of tracklets that are in the ITF now. They are never rejected.
        itf_rule: The rule that decides if a tracklet is worth keeping in the ITF.
        iod_rule: The rule that decides if the group is worth an IOD.

    Returns:
        The grade of each tracklet, by ID.

    Raises:
        ValueError: If a tracklet has no detections.
        TypeError: If `already_in_itf` is one string.
    """
    if isinstance(already_in_itf, str):
        raise TypeError("already_in_itf must be a collection of IDs, not one string")
    empty = sorted(trkid for trkid, detections in tracklets.items() if not detections)
    if empty:
        raise ValueError(f"tracklets without detections: {', '.join(empty)}")

    iod = iod_rule.check(tracklets)
    if iod.passed:
        graded = GradedTracklet(Grade.IOD, iod.reason, iod_rule.name)
        return dict.fromkeys(tracklets, graded)

    grades = {}
    for trkid, detections in tracklets.items():
        if trkid in already_in_itf:
            grades[trkid] = GradedTracklet(
                Grade.ITF, "already in the ITF", "already-in-itf"
            )
            continue
        itf = itf_rule.check(detections)
        grade = Grade.ITF if itf.passed else Grade.REJECT
        grades[trkid] = GradedTracklet(grade, itf.reason, itf_rule.name)
    return grades

"""Tests of the choice between IOD, ITF and REJECT."""

from datetime import UTC, datetime, timedelta

import pytest

from association_validation import Detection, Grade, ItfResult, grade_tracklets

START = datetime(2028, 1, 23, 10, tzinfo=UTC)


def group(*sizes):
    """Make tracklets a, b, c, ..., one on each night, with these numbers of detections."""
    return {
        trkid: [Detection(START + timedelta(days=d, minutes=20 * i)) for i in range(n)]
        for d, (trkid, n) in enumerate(zip("abcdef", sizes, strict=False))
    }


def grades(*args, **kwargs):
    return {
        trkid: str(g.grade) for trkid, g in grade_tracklets(*args, **kwargs).items()
    }


class FixedRule:
    """A rule that always gives the same answer. It stands in for a future rule."""

    name = "fixed"

    def __init__(self, passed, rejected=()):
        self.passed = passed
        self.rejected = rejected

    def check(self, _):
        return ItfResult(self.passed, "always the same", self.rejected)


def test_group_worth_an_iod_includes_its_small_tracklets():
    assert grades(group(3, 2, 2, 1)) == dict.fromkeys("abcd", "iod")


def test_other_groups_are_graded_one_tracklet_at_a_time():
    assert grades(group(3, 2)) == {"a": "itf", "b": "reject"}
    assert grades(group(4)) == {"a": "itf"}
    assert grades(group(3, 1, 1)) == {"a": "itf", "b": "reject", "c": "reject"}


def test_a_tracklet_that_is_already_in_the_itf_is_not_rejected():
    result = grade_tracklets(group(2, 2), already_in_itf={"a"})
    assert (result["a"].grade, result["b"].grade) == (Grade.ITF, Grade.REJECT)
    assert result["a"].rule == "already-in-itf"


def test_each_grade_says_which_rule_decided():
    assert grade_tracklets(group(2, 2, 2))["a"].rule == "iod-count-v0"
    rejected = grade_tracklets(group(2))["a"]
    assert rejected.rule == "itf-count-v0"
    assert rejected.reason == "2 detection(s) in the tracklet (at least 3 needed)"


def test_each_rule_can_be_replaced_alone():
    assert grades(group(2), itf_rule=FixedRule(True)) == {"a": "itf"}
    assert grades(group(2, 2, 2), itf_rule=FixedRule(False)) == dict.fromkeys(
        "abc", "iod"
    )
    assert grades(group(1), iod_rule=FixedRule(True)) == {"a": "iod"}
    assert grades(group(3, 2, 2), iod_rule=FixedRule(False)) == {
        "a": "itf",
        "b": "reject",
        "c": "reject",
    }


def four_and_one():
    """Four detections on one night, and one on the next night."""
    first, second = group(4, 1).values()
    return first, second


def test_version_zero_never_splits_a_tracklet():
    """Two nights as two tracklets are graded one by one; as one tracklet, all is kept."""
    first, second = four_and_one()
    assert grades({"a": first, "b": second}) == {"a": "itf", "b": "reject"}
    result = grade_tracklets({"a": first + second})["a"]
    assert (result.grade, result.rejected) == (Grade.ITF, ())


def test_a_future_rule_can_keep_a_part_of_a_tracklet():
    first, second = four_and_one()
    result = grade_tracklets(
        {"a": first + second}, itf_rule=FixedRule(True, rejected=(4,))
    )
    assert result["a"].grade == Grade.ITF_WITH_PARTIAL_REJECTION
    assert result["a"].rejected == (4,)


def test_rejected_lists_every_detection_of_a_rejected_tracklet():
    result = grade_tracklets(group(3, 2))
    assert (result["a"].rejected, result["b"].rejected) == ((), (0, 1))
    assert grade_tracklets(group(2, 2, 2))["a"].rejected == ()
    assert grade_tracklets(group(1), already_in_itf={"a"})["a"].rejected == ()


@pytest.mark.parametrize("rejected", [(0, 1, 2), (3,), (-1,)])
def test_a_rule_cannot_pass_a_tracklet_and_reject_wrong_positions(rejected):
    with pytest.raises(ValueError, match="rejected positions"):
        grade_tracklets(group(3), itf_rule=FixedRule(True, rejected))


def test_no_tracklets():
    assert grade_tracklets({}) == {}


def test_bad_input():
    with pytest.raises(ValueError, match="without detections: b"):
        grade_tracklets(group(3, 0))
    with pytest.raises(TypeError, match="not one string"):
        grade_tracklets(group(3), already_in_itf="a")

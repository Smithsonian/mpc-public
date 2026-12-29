"""Tests of the choice between IOD, ITF and REJECT."""

from datetime import UTC, datetime, timedelta

import pytest

from association_validation import Detection, Grade, RuleResult, grade_tracklets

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

    def __init__(self, passed):
        self.passed = passed

    def check(self, _):
        return RuleResult(self.passed, "always the same")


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


def test_no_tracklets():
    assert grade_tracklets({}) == {}


def test_bad_input():
    with pytest.raises(ValueError, match="without detections: b"):
        grade_tracklets(group(3, 0))
    with pytest.raises(TypeError, match="not one string"):
        grade_tracklets(group(3), already_in_itf="a")

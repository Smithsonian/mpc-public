"""Tests of the decision about a whole set."""

from datetime import UTC, datetime, timedelta

import pytest

from association_validation import Detection, Grade, IodResult, ItfResult, grade_set

START = datetime(2028, 1, 23, 10, tzinfo=UTC)
IOD, ITF, PARTIAL, REJECT = (
    Grade.IOD,
    Grade.ITF,
    Grade.ITF_WITH_PARTIAL_REJECTION,
    Grade.REJECT,
)


def nights(*sizes):
    """Make tracklets a, b, c, ..., one on each night, with these numbers of detections."""
    return {
        trkid: [Detection(START + timedelta(days=d, minutes=20 * i)) for i in range(n)]
        for d, (trkid, n) in enumerate(zip("abcdef", sizes, strict=False))
    }


class FixedItfRule:
    """An ITF rule that keeps the given groups. It stands in for a future rule."""

    name = "fixed"

    def __init__(self, *kept):
        self.kept = kept

    def check(self, _):
        return ItfResult(self.kept, "always the same")


class FixedIodRule:
    """An IOD rule that always gives the same answer."""

    name = "fixed"

    def __init__(self, passed):
        self.passed = passed

    def check(self, _):
        return IodResult(self.passed, "always the same")


@pytest.mark.parametrize(
    ("sizes", "iod_failed", "grade", "kept"),
    [
        # Worth an IOD: everything is kept, small nights too.
        ((2, 2, 2), False, IOD, "abc"),
        ((3, 2, 2, 1), False, IOD, "abcd"),
        # The IOD failed: each night is judged alone.
        ((2, 2, 2), True, REJECT, ""),
        ((3, 2, 2), True, PARTIAL, "a"),
        ((3, 3, 3), True, ITF, "abc"),
        # Not worth an IOD.
        ((4,), False, ITF, "a"),
        ((2,), False, REJECT, ""),
        ((1,), False, REJECT, ""),
        ((2, 2), False, REJECT, ""),
        ((3, 2), False, PARTIAL, "a"),
        ((4, 1), False, PARTIAL, "a"),
        ((3, 3), False, ITF, "ab"),
    ],
)
def test_version_zero(sizes, iod_failed, grade, kept):
    result = grade_set(nights(*sizes), iod_failed=iod_failed)
    assert result.grade == grade
    assert "".join(t for group in result.kept for t in group) == kept
    assert set(result.rejected) == set("abcdef"[: len(sizes)]) - set(kept)


def test_kept_groups_and_rejected_detections():
    """In version zero, an IOD keeps one group. For the ITF, each tracklet is its own group."""
    result = grade_set(nights(3, 4, 1), iod_failed=True)
    assert result.kept == ({"a": (0, 1, 2)}, {"b": (0, 1, 2, 3)})
    assert result.rejected == {"c": (0,)}
    result = grade_set(nights(2, 2, 2))
    assert result.kept == ({"a": (0, 1), "b": (0, 1), "c": (0, 1)},)
    assert result.rejected == {}


def test_the_result_says_which_rule_decided_and_why():
    result = grade_set(nights(2, 2, 2))
    assert result.rule == "iod-count-v0"
    assert "6 detection(s) on 3 night(s)" in result.reason
    result = grade_set(nights(3, 2))
    assert result.rule == "itf-count-v0"
    assert result.reason == "a tracklet needs at least 3 detections; a has 3, b has 2"
    result = grade_set(nights(2, 2, 2), iod_failed=True)
    assert result.reason.startswith(
        "the IOD failed, so each tracklet was judged alone; "
    )


def test_tracklets_that_are_already_in_the_itf_are_kept():
    result = grade_set(nights(2, 2), already_in_itf={"a"})
    assert (result.grade, result.kept) == (PARTIAL, ({"a": (0, 1)},))
    assert result.rejected == {"b": (0, 1)}
    assert result.reason.startswith("already in the ITF: a; ")
    result = grade_set(
        nights(2, 2), already_in_itf={"a", "b"}, itf_rule=FixedItfRule({"x": (0,)})
    )
    assert (result.grade, result.rejected) == (ITF, {})  # the rule is not asked
    assert grade_set(nights(2, 2, 2), already_in_itf={"a", "b"}).grade == IOD


def test_a_future_itf_rule_can_keep_two_nights_together():
    together = {"a": (0, 1, 2), "b": (0, 1)}
    result = grade_set(nights(3, 2), itf_rule=FixedItfRule(together))
    assert (result.grade, result.kept, result.rejected) == (ITF, (together,), {})


def test_a_future_itf_rule_can_keep_a_part_of_a_tracklet():
    result = grade_set(nights(5), itf_rule=FixedItfRule({"a": (0, 1, 3, 4)}))
    assert (result.grade, result.rejected) == (PARTIAL, {"a": (2,)})


def test_after_a_failed_iod_no_rule_can_keep_two_nights_together():
    together = {"a": (0, 1, 2), "b": (0, 1)}
    with pytest.raises(ValueError, match="unknown or repeated"):
        grade_set(nights(3, 2, 2), iod_failed=True, itf_rule=FixedItfRule(together))


def test_the_iod_rule_can_be_replaced_alone():
    assert grade_set(nights(1), iod_rule=FixedIodRule(True)).grade == IOD
    assert grade_set(nights(3, 2, 2), iod_rule=FixedIodRule(False)).grade == PARTIAL
    # After a failed IOD, the IOD rule is not asked again.
    assert (
        grade_set(nights(3), iod_failed=True, iod_rule=FixedIodRule(True)).grade == ITF
    )


@pytest.mark.parametrize(
    "kept",
    [
        ({"a": (3,)},),  # no such position
        ({"a": (-1,)},),
        ({"x": (0,)},),  # no such tracklet
        ({"a": (0, 0)},),  # twice in one group
        ({"a": (0,)}, {"a": (0, 1)}),  # in two groups
        ({},),
        ({"a": ()},),
    ],
)
def test_impossible_answers_of_a_rule_are_errors(kept):
    with pytest.raises(ValueError, match="the ITF rule kept"):
        grade_set(nights(3), itf_rule=FixedItfRule(*kept))


def test_bad_input():
    with pytest.raises(ValueError, match="no detections"):
        grade_set({})
    with pytest.raises(ValueError, match="without detections: b"):
        grade_set(nights(3, 0))
    with pytest.raises(ValueError, match="unknown tracklets: x"):
        grade_set(nights(3), already_in_itf={"x"})
    with pytest.raises(TypeError, match="not one string"):
        grade_set(nights(3), already_in_itf="a")

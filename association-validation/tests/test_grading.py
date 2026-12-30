"""Tests of the decision about a whole set."""

from datetime import UTC, datetime, timedelta

import pytest

from association_validation import (
    Detection,
    Grade,
    IodCountRule,
    IodResult,
    ItfResult,
    grade_set,
    split_into_apparitions,
)

START = datetime(2028, 1, 23, 10, tzinfo=UTC)
IOD, IOD_PARTIAL, ITF, PARTIAL, REJECT = (
    Grade.IOD,
    Grade.IOD_WITH_PARTIAL_REJECTION,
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


def ids(groups):
    """Write groups in a short form: "ab c" is one group with a and b, and one with c."""
    return " ".join("".join(group) for group in groups)


def on_days(**days_and_sizes):
    """Make tracklets from (day, number of detections)."""
    return {
        t: [Detection(START + timedelta(days=d, minutes=20 * i)) for i in range(n)]
        for t, (d, n) in days_and_sizes.items()
    }


# Three good nights of pairs, and one more pair a year later.
ONE_NIGHT_NEXT_YEAR = on_days(a=(0, 2), b=(3, 2), c=(7, 2), d=(365, 2))
# Three nights in each of two years.
TWO_GOOD_YEARS = on_days(
    a=(0, 3), b=(3, 2), c=(7, 2), d=(365, 2), e=(368, 4), f=(370, 2)
)


class FixedItfRule:
    """An ITF rule that keeps the given groups. It stands in for a future rule."""

    name = "fixed"

    def __init__(self, *kept):
        self.kept = kept

    def check(self, _):
        return ItfResult(self.kept, "always the same")


class FixedIodRule:
    """An IOD rule that always gives the same answer, and the same smaller sets."""

    name = "fixed"

    def __init__(self, passed, *smaller_sets):
        self.passed = passed
        self.parts = smaller_sets

    def check(self, _):
        return IodResult(self.passed, "always the same")

    def smaller_sets(self, _):
        return self.parts


@pytest.mark.parametrize(
    ("sizes", "iod_failed", "grade", "kept"),
    [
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
def test_sets_that_do_not_get_an_iod(sizes, iod_failed, grade, kept):
    """Both versions of the IOD rule give the same answers here."""
    for iod_rule in ({}, {"iod_rule": IodCountRule()}):
        result = grade_set(nights(*sizes), iod_failed=iod_failed, **iod_rule)
        assert (result.grade, result.to_iod) == (grade, ())
        assert "".join(t for group in result.kept for t in group) == kept
        assert set(result.rejected) == set("abcdef"[: len(sizes)]) - set(kept)


def test_a_set_that_is_worth_an_iod_is_one_group():
    """Small nights in the middle of the set are in the group too."""
    result = grade_set(nights(3, 1, 2, 2))
    assert result.grade == IOD
    assert result.to_iod == ({"a": (0, 1, 2), "b": (0,), "c": (0, 1), "d": (0, 1)},)
    assert (result.kept, result.rejected) == ((), {})


@pytest.mark.parametrize(
    ("sizes", "to_iod", "rejected"),
    [
        ((2, 2, 2, 1), "abc", "d"),
        ((1, 2, 2, 2), "bcd", "a"),
        ((1, 1, 2, 2, 2, 1), "cde", "abf"),  # more than one at an end
        ((1, 2, 1, 2, 2), "bcde", "a"),  # in the middle, it stays
        ((2, 2, 1, 1), "", "abcd"),  # the rest is not worth an IOD
        ((1, 1, 1), "", "abc"),  # nothing is left
    ],
)
def test_single_detections_at_the_ends_are_removed_before_the_iod(
    sizes, to_iod, rejected
):
    result = grade_set(nights(*sizes))
    assert (ids(result.to_iod), result.kept) == (to_iod, ())
    assert "".join(result.rejected) == rejected
    assert result.grade == (IOD_PARTIAL if to_iod else REJECT)


def test_a_removed_single_detection_stays_in_the_itf_if_it_was_there():
    result = grade_set(nights(2, 2, 2, 1), already_in_itf={"d"})
    assert (ids(result.to_iod), ids(result.kept)) == ("abc", "d")


def test_the_search_goes_on_inside_each_apparition():
    """Remove the ends of the whole set, split it, then remove the ends of each part."""
    tracklets = on_days(
        a=(0, 1), b=(1, 2), c=(3, 2), d=(5, 2), e=(6, 1), f=(365, 1), g=(366, 2)
    )
    result = grade_set(tracklets)
    assert ids(result.to_iod) == "bcd"
    assert set(result.rejected) == set("aefg")


def test_one_good_apparition_gets_an_iod_and_the_itf_rule_judges_the_rest():
    result = grade_set(ONE_NIGHT_NEXT_YEAR)
    assert (result.grade, ids(result.to_iod), result.kept) == (IOD_PARTIAL, "abc", ())
    assert result.rejected == {"d": (0, 1)}
    assert result.rule == "iod-pattern-v0.1, itf-count-v0"
    result = grade_set(ONE_NIGHT_NEXT_YEAR, already_in_itf={"a", "d"})
    assert (ids(result.to_iod), ids(result.kept)) == ("abc", "d")
    assert result.rejected == {}
    assert result.grade == IOD  # the rest is kept, so nothing is rejected


def test_after_each_failed_iod_the_sets_are_smaller():
    """First the whole set, then each apparition, then each night."""
    whole = grade_set(TWO_GOOD_YEARS)
    assert ids(whole.to_iod) == "abcdef"
    years = grade_set(TWO_GOOD_YEARS, iod_failed=True)
    assert (years.grade, ids(years.to_iod)) == (IOD, "abc def")
    assert (years.kept, years.rejected) == ((), {})
    first_year = {t: TWO_GOOD_YEARS[t] for t in years.to_iod[0]}
    nights_alone = grade_set(first_year, iod_failed=True)
    assert (nights_alone.grade, nights_alone.to_iod) == (PARTIAL, ())
    assert ids(nights_alone.kept) == "a"
    assert set(nights_alone.rejected) == {"b", "c"}


def test_the_rest_is_judged_alone_after_a_failed_iod():
    """The rest is two nights. They can stay together only if no IOD failed."""
    good = on_days(a=(0, 2), b=(3, 2), c=(7, 2))
    rest = on_days(d=(365, 3), e=(366, 2))
    together = FixedItfRule({"d": (0, 1, 2), "e": (0, 1)})
    iod_rule = FixedIodRule(False)
    iod_rule.smaller_sets = lambda t: (good, rest) if len(t) == 5 else ()
    iod_rule.check = lambda t: IodResult(set(t) == set(good), "only the first part")
    result = grade_set(good | rest, iod_rule=iod_rule, itf_rule=together)
    assert (ids(result.to_iod), ids(result.kept)) == ("abc", "de")
    iod_rule.check = lambda t: IodResult(set(t) != set(rest), "not the rest")
    with pytest.raises(ValueError, match="unknown or repeated"):
        grade_set(good | rest, iod_failed=True, iod_rule=iod_rule, itf_rule=together)


@pytest.mark.parametrize(
    ("pairs", "single", "to_iod"),
    [
        # Without the single detection there is a gap of more than 237 days.
        ((0, 1, 365, 366), 180, ""),
        # The single detection must not count as a third apparition.
        ((0, 1, 2, 800), 400, "abc"),
        # A set that passes may have a single detection between its apparitions.
        ((0, 1, 2, 365, 366), 180, "abcdex"),
    ],
)
def test_a_single_detection_never_helps_a_set_to_pass(pairs, single, to_iod):
    tracklets = on_days(**{t: (d, 2) for t, d in zip("abcde", pairs, strict=False)})
    without = grade_set(tracklets)
    with_single = grade_set(tracklets | on_days(x=(single, 1)))
    assert "".join(ids(with_single.to_iod)) == to_iod
    assert ids(without.to_iod) == to_iod.replace("x", "")
    assert ("x" in with_single.rejected) is ("x" not in to_iod)


def test_a_single_detection_between_two_apparitions_is_in_neither():
    tracklets = TWO_GOOD_YEARS | on_days(x=(180, 1))
    result = grade_set(tracklets, iod_failed=True)
    assert (ids(result.to_iod), result.rejected) == ("abc def", {"x": (0,)})


def test_a_failed_iod_of_the_wrong_set_is_an_error():
    """Here the group that was fitted is a, b, c, and not the whole set."""
    with pytest.raises(ValueError, match="Give only the group that was fitted"):
        grade_set(nights(2, 2, 2, 1), iod_failed=True)


def test_version_zero_never_tries_smaller_sets():
    rule = IodCountRule()
    assert ids(grade_set(ONE_NIGHT_NEXT_YEAR, iod_rule=rule).to_iod) == "abcd"
    result = grade_set(TWO_GOOD_YEARS, iod_failed=True, iod_rule=rule)
    assert (result.to_iod, ids(result.kept)) == ((), "a e")


def test_every_detection_is_in_exactly_one_place():
    for tracklets in (ONE_NIGHT_NEXT_YEAR, TWO_GOOD_YEARS, nights(4, 1, 3, 2, 1)):
        first = grade_set(tracklets)
        fitted = [{t: tracklets[t] for t in group} for group in first.to_iod]
        assert fitted
        answers = [(tracklets, first)]
        answers += [(part, grade_set(part, iod_failed=True)) for part in fitted]
        for tracklets, r in answers:
            places = [
                (t, i)
                for group in (*r.to_iod, *r.kept, r.rejected)
                for t, positions in group.items()
                for i in positions
            ]
            everything = [(t, i) for t, d in tracklets.items() for i in range(len(d))]
            assert sorted(places) == sorted(everything)


def test_kept_groups_and_rejected_detections():
    """For the ITF, each tracklet is its own group today."""
    result = grade_set(nights(3, 4, 1, 2), iod_failed=True)
    assert result.kept == ({"a": (0, 1, 2)}, {"b": (0, 1, 2, 3)})
    assert result.rejected == {"c": (0,), "d": (0, 1)}


def test_the_result_says_which_rule_decided_and_why():
    result = grade_set(nights(2, 2, 2))
    assert result.rule == "iod-pattern-v0.1"
    assert "6 detection(s) on 3 night(s)" in result.reason
    result = grade_set(nights(3, 2))
    assert result.rule == "itf-count-v0"
    assert "fewer than 3 nights" in result.reason
    assert result.reason.endswith(
        "a tracklet needs at least 3 detections; a has 3, b has 2"
    )
    result = grade_set(nights(2, 2, 2), iod_failed=True)
    assert result.reason.startswith(
        "the IOD of this set failed; each remaining tracklet was judged alone; "
    )


def test_tracklets_that_are_already_in_the_itf_are_kept():
    result = grade_set(nights(2, 2), already_in_itf={"a"})
    assert (result.grade, result.kept) == (PARTIAL, ({"a": (0, 1)},))
    assert result.rejected == {"b": (0, 1)}
    assert "; already in the ITF: a; " in result.reason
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
    # After a failed IOD, the same set does not get another one.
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


@pytest.mark.parametrize("bad", [[{}], ["abc"], ["a", "ab"], ["x"]])
def test_impossible_smaller_sets_are_errors(bad):
    parts = [{t: nights(2, 2, 2).get(t, []) for t in part} for part in bad]
    with pytest.raises(ValueError, match="the IOD rule gave"):
        grade_set(nights(2, 2, 2), iod_rule=FixedIodRule(False, *parts))


def test_split_into_apparitions():
    assert split_into_apparitions({}) == []
    assert ids(split_into_apparitions(TWO_GOOD_YEARS)) == "abc def"
    for days, expected in ((237, "ab"), (238, "a b")):
        assert ids(split_into_apparitions(on_days(b=(days, 1), a=(0, 1)))) == expected


def test_bad_input():
    with pytest.raises(ValueError, match="no detections"):
        grade_set({})
    with pytest.raises(ValueError, match="without detections: b"):
        grade_set(nights(3, 0))
    with pytest.raises(ValueError, match="unknown tracklets: x"):
        grade_set(nights(3), already_in_itf={"x"})
    with pytest.raises(TypeError, match="not one string"):
        grade_set(nights(3), already_in_itf="a")

"""Tests of the rules, each one alone."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from association_validation import (
    Detection,
    IodCountRule,
    IodPatternRule,
    ItfCountRule,
    split_into_nights,
)

START = datetime(2028, 1, 23, 10, tzinfo=UTC)


def tracklet(n, start=START, minutes=30):
    """Make n detections, some minutes apart."""
    return [Detection(start + timedelta(minutes=minutes * i)) for i in range(n)]


def nights(*sizes):
    """Make one tracklet on each night, with these numbers of detections."""
    return {
        f"t{d}": tracklet(n, START + timedelta(days=d)) for d, n in enumerate(sizes)
    }


def test_itf_needs_three_detections_in_a_tracklet():
    result = ItfCountRule().check(nights(1, 2, 3, 4))
    assert result.kept == ({"t2": (0, 1, 2)}, {"t3": (0, 1, 2, 3)})
    assert result.reason == (
        "a tracklet needs at least 3 detections; t0 has 1, t1 has 2, t2 has 3, t3 has 4"
    )


@pytest.mark.parametrize(
    ("sizes", "passed"),
    [
        ((2, 2, 2), True),
        ((4, 4), False),  # only 2 nights
        ((3, 2, 1), False),  # 6 detections, but a single detection adds no night
        ((2, 2, 2, 1), True),  # a single detection does no harm
        ((5,), False),
    ],
)
def test_iod_needs_enough_detections_and_nights(sizes, passed):
    assert IodCountRule().check(nights(*sizes)).passed is passed


def test_iod_reason_gives_the_numbers():
    assert IodCountRule().check(nights(3, 2)).reason == (
        "5 detection(s) on 2 night(s), with an arc of 1.02 day(s) (at least 6, 3 and 1 needed)"
    )


def test_two_tracklets_on_one_date_are_one_night():
    group = nights(2, 2) | {"extra": tracklet(2, START + timedelta(hours=7))}
    assert not IodCountRule().check(group).passed


def test_a_tracklet_that_crosses_midnight_is_on_its_first_date():
    evening = datetime(2028, 1, 23, 23, 40, tzinfo=UTC)
    group = {
        "late": tracklet(3, evening, minutes=20),  # 23:40 to 00:20
        "next": tracklet(2, evening + timedelta(hours=5)),
    }
    assert "on 2 night(s)" in IodCountRule().check(group).reason


def test_each_limit_can_stop_an_iod():
    """With 3 nights the other two limits are always met, so test each one alone."""
    one_date = {f"t{h}": tracklet(2, START + timedelta(hours=h)) for h in range(3)}
    assert not IodCountRule(min_nights=1).check(one_date).passed
    assert IodCountRule(min_nights=1, min_arc=timedelta(hours=1)).check(one_date).passed
    assert not IodCountRule(min_nights=2).check(nights(3, 2)).passed
    assert IodCountRule(min_nights=2, min_detections=5).check(nights(3, 2)).passed


def pattern(*days, sizes=None):
    """Make one tracklet on each of these days, with 2 detections if no sizes are given."""
    sizes = sizes or [2] * len(days)
    return {
        f"t{k}": tracklet(n, START + timedelta(days=d))
        for k, (d, n) in enumerate(zip(days, sizes, strict=True))
    }


@pytest.mark.parametrize(
    ("days", "problem"),
    [
        ((0, 1, 2), None),
        ((0, 0.6, 1.5), "the arc is shorter than 1.6 days"),  # 3 dates, 1.52 days
        ((0, 1), "fewer than 3 nights"),
        # Exactly 3 nights: the arc must not be longer than 15 days.
        ((0, 7, 14.9), None),
        ((0, 10, 20), "only 3 night(s) in an arc of more than 15 days"),
        ((0, 7, 14, 20), None),  # 4 nights
        # 2 apparitions: 3 nights and 2 nights.
        ((0, 3, 7, 365, 368), None),
        ((0, 3, 365, 368, 371), None),
        ((0, 3, 7, 365), "too few nights in its apparitions"),
        ((0, 3, 365, 368), "too few nights in its apparitions"),
        # 3 or 4 apparitions: 3 nights in one of them.
        ((0, 400, 403, 406, 800), None),
        ((0, 3, 400, 403, 800, 803), "too few nights in its apparitions"),
        ((0, 400, 800, 1200, 1203, 1206), None),
        ((0, 3, 400, 403, 800, 1200), "too few nights in its apparitions"),
        # 5 or more: 3 nights in one of them, or 2 nights in two of them.
        ((0, 400, 800, 1200, 1600, 1603, 1606), None),
        ((0, 3, 400, 403, 800, 1200, 1600), None),
        ((0, 3, 400, 800, 1200, 1600), "too few nights in its apparitions"),
    ],
)
def test_the_pattern_of_the_nights(days, problem):
    result = IodPatternRule().check(pattern(*days))
    assert result.passed is (problem is None)
    assert (problem or "enough for an IOD") in result.reason


@pytest.mark.parametrize(
    ("sizes", "passed"),
    [
        ((2, 2, 2, 1), False),
        ((1, 2, 2, 2), False),
        ((2, 1, 2, 2), True),  # in the middle, a single detection is allowed
        ((2, 2, 1, 2), True),
        ((2, 1, 2), False),  # but it adds no night
    ],
)
def test_no_single_detection_at_the_start_or_the_end(sizes, passed):
    group = pattern(*range(len(sizes)), sizes=sizes)
    backwards = dict(reversed(group.items()))
    for tracklets in (group, backwards):  # the order of the IDs does not matter
        result = IodPatternRule().check(tracklets)
        assert result.passed is passed
        if 1 in (sizes[0], sizes[-1]):
            assert "the first or the last tracklet has fewer than 2" in result.reason


def test_the_reason_gives_the_numbers_and_every_problem():
    assert IodPatternRule().check(pattern(0, 300)).reason == (
        "4 detection(s) on 2 night(s), with an arc of 300.02 day(s); nights in each "
        "apparition: 1, 1 (fewer than 6 detections; fewer than 3 nights; only 2 night(s) in "
        "an arc of more than 15 days; too few nights in its apparitions)"
    )


def test_times_are_put_in_utc():
    hawaii = timezone(timedelta(hours=-10))
    detection = Detection(datetime(2028, 1, 23, 20, tzinfo=hawaii))
    assert detection.obstime == datetime(2028, 1, 24, 6, tzinfo=UTC)
    assert detection.obstime.date().day == 24
    assert Detection(datetime(2028, 1, 23, 20)).obstime == datetime(
        2028, 1, 23, 20, tzinfo=UTC
    )


def test_a_time_must_be_a_datetime():
    with pytest.raises(TypeError, match="must be a datetime"):
        Detection("2028-01-23T10:00:00Z")


def test_split_into_nights():
    """The input is not in the order of time, and one night crosses midnight UTC."""
    evening = datetime(2028, 1, 23, 23, 40, tzinfo=UTC)
    first = tracklet(3, evening, minutes=20)
    second = tracklet(1, evening + timedelta(days=1))
    assert split_into_nights(second + first[::-1]) == {"1": first, "2": second}
    assert split_into_nights([]) == {}


@pytest.mark.parametrize(("minutes", "n_nights"), [(864, 1), (865, 2)])
def test_a_new_night_starts_after_a_gap_of_more_than_0_6_days(minutes, n_nights):
    assert len(split_into_nights(tracklet(2, minutes=minutes))) == n_nights

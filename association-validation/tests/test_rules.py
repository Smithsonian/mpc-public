"""Tests of the two version-zero rules, each one alone."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from association_validation import Detection, IodCountRule, ItfCountRule

START = datetime(2028, 1, 23, 10, tzinfo=UTC)


def tracklet(n, start=START, minutes=30):
    """Make n detections, some minutes apart."""
    return [Detection(start + timedelta(minutes=minutes * i)) for i in range(n)]


def nights(*sizes):
    """Make one tracklet on each night, with these numbers of detections."""
    return {
        f"t{d}": tracklet(n, START + timedelta(days=d)) for d, n in enumerate(sizes)
    }


@pytest.mark.parametrize(
    ("n", "passed"), [(1, False), (2, False), (3, True), (4, True)]
)
def test_itf_needs_three_detections(n, passed):
    result = ItfCountRule().check(tracklet(n))
    assert result.passed is passed
    assert result.reason == f"{n} detection(s) in the tracklet (at least 3 needed)"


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

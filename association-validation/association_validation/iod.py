"""Question 1: is a set of tracklets worth an IOD (initial orbit determination)?"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

from association_validation.apparitions import in_order_of_time, split_into_apparitions
from association_validation.models import Tracklets


@dataclass(frozen=True)
class IodResult:
    """The answer of an IOD rule."""

    passed: bool
    reason: str
    """Why, in words."""


class IodRule(Protocol):
    """Any rule that answers question 1."""

    @property
    def name(self) -> str:
        """A short name, so that a record can say which rule was used."""
        ...

    def check(self, tracklets: Tracklets) -> IodResult:
        """Is this set worth an IOD?"""
        ...

    def smaller_sets(self, tracklets: Tracklets) -> Sequence[Tracklets]:
        """Which smaller sets should we try, if this set does not get an orbit?

        That is, if this set is not worth an IOD, or if its IOD failed. Each smaller set has
        some of the tracklets, and no tracklet is in two of them. `grade_set` tests each smaller
        set in the same way, and asks again for even smaller sets if it is not worth an IOD. No
        smaller sets: the ITF rule judges what is left.
        """
        ...


@dataclass(frozen=True)
class IodCountRule:
    """Version zero: count the detections and the nights, and measure the arc.

    - Every detection counts towards the number of detections and the arc.
    - A night is a UTC date. A tracklet counts on the date of its first detection, so a
      tracklet that crosses midnight counts once.
    - A tracklet with a single detection does not add a night.
    """

    name: str = "iod-count-v0"

    min_detections: int = 6
    """The fewest detections, in the whole set."""

    min_nights: int = 3
    """The fewest nights."""

    min_arc: timedelta = timedelta(days=1)
    """The shortest arc: the time from the first detection to the last."""

    min_tracklet_detections: int = 2
    """A tracklet adds a night only if it has at least this many detections."""

    def check(self, tracklets: Tracklets) -> IodResult:
        """Is this set worth an IOD?"""
        n_detections = sum(len(detections) for detections in tracklets.values())
        nights = _nights(tracklets, self.min_tracklet_detections)
        arc = _arc(tracklets)
        return IodResult(
            passed=(
                n_detections >= self.min_detections
                and len(nights) >= self.min_nights
                and arc >= self.min_arc
            ),
            reason=(
                f"{n_detections} detection(s) on {len(nights)} night(s), with an arc of "
                f"{_days(arc):.2f} day(s) (at least {self.min_detections}, {self.min_nights} "
                f"and {_days(self.min_arc):g} needed)"
            ),
        )

    def smaller_sets(self, tracklets: Tracklets) -> Sequence[Tracklets]:
        """Version zero does not try smaller sets."""
        return ()


@dataclass(frozen=True)
class IodPatternRule:
    """Version 0.1: look at the pattern of the nights, and not only at how many there are.

    The limits come from the MPC's rules for links between tracklets in the ITF. They are the
    parts that need only the times of the detections. The parts that need an orbit (for example
    the size of the residuals) are not here. See "Where the limits come from" in the README.

    Nights are counted as in version zero (see `IodCountRule`).

    TODO: Add a second way to pass, for a set of many single detections: at least 8 detections
    on at least 6 nights, with fewer than 30 nights from the first of these nights to the last.
    Rubin Observatory uses this for distant objects (TNOs). Before the fit, we do not know if an
    object is distant. So first decide if it is safe to use this for every object, and if such a
    set may start or end with a single detection.
    """

    name: str = "iod-pattern-v0.1"

    min_detections: int = 6
    """The fewest detections, in the whole set."""

    min_nights: int = 3
    """The fewest nights."""

    min_arc: timedelta = timedelta(days=1.6)
    """The shortest arc: the time from the first detection to the last."""

    max_three_night_arc: timedelta = timedelta(days=15)
    """The longest arc for a set that has only 3 nights."""

    min_tracklet_detections: int = 2
    """A tracklet adds a night only if it has at least this many detections. The first tracklet
    and the last tracklet of the set must have this many."""

    def check(self, tracklets: Tracklets) -> IodResult:
        """Is this set worth an IOD?"""
        n_detections = sum(len(detections) for detections in tracklets.values())
        n_nights = len(_nights(tracklets, self.min_tracklet_detections))
        arc = _arc(tracklets)
        nights_per_apparition = [
            len(_nights(apparition, self.min_tracklet_detections))
            for apparition in split_into_apparitions(tracklets)
        ]
        order = in_order_of_time(tracklets)
        ends = [len(tracklets[t]) for t in (*order[:1], *order[-1:])]

        problems = []
        if n_detections < self.min_detections:
            problems.append(f"fewer than {self.min_detections} detections")
        if n_nights < self.min_nights:
            problems.append(f"fewer than {self.min_nights} nights")
        if arc < self.min_arc:
            problems.append(f"the arc is shorter than {_days(self.min_arc):g} days")
        if n_nights <= 3 and arc > self.max_three_night_arc:
            problems.append(
                f"only {n_nights} night(s) in an arc of more than "
                f"{_days(self.max_three_night_arc):g} days"
            )
        if any(n < self.min_tracklet_detections for n in ends):
            problems.append(
                "the first or the last tracklet has fewer than "
                f"{self.min_tracklet_detections} detections"
            )
        if not _enough_nights_per_apparition(nights_per_apparition):
            problems.append("too few nights in its apparitions")

        numbers = (
            f"{n_detections} detection(s) on {n_nights} night(s), with an arc of "
            f"{_days(arc):.2f} day(s); nights in each apparition: "
            f"{', '.join(map(str, nights_per_apparition))}"
        )
        return IodResult(
            passed=not problems,
            reason=f"{numbers} ({'; '.join(problems) or 'enough for an IOD'})",
        )

    def smaller_sets(self, tracklets: Tracklets) -> Sequence[Tracklets]:
        """Remove the single detections at the two ends. If there are none, split the set.

        - If the set starts or ends with single detections, try the set without them. For
          example, 2 + 2 + 2 + 1 + 1 becomes 2 + 2 + 2. Those in the middle stay.
        - If it does not, try each apparition alone, if there is more than one.
        """
        without_single_ends = self._without_small_ends(tracklets)
        if len(without_single_ends) < len(tracklets):
            return (without_single_ends,) if without_single_ends else ()
        apparitions = split_into_apparitions(tracklets)
        return apparitions if len(apparitions) > 1 else ()

    def _without_small_ends(self, tracklets: Tracklets) -> Tracklets:
        """Remove tracklets that are too small from the start and the end, but not the middle."""
        order = in_order_of_time(tracklets)
        large = [
            k
            for k, trkid in enumerate(order)
            if len(tracklets[trkid]) >= self.min_tracklet_detections
        ]
        if not large:
            return {}
        return {t: tracklets[t] for t in order[large[0] : large[-1] + 1]}


def _enough_nights_per_apparition(nights: Sequence[int]) -> bool:
    """Check the MPC's rule for sets with more than one apparition.

    - 1 apparition: this rule asks for nothing.
    - 2 apparitions: at least 3 nights in one, and at least 2 nights in the other.
    - 3 or 4 apparitions: at least 3 nights in one of them.
    - 5 or more: at least 3 nights in one of them, or at least 2 nights in two of them.
    """
    if len(nights) < 2:
        return True
    most, second = sorted(nights, reverse=True)[:2]
    if len(nights) == 2:
        return most >= 3 and second >= 2
    return most >= 3 or (len(nights) >= 5 and second >= 2)


def _nights(tracklets: Tracklets, min_tracklet_detections: int) -> set[date]:
    """Give the UTC date of the first detection of each tracklet that is large enough."""
    return {
        min(d.obstime for d in detections).date()
        for detections in tracklets.values()
        if len(detections) >= min_tracklet_detections
    }


def _arc(tracklets: Tracklets) -> timedelta:
    """Measure the time from the first detection to the last."""
    times = [d.obstime for detections in tracklets.values() for d in detections]
    return max(times) - min(times) if times else timedelta(0)


def _days(duration: timedelta) -> float:
    return duration / timedelta(days=1)

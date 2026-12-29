"""Question 2: is a group of tracklets worth an IOD (initial orbit determination)?"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from association_validation.models import RuleResult, Tracklets


class IodRule(Protocol):
    """Any rule that answers question 2. It looks at the whole group."""

    @property
    def name(self) -> str:
        """A short name, so that a record can say which rule was used."""
        ...

    def check(self, tracklets: Tracklets) -> RuleResult:
        """Is this group worth an IOD?"""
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
    """The fewest detections, in the whole group."""

    min_nights: int = 3
    """The fewest nights."""

    min_arc: timedelta = timedelta(days=1)
    """The shortest arc: the time from the first detection to the last."""

    min_tracklet_detections: int = 2
    """A tracklet adds a night only if it has at least this many detections."""

    def check(self, tracklets: Tracklets) -> RuleResult:
        """Is this group worth an IOD?"""
        times = [[d.obstime for d in detections] for detections in tracklets.values()]
        all_times = [t for tracklet_times in times for t in tracklet_times]
        nights = {
            min(t).date() for t in times if len(t) >= self.min_tracklet_detections
        }
        arc = max(all_times) - min(all_times) if all_times else timedelta(0)
        return RuleResult(
            passed=(
                len(all_times) >= self.min_detections
                and len(nights) >= self.min_nights
                and arc >= self.min_arc
            ),
            reason=(
                f"{len(all_times)} detection(s) on {len(nights)} night(s), with an arc of "
                f"{_days(arc):.2f} day(s) (at least {self.min_detections}, {self.min_nights} "
                f"and {_days(self.min_arc):g} needed)"
            ),
        )


def _days(duration: timedelta) -> float:
    return duration / timedelta(days=1)

"""Question 2: which detections are worth keeping in the ITF (Isolated Tracklet File)?"""

from dataclasses import dataclass
from typing import Protocol

from association_validation.models import Selection, Tracklets


@dataclass(frozen=True)
class ItfResult:
    """The answer of an ITF rule."""

    kept: tuple[Selection, ...]
    """The groups of detections to keep (see `SetResult.kept`). All others are rejected."""

    reason: str
    """Why, in words."""


class ItfRule(Protocol):
    """Any rule that answers question 2.

    It gets the whole set, so it can keep detections of different nights together, or keep
    only a part of a tracklet.
    """

    @property
    def name(self) -> str:
        """A short name, so that a record can say which rule was used."""
        ...

    def check(self, tracklets: Tracklets) -> ItfResult:
        """Which detections are worth keeping in the ITF?"""
        ...


@dataclass(frozen=True)
class ItfCountRule:
    """Version zero: count the detections of each tracklet.

    It looks at each tracklet alone, and keeps all of it or nothing. It never says that two
    tracklets belong together, so each tracklet that it keeps is a group of its own.
    """

    name: str = "itf-count-v0"

    min_detections: int = 3
    """A tracklet with fewer detections than this is not worth keeping."""

    def check(self, tracklets: Tracklets) -> ItfResult:
        """Which detections are worth keeping in the ITF?"""
        kept = tuple(
            {trkid: tuple(range(len(detections)))}
            for trkid, detections in tracklets.items()
            if len(detections) >= self.min_detections
        )
        counts = ", ".join(f"{trkid} has {len(d)}" for trkid, d in tracklets.items())
        return ItfResult(
            kept,
            f"a tracklet needs at least {self.min_detections} detections; {counts}",
        )

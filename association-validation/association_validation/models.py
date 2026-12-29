"""The input and the output of the rules."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum


@dataclass(frozen=True)
class Detection:
    """One detection. Version zero uses only the time.

    Later versions will add more fields (for example the position), with default values, so
    that code written for version zero still works.
    """

    obstime: datetime
    """The time of the detection. A time without a time zone is taken to be UTC."""

    def __post_init__(self) -> None:
        """Put the time in UTC, so that all times can be compared."""
        if not isinstance(self.obstime, datetime):
            raise TypeError(
                f"obstime must be a datetime, not {type(self.obstime).__name__}"
            )
        t = self.obstime
        in_utc = t.replace(tzinfo=UTC) if t.utcoffset() is None else t.astimezone(UTC)
        object.__setattr__(self, "obstime", in_utc)


type Tracklets = Mapping[str, Sequence[Detection]]
"""A group of tracklets: each tracklet's ID, and its detections."""


class Grade(StrEnum):
    """What should happen to a tracklet."""

    REJECT = "reject"
    """Not enough detections to keep."""

    ITF = "itf"
    """Worth keeping in the Isolated Tracklet File, but not enough for an orbit yet."""

    ITF_WITH_PARTIAL_REJECTION = "itf_with_partial_rejection"
    """Some detections are worth keeping in the ITF, and the others are rejected.

    Version zero never gives this grade. It is here for the statistical rules, so that code
    that uses this package can prepare for it now.
    """

    IOD = "iod"
    """Worth an initial orbit determination."""


@dataclass(frozen=True)
class RuleResult:
    """The answer of one rule."""

    passed: bool
    reason: str
    """Why, in words. For a person to read, not for code to use."""


@dataclass(frozen=True)
class ItfResult(RuleResult):
    """The answer of an ITF rule. It can keep a part of the tracklet."""

    rejected: tuple[int, ...] = ()
    """If the rule passed: the detections to reject, by their position in the tracklet (the
    first is 0). Empty means: keep them all."""


@dataclass(frozen=True)
class GradedTracklet:
    """The grade of one tracklet, and why it has that grade."""

    grade: Grade
    reason: str
    rule: str
    """The name of the rule that decided."""

    rejected: tuple[int, ...] = ()
    """The detections to reject, by their position in the tracklet (the first is 0). All of
    them for REJECT, some of them for ITF_WITH_PARTIAL_REJECTION, and none for ITF and IOD."""

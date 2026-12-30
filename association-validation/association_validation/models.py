"""The input and the output of the package."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum


@dataclass(frozen=True)
class Detection:
    """One detection. The rules of today use only the time.

    Later versions will add more fields (for example the position), with default values, so
    that code written for this version still works.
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
"""A set of detections that may be one object: each tracklet's ID, and its detections. A
tracklet is the detections of one night (see `split_into_nights`)."""

type Selection = Mapping[str, tuple[int, ...]]
"""Some of the detections of a set: for each tracklet ID, the positions of the detections in
that tracklet (the first is 0). For example {"a": (0, 1, 2), "b": (0,)}."""


class Grade(StrEnum):
    """What should happen to a set of detections."""

    REJECT = "reject"
    """Nothing is worth keeping."""

    ITF = "itf"
    """All of it is worth keeping in the Isolated Tracklet File, but it does not get an orbit
    determination now."""

    ITF_WITH_PARTIAL_REJECTION = "itf_with_partial_rejection"
    """Some detections are worth keeping in the ITF, and the others are rejected."""

    IOD = "iod"
    """The set, or at least one part of it, is worth an initial orbit determination. Nothing is
    rejected."""

    IOD_WITH_PARTIAL_REJECTION = "iod_with_partial_rejection"
    """At least one part of the set is worth an initial orbit determination, and some other
    detections are rejected."""


@dataclass(frozen=True)
class SetResult:
    """The decision about a whole set of detections."""

    grade: Grade

    to_iod: tuple[Selection, ...]
    """The groups of detections to send for an IOD. Do one IOD for each group. There are
    groups here only if the grade is IOD or IOD_WITH_PARTIAL_REJECTION."""

    kept: tuple[Selection, ...]
    """The groups of detections to keep in the ITF. Detections are in the same group if we want
    to keep them together, as detections of one object."""

    rejected: Selection
    """The detections to reject. Every detection is in exactly one place: in one group of
    `to_iod`, in one group of `kept`, or here."""

    reason: str
    """Why, in words. For a person to read, not for code to use."""

    rule: str
    """The name of the rule that decided. If both rules decided, both names."""

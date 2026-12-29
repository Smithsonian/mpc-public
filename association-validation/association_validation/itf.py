"""Question 1: is a tracklet worth keeping in the ITF (Isolated Tracklet File)?"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from association_validation.models import Detection, ItfResult


class ItfRule(Protocol):
    """Any rule that answers question 1. It looks at one tracklet."""

    @property
    def name(self) -> str:
        """A short name, so that a record can say which rule was used."""
        ...

    def check(self, detections: Sequence[Detection]) -> ItfResult:
        """Is this tracklet, or a part of it, worth keeping in the ITF?"""
        ...


@dataclass(frozen=True)
class ItfCountRule:
    """Version zero: count the detections of the tracklet. Keep all of them, or none."""

    name: str = "itf-count-v0"

    min_detections: int = 3
    """A tracklet with fewer detections than this is not worth keeping."""

    def check(self, detections: Sequence[Detection]) -> ItfResult:
        """Is this tracklet worth keeping in the ITF?"""
        n = len(detections)
        return ItfResult(
            passed=n >= self.min_detections,
            reason=f"{n} detection(s) in the tracklet (at least {self.min_detections} needed)",
        )

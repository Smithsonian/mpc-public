"""Split detections into nights."""

from collections.abc import Iterable
from datetime import timedelta

from association_validation.models import Detection

MAX_GAP = timedelta(days=0.6)
"""A longer gap between two detections starts a new night. The MPC uses the same value to split
the tracklets that it receives."""


def split_into_nights(detections: Iterable[Detection]) -> dict[str, list[Detection]]:
    """Split the detections of one possible object into one tracklet for each night.

    The tracklets are named "1", "2", and so on, in the order of time. The detections in each
    tracklet are also in the order of time.
    """
    nights: list[list[Detection]] = []
    for detection in sorted(detections, key=lambda d: d.obstime):
        if nights and detection.obstime - nights[-1][-1].obstime <= MAX_GAP:
            nights[-1].append(detection)
        else:
            nights.append([detection])
    return {str(n): night for n, night in enumerate(nights, start=1)}

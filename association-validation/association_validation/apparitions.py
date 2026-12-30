"""Split a set of tracklets into apparitions."""

from datetime import timedelta

from association_validation.models import Tracklets

MAX_APPARITION_GAP = timedelta(days=237)
"""A longer gap starts a new apparition. An apparition is a time when we can see an object from
the Earth. Between two apparitions the object is usually too close to the Sun in the sky."""


def split_into_apparitions(tracklets: Tracklets) -> list[Tracklets]:
    """Split a set into one smaller set for each apparition, in the order of time.

    A new apparition starts if the first detection of a tracklet is more than
    `MAX_APPARITION_GAP` after all the detections before it. Tracklets are never divided.
    """
    apparitions: list[Tracklets] = []
    current: Tracklets = {}
    latest = None
    for trkid in in_order_of_time(tracklets):
        times = [d.obstime for d in tracklets[trkid]]
        if latest is not None and min(times) - latest > MAX_APPARITION_GAP:
            apparitions.append(current)
            current = {}
        current = {**current, trkid: tracklets[trkid]}
        latest = max(times) if latest is None else max(latest, *times)
    return [*apparitions, current] if current else apparitions


def in_order_of_time(tracklets: Tracklets) -> list[str]:
    """Give the tracklet IDs, in the order of the first detection of each tracklet."""
    return sorted(tracklets, key=lambda t: min(d.obstime for d in tracklets[t]))

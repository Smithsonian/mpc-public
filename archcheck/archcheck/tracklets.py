"""Build a Tracklet from arrays of times and positions.

This module does not import any adapter. So code that only reads submissions
can use it without loading the archive adapters.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from archcheck.models import Observation, Tracklet
from archcheck.timing import parse_utc_many


def make_tracklet(
    obscode: str,
    times_utc: Sequence[str | float] | np.ndarray,
    ra_deg: Sequence[float] | np.ndarray,
    dec_deg: Sequence[float] | np.ndarray,
    *,
    tracklet_id: str,
    submission_id: str = "",
    obs_ids: Sequence[str] | None = None,
    obs_sub_ids: Sequence[str] | None = None,
    program_code: str = "",
) -> Tracklet:
    """Build a Tracklet from arrays. Times are ISO UTC strings or MJD(UTC) floats.

    ``obs_sub_ids`` are the IDs that the observer or survey gave the detections
    (ADES obsSubID), if the submission gives them.
    """
    if not len(times_utc) == len(ra_deg) == len(dec_deg):
        raise ValueError("times, ra and dec must have the same length")
    ids = (
        list(obs_ids)
        if obs_ids is not None
        else [f"{submission_id}:{tracklet_id}:{i}" for i in range(len(times_utc))]
    )
    sub_ids = list(obs_sub_ids) if obs_sub_ids is not None else [""] * len(ids)
    if len(sub_ids) != len(ids):
        raise ValueError("obs_sub_ids must have one entry for each observation")
    # numpy numbers become Python floats, so they are read as MJDs.
    values = [
        float(t) if isinstance(t, np.integer | np.floating) else t for t in times_utc
    ]
    mjds = parse_utc_many(values)
    obs = tuple(
        Observation(
            obs_id=oid,
            obscode=obscode,
            mjd_utc=mjd,
            ra_deg=float(ra) % 360.0,
            dec_deg=float(dec),
            program_code=program_code.strip(),
            obs_sub_id=sub.strip(),
        )
        for oid, sub, mjd, ra, dec in zip(
            ids, sub_ids, mjds, ra_deg, dec_deg, strict=True
        )
    )
    return Tracklet(
        submission_id=submission_id,
        tracklet_id=tracklet_id,
        obscode=obscode,
        observations=obs,
    )

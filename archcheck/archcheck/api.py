"""Public entry points.

Every level runs the same three steps: plan, then execute, then decide.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime

import numpy as np

from archcheck.adapters import ADAPTER_CLASSES, ArchiveAdapter
from archcheck.cache import ExposureCache
from archcheck.config import Settings
from archcheck.executor import execute
from archcheck.models import (
    BatchResult,
    Observation,
    ObservationResult,
    Part,
    Tracklet,
    TrackletResult,
)
from archcheck.planner import build_plan
from archcheck.registry import Registry, load_registry
from archcheck.timing import parse_utc
from archcheck.verdicts import count_decisions, decide, roll_up_tracklet


class Checker:
    """Holds the registry, adapters, settings and cache for repeated checks."""

    def __init__(
        self,
        registry: Registry | None = None,
        adapters: Mapping[str, ArchiveAdapter] | None = None,
        settings: Settings | None = None,
    ) -> None:
        """Create a checker.

        By default it uses the packaged registry and one instance of each adapter.
        """
        self.registry = registry or load_registry()
        self.settings = settings or Settings()
        self.adapters: dict[str, ArchiveAdapter] = (
            dict(adapters)
            if adapters is not None
            else {n: cls() for n, cls in ADAPTER_CLASSES.items()}
        )
        self.adapter_classes = {n: type(a) for n, a in self.adapters.items()}
        self.cache = ExposureCache()

    def check_batch(
        self,
        tracklets: Iterable[Tracklet],
        *,
        part: Part = Part.A,
        now: datetime | None = None,
        received: datetime | None = None,
    ) -> BatchResult:
        """Check many tracklets with the fewest archive calls.

        ``now`` is the check time. ``received`` is when the MPC received the
        submission. Age-based routing rules use it. By default it is ``now``.
        """
        if part is not Part.A:
            raise NotImplementedError("only Part A exists so far")
        tracklets = list(tracklets)
        observations = [o for t in tracklets for o in t.observations]
        ids = [o.obs_id for o in observations]
        if len(ids) != len(set(ids)):
            raise ValueError("obs_id must be unique within a batch")
        now = now or datetime.now(UTC)
        plan = build_plan(
            observations,
            self.registry,
            self.adapter_classes,
            self.settings,
            received=received or now,
        )
        executed = execute(plan, self.adapters, self.settings, self.cache)
        results = decide(executed, self.settings, now)
        rolled = tuple(roll_up_tracklet(t, results) for t in tracklets)
        return BatchResult(
            tracklets=rolled,
            counts=count_decisions(rolled),
            n_archive_calls=executed.n_archive_calls,
        )

    def check_tracklet(
        self,
        tracklet: Tracklet,
        *,
        part: Part = Part.A,
        now: datetime | None = None,
        received: datetime | None = None,
    ) -> TrackletResult:
        """Check one tracklet (a batch of one)."""
        return self.check_batch(
            [tracklet], part=part, now=now, received=received
        ).tracklets[0]

    def check_observation(
        self,
        obscode: str,
        time_utc: str | float,
        ra_deg: float,
        dec_deg: float,
        *,
        program_code: str = "",
        part: Part = Part.A,
        now: datetime | None = None,
        received: datetime | None = None,
    ) -> ObservationResult:
        """Check one observation (a tracklet of one)."""
        t = make_tracklet(
            obscode,
            [time_utc],
            [ra_deg],
            [dec_deg],
            tracklet_id="single",
            program_code=program_code,
        )
        return self.check_tracklet(
            t, part=part, now=now, received=received
        ).observations[0]


def make_tracklet(
    obscode: str,
    times_utc: Sequence[str | float] | np.ndarray,
    ra_deg: Sequence[float] | np.ndarray,
    dec_deg: Sequence[float] | np.ndarray,
    *,
    tracklet_id: str,
    submission_id: str = "",
    obs_ids: Sequence[str] | None = None,
    program_code: str = "",
) -> Tracklet:
    """Build a Tracklet from arrays. Times are ISO UTC strings or MJD(UTC) floats."""
    if not len(times_utc) == len(ra_deg) == len(dec_deg):
        raise ValueError("times, ra and dec must have the same length")
    ids = (
        list(obs_ids)
        if obs_ids is not None
        else [f"{submission_id}:{tracklet_id}:{i}" for i in range(len(times_utc))]
    )
    obs = []
    for oid, t, ra, dec in zip(ids, times_utc, ra_deg, dec_deg, strict=True):
        iso, mjd = parse_utc(float(t) if isinstance(t, np.floating) else t)
        obs.append(
            Observation(
                obs_id=oid,
                obscode=obscode,
                time_utc=iso,
                mjd_utc=mjd,
                ra_deg=float(ra) % 360.0,
                dec_deg=float(dec),
                program_code=program_code.strip(),
            )
        )
    return Tracklet(
        submission_id=submission_id,
        tracklet_id=tracklet_id,
        obscode=obscode,
        observations=tuple(obs),
    )


_default: Checker | None = None


def _checker() -> Checker:
    global _default
    if _default is None:
        _default = Checker()
    return _default


def check_batch(
    tracklets: Iterable[Tracklet],
    *,
    part: Part = Part.A,
    now: datetime | None = None,
    received: datetime | None = None,
) -> BatchResult:
    """Check many tracklets with the default checker."""
    return _checker().check_batch(tracklets, part=part, now=now, received=received)


def check_tracklet(
    tracklet: Tracklet,
    *,
    part: Part = Part.A,
    now: datetime | None = None,
    received: datetime | None = None,
) -> TrackletResult:
    """Check one tracklet with the default checker."""
    return _checker().check_tracklet(tracklet, part=part, now=now, received=received)


def check_observation(
    obscode: str,
    time_utc: str | float,
    ra_deg: float,
    dec_deg: float,
    *,
    program_code: str = "",
    part: Part = Part.A,
    now: datetime | None = None,
    received: datetime | None = None,
) -> ObservationResult:
    """Check one observation with the default checker."""
    return _checker().check_observation(
        obscode,
        time_utc,
        ra_deg,
        dec_deg,
        program_code=program_code,
        part=part,
        now=now,
        received=received,
    )

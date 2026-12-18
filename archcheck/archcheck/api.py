"""Public entry point: ``Checker``.

Every level runs the same three steps: plan, then execute, then decide.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime

from archcheck.adapters import ADAPTER_CLASSES, ArchiveAdapter
from archcheck.config import Settings
from archcheck.executor import execute
from archcheck.models import BatchResult, ObservationResult, Tracklet, TrackletResult
from archcheck.planner import build_plan
from archcheck.registry import Registry, load_registry
from archcheck.tracklets import make_tracklet
from archcheck.verdicts import count_decisions, decide, roll_up_tracklet

__all__ = ["Checker", "make_tracklet"]


class Checker:
    """Holds the registry, adapters and settings for repeated checks."""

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
        # A missing authoritative adapter is a set-up mistake. Report it now,
        # not during a run. (A missing fallback is only skipped.)
        missing = sorted(
            {
                s.adapter
                for s in self.registry.source
                if s.status == "active"
                and s.role == "authoritative"
                and s.adapter not in self.adapters
            }
        )
        if missing:
            raise ValueError(f"active official sources have no adapter: {missing}")
        # An adapter that does not serve an obscode would fail every check of it.
        unserved = sorted(
            f"{s.obscode}/{s.adapter}"
            for s in self.registry.source
            if s.status == "active"
            and s.adapter in self.adapters
            and s.obscode not in self.adapters[s.adapter].obscodes
        )
        if unserved:
            raise ValueError(f"registry sources the adapter does not serve: {unserved}")

    def check_batch(
        self, tracklets: Iterable[Tracklet], *, now: datetime | None = None
    ) -> BatchResult:
        """Check many tracklets with the fewest archive calls. ``now`` is the check time."""
        tracklets = list(tracklets)
        observations = [o for t in tracklets for o in t.observations]
        ids = [o.obs_id for o in observations]
        if len(ids) != len(set(ids)):
            raise ValueError("obs_id must be unique within a batch")
        now = now or datetime.now(UTC)
        plan = build_plan(
            observations, self.registry, self.adapter_classes, self.settings
        )
        executed = execute(plan, self.adapters, self.settings)
        results = decide(executed, self.settings, now)
        rolled = tuple(roll_up_tracklet(t, results) for t in tracklets)
        return BatchResult(
            tracklets=rolled,
            counts=count_decisions(rolled),
            n_archive_calls=executed.n_archive_calls,
        )

    def check_tracklet(
        self, tracklet: Tracklet, *, now: datetime | None = None
    ) -> TrackletResult:
        """Check one tracklet (a batch of one)."""
        return self.check_batch([tracklet], now=now).tracklets[0]

    def check_observation(
        self,
        obscode: str,
        time_utc: str | float,
        ra_deg: float,
        dec_deg: float,
        *,
        now: datetime | None = None,
    ) -> ObservationResult:
        """Check one observation (a tracklet of one)."""
        t = make_tracklet(
            obscode,
            [time_utc],
            [ra_deg],
            [dec_deg],
            tracklet_id="single",
        )
        return self.check_tracklet(t, now=now).observations[0]

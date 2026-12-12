"""Settings and credential lookup. No secret is ever stored in the repository.

Credential lookup order for adapter ``name``:

1. An explicit argument to the adapter.
2. The environment variable ``ARCHCHECK_<NAME>_TOKEN``.
3. ``[<name>] token = "..."`` in a credentials file outside the repo:
   ``$ARCHCHECK_CREDENTIALS`` or ``~/.config/archcheck/credentials.toml``.
"""

from __future__ import annotations

import math
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from archcheck._version import __version__

DEFAULT_CREDENTIALS = Path("~/.config/archcheck/credentials.toml")


def user_agent() -> str:
    """User-Agent sent to every archive. Set the contact with ``ARCHCHECK_CONTACT``."""
    contact = os.environ.get(
        "ARCHCHECK_CONTACT", "https://github.com/Smithsonian/mpc-public"
    )
    return f"archcheck/{__version__} (Minor Planet Center; {contact})"


def resolve_credential(name: str) -> str | None:
    """Return the credential for adapter ``name``, or None if none is configured."""
    env = os.environ.get(f"ARCHCHECK_{name.upper()}_TOKEN")
    if env:
        return env
    path = Path(
        os.environ.get("ARCHCHECK_CREDENTIALS", str(DEFAULT_CREDENTIALS))
    ).expanduser()
    if not path.is_file():
        return None
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    section = data.get(name)
    if isinstance(section, dict):
        token = section.get("token")
        return str(token) if token else None
    return None


@dataclass(frozen=True)
class Tolerances:
    """How closely a reported time and position must agree with the archive, for one obscode."""

    # Largest difference between the reported time and the archive's mid-time, in seconds.
    time_s: float
    # Largest distance between the reported position and the archive's
    # position of the detection with the quoted ID, in degrees. It applies to
    # detection sources only. Footprints use ``Settings.edge_margin_deg``,
    # because that margin is about how exact a footprint's edge is.
    detection_deg: float


# Tolerances for each obscode (MPC policy, decided 2026-12-10). Data from
# different telescopes have very different precision, so one tolerance cannot
# fit all of them. An obscode that is not listed uses the defaults in Settings.
#
# This table is the first version of what should become a standard lookup
# table that the MPC maintains, with one row for each obscode (and perhaps for
# each archive or data release). It will likely move out of the code into a
# data file next to the registry, with its own version and review.
STATION_TOLERANCES: Mapping[str, Tolerances] = MappingProxyType(
    {
        # Rubin LSSTCam. Rubin's own position errors are about 0.05 arcsec,
        # and its catalogue times are given to about 1 ms.
        #
        # TEMPORARY (decided 2026-12-10): the time tolerance is 0.3 s, not the
        # 0.1 s the MPC wants. Times are checked against the visit mid-time
        # (DiaSource.midpointMjdTai), which outside submitters can get. Rubin's
        # own submissions seem to use a shutter-corrected time instead, which
        # differs from the visit mid-time by up to about 0.24 s. 0.3 s lets
        # both kinds pass. The cost: a time that is wrong by up to 0.3 s also
        # passes. Go back to 0.1 s once every submitter reports the same time,
        # for example when Rubin publishes the corrected time for every
        # detection. See README.md, rule 16, and TODO.md.
        "X05": Tolerances(time_s=0.3, detection_deg=0.1 / 3600.0),
        # Roman Wide Field Instrument.
        #
        # TEMPORARY (kept by the MPC on 2026-12-12 until the reported time for
        # Roman is defined): the time tolerance is 2 s, not the default 1 s.
        # README.md rule 17 explains it in full. In short:
        # - The detector is read up the ramp: a reset read, then reads of
        #   3.16247 s each. The archive gives start and end times, no mid-time.
        # - There are three reasonable mid-times: start + exposure_time / 2;
        #   the middle of start and end (archcheck uses this one); and the
        #   middle of the reads after the reset. They are 1.581 s (half a
        #   read) apart, for every exposure length.
        # - With 1 s, an honest submitter using either other mid-time would
        #   get REJECT. 2 s lets all three pass, with 0.42 s to spare, and
        #   still rejects a reported start or end time (exposures are 60 s or
        #   longer).
        # - Cost: a time wrong by up to 2 s also passes.
        # - Undo: when STScI has said what start_time marks and the MPC has
        #   defined the reported time, go back to 1 s or less (README.md
        #   rule 17 lists the steps).
        # The position tolerance is the default; Roman has no detection
        # source yet.
        "289": Tolerances(time_s=2.0, detection_deg=1.0 / 3600.0),
    }
)


@dataclass(frozen=True)
class Settings:
    """Tolerances and policy settings. The defaults are starting values that the MPC can tune."""

    # Defaults for an obscode that is not in ``station_tolerances``.
    time_tolerance_s: float = 1.0
    detection_margin_deg: float = 1.0 / 3600.0
    # A position this close to a footprint's edge counts as covered (all obscodes).
    edge_margin_deg: float = 10.0 / 3600.0
    station_tolerances: Mapping[str, Tolerances] = field(
        default_factory=lambda: STATION_TOLERANCES
    )
    retry_after_hours: float = 6.0
    night_gap_hours: float = 4.0
    max_split_depth: int = 6
    max_fallback_calls: int = 200
    # A source that is down (SourceUnavailable) this many times in one batch
    # is not asked again in that batch. A credential failure stops it at once.
    max_source_failures: int = 2

    def time_tolerance_for(self, obscode: str) -> float:
        """The time tolerance for this obscode, in seconds."""
        tol = self.station_tolerances.get(obscode)
        return tol.time_s if tol else self.time_tolerance_s

    def detection_margin_for(self, obscode: str) -> float:
        """The detection position tolerance for this obscode, in degrees."""
        tol = self.station_tolerances.get(obscode)
        return tol.detection_deg if tol else self.detection_margin_deg

    def __post_init__(self) -> None:
        """Refuse values that would make the checks wrong (for example a negative tolerance)."""
        for name in (
            "time_tolerance_s",
            "edge_margin_deg",
            "retry_after_hours",
            "night_gap_hours",
            "detection_margin_deg",
        ):
            value = getattr(self, name)
            if not (math.isfinite(value) and value >= 0):
                raise ValueError(f"Settings.{name} must be a number >= 0, not {value}")
        if self.max_split_depth < 0:
            raise ValueError("Settings.max_split_depth must be >= 0")
        if self.max_fallback_calls < 0:
            raise ValueError("Settings.max_fallback_calls must be >= 0")
        if self.max_source_failures < 1:
            raise ValueError("Settings.max_source_failures must be >= 1")
        for code, tol in self.station_tolerances.items():
            if not all(
                math.isfinite(v) and v >= 0 for v in (tol.time_s, tol.detection_deg)
            ):
                raise ValueError(
                    f"Settings.station_tolerances[{code!r}] must be numbers >= 0"
                )

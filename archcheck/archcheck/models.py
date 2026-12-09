"""Typed records for inputs, exposures, evidence and results.

Inside archcheck, each time is stored in two forms. One is an ISO string in a
stated time scale. The other is an MJD(UTC) float, used for arithmetic. All
conversion is in :mod:`archcheck.timing`. Nothing in this module converts time
scales.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Decision(StrEnum):
    """The main outcome for one observation."""

    PASS = "PASS"
    REJECT = "REJECT"
    UNVERIFIED = "UNVERIFIED"
    NOT_ACCEPTED = "NOT_ACCEPTED"
    EXEMPT = "EXEMPT"


class Reason(StrEnum):
    """The reason code that explains a decision."""

    MID_MATCH = "MID_MATCH"
    NO_EXPOSURE = "NO_EXPOSURE"
    START_TIME = "START_TIME"
    END_TIME = "END_TIME"
    TIME_MISMATCH = "TIME_MISMATCH"
    NOT_ACCEPTED = "NOT_ACCEPTED"
    SOURCE_DOWN = "SOURCE_DOWN"
    API_ERROR = "API_ERROR"
    CREDENTIAL_FAILED = "CREDENTIAL_FAILED"
    EXEMPT = "EXEMPT"


class TimeMatch(StrEnum):
    """How a reported time relates to one exposure."""

    MID = "MID"
    START = "START"
    END = "END"
    IN_WINDOW = "IN_WINDOW"
    OUTSIDE = "OUTSIDE"


class Part(StrEnum):
    """Which check to run. Only Part A exists so far."""

    A = "A"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------


class Observation(_Frozen):
    """One reported observation. ``time_utc`` is the reported time (the claimed mid-time)."""

    obs_id: str
    obscode: str
    time_utc: str = Field(description="ISO-8601 UTC, as reported")
    mjd_utc: float
    ra_deg: float
    dec_deg: float
    program_code: str = Field(
        default="",
        description="MPC program code as submitted (ADES prog); self-asserted",
    )


class Tracklet(_Frozen):
    """Observations of one object from one obscode, as submitted."""

    submission_id: str = ""
    tracklet_id: str
    obscode: str
    observations: tuple[Observation, ...]


# --------------------------------------------------------------------------
# What adapters return
# --------------------------------------------------------------------------


class TimeWindow(_Frozen):
    """Closed interval of exposure START times, in MJD(UTC). Both ends are included."""

    start_mjd: float
    end_mjd: float

    @property
    def length_days(self) -> float:
        """Window length in days."""
        return self.end_mjd - self.start_mjd


class SkyRegion(_Frozen):
    """A circular region on the sky. ``radius_deg`` covers every observation in a group."""

    ra_deg: float
    dec_deg: float
    radius_deg: float


class Footprint(_Frozen):
    """The area of sky that an exposure (or one CCD) covers.

    ``kind == "polygon"``: ``vertices`` are (ra, dec) in degrees, in order.
    ``kind == "circle"``: ``center`` and ``radius_deg`` describe the field.
    """

    kind: Literal["polygon", "circle"]
    vertices: tuple[tuple[float, float], ...] = ()
    center: tuple[float, float] | None = None
    radius_deg: float | None = None


class Exposure(_Frozen):
    """An exposure as the archive reports it, in its own native terms."""

    archive: str
    exposure_id: str
    ccd: str | None = None
    time_native: str = Field(description="Archive's time string, unconverted")
    time_scale: Literal["UTC", "TAI", "TT"]
    time_convention: Literal["START", "MID"]
    exptime_s: float
    footprint: Footprint
    extra: dict[str, Any] = Field(default_factory=dict)


class Coverage(_Frozen):
    """Date range that a source serves, as ISO dates. ``end`` None means there is no end date."""

    start: str
    end: str | None = None


# --------------------------------------------------------------------------
# Evidence and results
# --------------------------------------------------------------------------


class SourceAttempt(_Frozen):
    """One call to one source. It records where a result came from."""

    source: str
    role: Literal["authoritative", "fallback"]
    outcome: Literal[
        "answered", "unavailable", "api_error", "credential_failed", "skipped"
    ]
    n_exposures: int = 0
    detail: str = ""
    from_cache: bool = False


class ExposureMatch(_Frozen):
    """The matched exposure and how the observation relates to it."""

    exposure: Exposure
    mid_utc: str
    start_utc: str
    time_match: TimeMatch
    offset_from_mid_s: float
    edge_distance_deg: float = Field(description="Positive inside the footprint")


class ObservationResult(_Frozen):
    """Part A result for one observation."""

    obs_id: str
    obscode: str
    decision: Decision
    reason: Reason
    decided_by: str | None = None
    route: str | None = Field(
        default=None, description="Id of the registry routing rule that matched"
    )
    match: ExposureMatch | None = None
    attempts: tuple[SourceAttempt, ...] = ()
    hint: str = ""
    retry_after: str | None = None
    public_after: str | None = None
    registry_version: str = ""
    package_version: str = ""
    checked_at: str = ""


class TrackletResult(_Frozen):
    """Combined result for one tracklet."""

    submission_id: str
    tracklet_id: str
    obscode: str
    decision: Decision
    observations: tuple[ObservationResult, ...]


class BatchResult(_Frozen):
    """Combined result for many tracklets."""

    tracklets: tuple[TrackletResult, ...]
    counts: dict[str, int]
    n_archive_calls: int

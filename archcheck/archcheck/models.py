"""Typed records for inputs, exposures, evidence and results.

Inside archcheck, each time is stored in two forms. One is an ISO string in a
stated time scale. The other is an MJD(UTC) float, used for arithmetic. All
conversion is in :mod:`archcheck.timing`. Nothing in this module converts time
scales.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

# The largest allowed difference between ``Observation.time_utc`` and
# ``Observation.mjd_utc``, in days (about 1.7 s). It allows for a leap second.
_TIME_AGREEMENT_DAYS = 2e-5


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
    NO_DETECTION = "NO_DETECTION"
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
    ra_deg: float = Field(ge=0.0, lt=360.0)
    dec_deg: float = Field(ge=-90.0, le=90.0)
    program_code: str = Field(
        default="",
        description="MPC program code as submitted (ADES prog); self-asserted",
    )
    obs_sub_id: str = Field(
        default="",
        description="The archive's ID for this detection, as submitted (ADES obsSubID)",
    )

    @model_validator(mode="after")
    def _times_agree(self) -> Self:
        if abs(_iso_to_mjd(self.time_utc) - self.mjd_utc) > _TIME_AGREEMENT_DAYS:
            raise ValueError(
                f"{self.obs_id}: time_utc {self.time_utc} and mjd_utc {self.mjd_utc} differ"
            )
        return self


def _iso_to_mjd(iso: str) -> float:
    """Return an approximate MJD for an ISO time, without astropy.

    This is only used to check that the two time fields agree. During a leap
    second it can be wrong by up to 1 s.
    """
    day, _, clock = iso.partition("T")
    hours, minutes, seconds = [*clock.split(":"), "0", "0", "0"][:3]
    mjd_day = date.fromisoformat(day).toordinal() - date(1858, 11, 17).toordinal()
    seconds_in_day = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    return mjd_day + seconds_in_day / 86400.0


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
    time_format: Literal["isot", "mjd"] = Field(
        default="isot",
        description="How time_native is written: ISO 8601 or an MJD number",
    )
    time_scale: Literal["UTC", "TAI", "TT"]
    time_convention: Literal["START", "MID"]
    exptime_s: float
    footprint: Footprint
    source_id: str | None = Field(
        default=None,
        description=(
            "Detection sources only: the ID a submitter quotes for this detection"
            " (ADES obsSubID). Then the footprint is the detection's position."
        ),
    )
    withdrawn: bool = Field(
        default=False,
        description="The archive has withdrawn this exposure or detection",
    )
    extra: dict[str, Any] = Field(default_factory=dict)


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
    resubmit_after: str | None = Field(
        default=None,
        description="NOT_ACCEPTED only: when the data could be checked, if the route says",
    )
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

"""Typed records for inputs, exposures, evidence and results.

A reported time is stored once, as an MJD(UTC) float. An archive's time is
stored as the archive wrote it, with its scale and convention. All conversion
is in :mod:`archcheck.timing`. Nothing in this module converts time scales.

archcheck asks three questions (README.md). Each archive answer is one
``Exposure``, with one record for each kind of evidence it gives:

* the ``Exposure`` itself: an exposure exists, with these times (question 1);
* its ``Coverage``: the area it covers, or a position that the archive
  confirmed is in the image (question 2);
* an optional ``Detection``: a source that the archive measured there, found
  by the ID the submitter quotes (question 3).

Each adapter declares its ``Route``, which says which records it gives.
"""

from __future__ import annotations

import math
from enum import StrEnum
from functools import cached_property
from typing import Any, Literal, Self

from astropy.wcs import WCS
from pydantic import BaseModel, ConfigDict, Field, model_validator

from archcheck.footprint import image_wcs, polygon_problem


class Decision(StrEnum):
    """The main outcome for one observation. README.md explains each one."""

    PASS = "PASS"
    REJECT = "REJECT"
    UNVERIFIED = "UNVERIFIED"
    NOT_CHECKABLE = "NOT_CHECKABLE"


class Reason(StrEnum):
    """The reason code that explains a decision."""

    MID_MATCH = "MID_MATCH"
    SUPERSEDED_TIME = "SUPERSEDED_TIME"
    NO_EXPOSURE = "NO_EXPOSURE"
    NO_DETECTION = "NO_DETECTION"
    START_TIME = "START_TIME"
    END_TIME = "END_TIME"
    TIME_MISMATCH = "TIME_MISMATCH"
    SOURCE_DOWN = "SOURCE_DOWN"
    API_ERROR = "API_ERROR"
    CREDENTIAL_FAILED = "CREDENTIAL_FAILED"
    # UNVERIFIED: the source can only confirm, and did not, or the reported
    # time falls in an image whose coverage is unknown (README rule 18).
    INCONCLUSIVE = "INCONCLUSIVE"
    # NOT_CHECKABLE: no adapter for the obscode; the date is outside the
    # archive's coverage; the adapter is not yet validated (status "testing").
    NO_ADAPTER = "NO_ADAPTER"
    OUT_OF_COVERAGE = "OUT_OF_COVERAGE"
    NOT_VALIDATED = "NOT_VALIDATED"
    UNSUPPORTED_ID = "UNSUPPORTED_ID"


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
    """One reported observation. ``mjd_utc`` is the reported time (the claimed mid-time).

    Build observations with :func:`archcheck.make_tracklet`, which reads ISO or
    MJD times through :mod:`archcheck.timing`.
    """

    obs_id: str
    obscode: str
    mjd_utc: float = Field(allow_inf_nan=False, description="Reported time, MJD(UTC)")
    ra_deg: float = Field(ge=0.0, lt=360.0)
    dec_deg: float = Field(ge=-90.0, le=90.0)
    program_code: str = Field(
        default="",
        description="MPC program code as submitted (ADES prog). Recorded only: archcheck does not use it",
    )
    obs_sub_id: str = Field(
        default="",
        description="ID of this detection given by the observer or survey (ADES obsSubID). Some archives use the same ID",
    )


class Tracklet(_Frozen):
    """Observations of one object from one obscode, as submitted."""

    submission_id: str = ""
    tracklet_id: str
    obscode: str
    observations: tuple[Observation, ...]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.observations:
            raise ValueError(f"tracklet {self.tracklet_id} has no observations")
        other = {o.obscode for o in self.observations} - {self.obscode}
        if other:
            raise ValueError(
                f"tracklet {self.tracklet_id} is for {self.obscode},"
                f" but has observations from {sorted(other)}"
            )
        return self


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
    ``kind == "image"``: ``wcs_header`` maps the image to the sky. The edges of
    the science pixels are ``pixel_bounds`` (xmin, xmax, ymin, ymax). The
    centre of the first pixel in the file is (0, 0).
    """

    kind: Literal["polygon", "circle", "image"]
    vertices: tuple[tuple[float, float], ...] = ()
    center: tuple[float, float] | None = None
    radius_deg: float | None = None
    wcs_header: str | None = None
    pixel_bounds: tuple[float, float, float, float] | None = None

    @cached_property
    def _wcs(self) -> WCS:
        """Build the transform once per image. Only the FITS cards are stored."""
        if self.kind != "image" or not self.wcs_header or self.pixel_bounds is None:
            raise ValueError("an image footprint needs a WCS and pixel bounds")
        return image_wcs(self.wcs_header, self.pixel_bounds)

    @model_validator(mode="after")
    def _check(self) -> Self:
        # Archives sometimes return empty or NaN corners, for example for an
        # exposure with a bad WCS. Such a footprint must fail here. If it
        # did not, the containment test would say "not covered", and the
        # observation would be wrongly rejected.
        if self.kind == "image":
            # Validate the mapping here, while the caller can still report
            # the archive failure. Do this for stored results too.
            _ = self._wcs
        elif self.kind == "polygon":
            if len(self.vertices) < 3:
                raise ValueError("a polygon footprint needs 3 or more vertices")
            if not all(_finite(v) for v in self.vertices):
                raise ValueError(
                    "a polygon footprint has a vertex that is not a number"
                )
            problem = polygon_problem(self.vertices)
            if problem:
                raise ValueError(f"unusable polygon footprint: {problem}")
        else:
            if self.center is None or self.radius_deg is None:
                raise ValueError("a circle footprint needs a center and a radius")
            if not _finite(self.center) or not _finite((self.radius_deg,)):
                raise ValueError("a circle footprint has a value that is not a number")
            if not -90.0 <= self.center[1] <= 90.0:
                raise ValueError("a circle footprint has Dec outside -90 to 90 degrees")
            if not 0.0 <= self.radius_deg <= 180.0:
                raise ValueError("a circle footprint radius must be 0 to 180 degrees")
        return self


def _finite(values: tuple[float, ...]) -> bool:
    return all(math.isfinite(x) for x in values)


# How an archive answers. Each route gives these records (``ROUTE_ANSWERS``):
# "exposure_search": exposures found by time and sky region, each with the
#     area it covers (NOIRLab, NSC, CFHT);
# "position_lookup": the images that contain one position, with no area
#     (SSOIS);
# "detection_id": detections found by the ID the submitter quotes (Rubin PPDB).
Route = Literal["exposure_search", "position_lookup", "detection_id"]
# The questions that each route answers.
ROUTE_ANSWERS: dict[str, tuple[str, ...]] = {
    "exposure_search": ("exposure", "coverage"),
    "position_lookup": ("exposure", "coverage"),
    "detection_id": ("exposure", "coverage", "signal"),
}


class Coverage(_Frozen):
    """What the archive says about the sky that an exposure covers (question 2).

    ``kind == "area"``: ``footprint`` is the area that the exposure, or one
    CCD, covers. It says something about every position.

    ``kind == "point"``: the archive says only that ``position`` is inside the
    image (a position lookup), or that it measured a source there (a
    detection). It says nothing about any other position.

    ``kind == "unknown"``: the archive holds the exposure, but where it points
    cannot be known (for example a TESS image whose header has no sky WCS).
    Such an exposure never confirms or excludes a position. README rule 18.

    ``level`` is "detector" if the area is one CCD, or the archive tested the
    position itself. It is "field" if the area is the whole field of view, so
    a position in a gap between CCDs still counts as covered.
    """

    kind: Literal["area", "point", "unknown"]
    footprint: Footprint | None = None
    position: tuple[float, float] | None = None
    level: Literal["field", "detector"] = "field"

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.kind == "area":
            if self.footprint is None or self.position is not None:
                raise ValueError("area coverage needs a footprint and no position")
        elif self.kind == "unknown":
            if self.footprint is not None or self.position is not None:
                raise ValueError("unknown coverage has no footprint and no position")
        else:
            if self.position is None or self.footprint is not None:
                raise ValueError("point coverage needs a position and no footprint")
            if not _finite(self.position) or not -90.0 <= self.position[1] <= 90.0:
                raise ValueError(f"point coverage has a bad position: {self.position}")
        return self


class Detection(_Frozen):
    """A source that the archive measured in the exposure (question 3).

    Its position is the exposure's point ``Coverage``.
    """

    source_id: str = Field(
        description="The ID that a submitter quotes for this detection (ADES obsSubID)"
    )
    withdrawn: bool = Field(
        default=False, description="The archive has withdrawn this detection"
    )


class Exposure(_Frozen):
    """An exposure as the archive reports it, in its own native terms."""

    archive: str
    exposure_id: str
    ccd: str | None = None
    time_native: str = Field(description="Archive's time string, unconverted")
    time_format: Literal["isot", "mjd", "jd"] = Field(
        default="isot",
        description=(
            "How time_native is written: ISO 8601, MJD, or days counted from"
            " the Julian date time_zero_jd"
        ),
    )
    time_zero_jd: float = Field(
        default=0.0,
        allow_inf_nan=False,
        description=(
            "For time_format 'jd' only: the Julian date at which time_native"
            " is zero (the FITS JDREF). For TESS, BJDREFI + BJDREFF = 2457000."
        ),
    )
    light_time_s: float = Field(
        default=0.0,
        allow_inf_nan=False,
        description=(
            "A light-travel-time correction, in seconds, that the archive ADDED"
            " to its times, for example a barycentric correction. archcheck"
            " subtracts it to get the time at the observer. Zero when the"
            " archive gives the observer's own time."
        ),
    )
    time_scale: Literal["UTC", "TAI", "TT", "TDB"]
    time_convention: Literal["START", "MID"]
    exptime_s: float = Field(ge=0.0, allow_inf_nan=False)
    time_resolution_s: float = Field(
        default=0.0,
        ge=0.0,
        allow_inf_nan=False,
        description=(
            "0 if time_native is exact. Otherwise the step to which the archive"
            " cuts its times, for example 1.0 for whole seconds. The true time"
            " is then up to this much later than time_native"
        ),
    )
    coverage: Coverage
    detection: Detection | None = None
    superseded: bool = Field(
        default=False,
        description=(
            "From an earlier data release that the archive has since replaced,"
            " for example because its times were corrected. It never gives"
            " PASS or REJECT. See README.md rule 17."
        ),
    )
    superseded_by: str | None = Field(
        default=None,
        description=(
            "For a superseded exposure: the exposure_id of the same image in"
            " the current release, if the adapter found it."
        ),
    )
    extra: dict[str, Any] = Field(default_factory=dict)

    @property
    def source_id(self) -> str | None:
        """The detection's ID, or None if this is not a detection."""
        return self.detection.source_id if self.detection else None

    @model_validator(mode="after")
    def _check_zero(self) -> Self:
        # A zero point with another format would be silently ignored.
        if self.time_format != "jd" and self.time_zero_jd != 0.0:
            raise ValueError("time_zero_jd is only used with time_format 'jd'")
        if self.superseded_by is not None and not self.superseded:
            raise ValueError("superseded_by is only used for a superseded exposure")
        return self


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
    edge_distance_deg: float = Field(
        description="Positive inside the area covered. For point coverage, minus the distance"
    )


class Answers(_Frozen):
    """How the deciding source answered each question, for one observation.

    Each answer is for its own question alone. A PASS needs one exposure
    that answers yes to every question its route answers. None means that
    the question has no answer: the route does not answer it, or (for
    ``coverage``) the reported time falls in an image whose coverage is
    unknown (README rule 18).

    ``exposure``: an exposure (or the quoted detection) has a UTC mid-time
    that matches the reported time, wherever it points.
    ``coverage``: an exposure in the query window covers the reported
    position, whatever its time. For a detection: the quoted detection lies
    within the detection tolerance of the reported position.
    ``signal``: the archive measured a source with the quoted ID within the
    detection tolerance of the reported position.
    """

    source: str
    route: Route
    exposure: bool
    coverage: bool | None
    signal: bool | None = None


class ObservationResult(_Frozen):
    """Part A result for one observation."""

    obs_id: str
    obscode: str
    # What was checked, and how, so a stored result can be read alone.
    mjd_utc: float
    ra_deg: float
    dec_deg: float
    time_tolerance_s: float
    edge_margin_deg: float
    query_window: TimeWindow | None = None  # None if no archive was asked
    query_region: SkyRegion | None = None
    decision: Decision
    reason: Reason
    decided_by: str | None = None
    match: ExposureMatch | None = Field(
        default=None,
        description=(
            "The covering exposure that best explains the reported time. For"
            " NO_EXPOSURE it is the nearest covering exposure in the query"
            " window, if there is one (the hint may use it). None if no"
            " exposure covers the position"
        ),
    )
    coverage_level: Literal["field", "detector"] | None = Field(
        default=None,
        description=(
            "How exactly the coverage of ``match`` was tested: the whole field,"
            " or one detector. None if ``match`` is None"
        ),
    )
    answers: Answers | None = Field(
        default=None,
        description="The deciding source's answer to each question. None if no source decided",
    )
    attempts: tuple[SourceAttempt, ...] = ()
    hint: str = ""
    # SUPERSEDED_TIME only: the mid-time (UTC) of the same image in the
    # archive's current release, to tell the submitter. The observation is
    # rejected; archcheck never corrects it (README.md rule 17).
    corrected_mid_utc: str | None = None
    retry_after: str | None = None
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

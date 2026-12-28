import pytest
from pydantic import ValidationError

from archcheck import make_tracklet
from archcheck.models import Coverage, Exposure, Footprint, Observation, Tracklet

GOOD = {
    "obs_id": "o",
    "obscode": "W84",
    "mjd_utc": 57981.415763888886,
    "ra_deg": 351.3,
    "dec_deg": -1.4,
}


def test_good_observation():
    assert Observation(**GOOD).obs_id == "o"


def test_tracklet_and_observation_obscodes_must_agree():
    with pytest.raises(ValueError):
        Tracklet(tracklet_id="t", obscode="T01", observations=(Observation(**GOOD),))


def test_an_empty_tracklet_is_refused():
    with pytest.raises(ValueError):
        Tracklet(tracklet_id="t", obscode="W84", observations=())


# astropy reads both of these with only a warning ("time is after end of day").
# 2017-08-16 has no leap second, so 23:59:60 is not a real time on that day.
IMPOSSIBLE = ["2017-08-16T09:58:99.000", "2017-08-16T23:59:60.500"]


@pytest.mark.parametrize("time", IMPOSSIBLE)
def test_impossible_reported_time_is_refused(time):
    with pytest.raises(ValueError):
        make_tracklet("W84", [time], [351.3], [-1.4], tracklet_id="t")


@pytest.mark.parametrize(
    "change",
    [{"dec_deg": 91.0}, {"ra_deg": 360.0}, {"mjd_utc": float("nan")}],
    ids=["dec", "ra", "time not a number"],
)
def test_bad_observation_refused(change):
    with pytest.raises(ValidationError):
        Observation(**{**GOOD, **change})


@pytest.mark.parametrize(
    "time",
    ["2017-08-16T09:58:42.000Z", "2016-12-31T23:59:60.500"],
    ids=["ADES time with Z", "leap second"],
)
def test_make_tracklet_reads_ades_and_leap_second_times(time):
    (obs,) = make_tracklet("W84", [time], [1.0], [1.0], tracklet_id="t").observations
    assert obs.mjd_utc > 57000


NAN = float("nan")


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "polygon", "vertices": ((10, 10), (11, 10), (11, 11), (NAN, 11))},
        {"kind": "polygon", "vertices": ((10, 10), (11, 10))},
        {"kind": "circle", "center": (10.0, 10.0)},
        {"kind": "circle", "radius_deg": 1.0},
        {"kind": "circle", "center": (NAN, 10.0), "radius_deg": 1.0},
        {"kind": "circle", "center": (10.0, 10.0), "radius_deg": NAN},
        {"kind": "circle", "center": (10.0, 10.0), "radius_deg": -1.0},
    ],
)
def test_unusable_footprints_are_refused(fields):
    # A footprint like this would otherwise make a covered observation look
    # uncovered, and so wrongly reject it.
    with pytest.raises(ValidationError):
        Footprint(**fields)


FP_OK = Footprint(kind="circle", center=(10.0, 10.0), radius_deg=1.0)


@pytest.mark.parametrize("exptime", [NAN, float("inf"), -1.0])
def test_unusable_exposure_times_are_refused(exptime):
    fp = Footprint(kind="circle", center=(10.0, 10.0), radius_deg=1.0)
    with pytest.raises(ValidationError):
        Exposure(
            archive="a",
            exposure_id="e",
            time_native="2017-08-16T09:58:42",
            time_scale="UTC",
            time_convention="MID",
            exptime_s=exptime,
            coverage=Coverage(kind="area", footprint=fp),
        )


def test_tolerances_come_from_the_station_table_or_the_defaults():
    from archcheck.config import STATION_TOLERANCES, Settings, Tolerances

    s = Settings()
    assert s.time_tolerance_for("X05") == STATION_TOLERANCES["X05"].time_s == 0.3
    assert s.detection_margin_for("X05") * 3600 == pytest.approx(0.1)
    assert (s.time_tolerance_for("W84"), s.detection_margin_for("W84")) == (
        s.time_tolerance_s,
        s.detection_margin_deg,
    )
    own = Settings(
        station_tolerances={"W84": Tolerances(time_s=2.0, detection_deg=0.0)}
    )
    assert own.time_tolerance_for("W84") == 2.0
    assert own.time_tolerance_for("X05") == s.time_tolerance_s  # the table was replaced


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "area"},
        {"kind": "area", "footprint": FP_OK, "position": (10.0, 10.0)},
        {"kind": "point"},
        {"kind": "point", "position": (10.0, 10.0), "footprint": FP_OK},
        {"kind": "point", "position": (10.0, 95.0)},
        {"kind": "point", "position": (NAN, 10.0)},
    ],
    ids=[
        "area without a footprint",
        "area with a position",
        "point without a position",
        "point with a footprint",
        "point with Dec above 90",
        "point not a number",
    ],
)
def test_unusable_coverage_is_refused(fields):
    with pytest.raises(ValidationError):
        Coverage(**fields)


def test_a_source_can_have_its_own_time_tolerance():
    from archcheck.config import Settings

    s = Settings()
    assert s.with_time_tolerance("X05", None) is s
    own = s.with_time_tolerance("X05", 0.005)
    assert own.time_tolerance_for("X05") == 0.005
    assert own.detection_margin_for("X05") == s.detection_margin_for("X05")
    # Nothing else changes: not another obscode, nor the settings themselves.
    assert own.time_tolerance_for("W84") == s.time_tolerance_for("W84")
    assert s.time_tolerance_for("X05") == 0.3

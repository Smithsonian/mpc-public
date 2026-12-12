import pytest
from pydantic import ValidationError

from archcheck import make_tracklet
from archcheck.models import Exposure, Footprint, Observation

GOOD = {
    "obs_id": "o",
    "obscode": "W84",
    "mjd_utc": 57981.415763888886,
    "ra_deg": 351.3,
    "dec_deg": -1.4,
}


def test_good_observation():
    assert Observation(**GOOD).obs_id == "o"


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
            footprint=fp,
        )

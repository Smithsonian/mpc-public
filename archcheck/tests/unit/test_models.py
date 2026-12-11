import pytest
from pydantic import ValidationError

from archcheck.models import Observation

GOOD = {
    "obs_id": "o",
    "obscode": "W84",
    "time_utc": "2017-08-16T09:58:42.000",
    "mjd_utc": 57981.415763888886,
    "ra_deg": 351.3,
    "dec_deg": -1.4,
}


def test_good_observation():
    assert Observation(**GOOD).obs_id == "o"


@pytest.mark.parametrize(
    "change",
    [{"dec_deg": 91.0}, {"ra_deg": 360.0}, {"mjd_utc": 57981.5}],
    ids=["dec", "ra", "times disagree"],
)
def test_bad_observation_refused(change):
    with pytest.raises(ValidationError):
        Observation(**{**GOOD, **change})


def test_leap_second_time_is_accepted():
    Observation(
        **{**GOOD, "time_utc": "2016-12-31T23:59:60.500", "mjd_utc": 57753.99999}
    )

"""Check the optional C57 observer comparison against a recorded JPL response."""

import pytest
from conftest import CASSETTES, FakeResponse, FakeTransport, make_client

from archcheck.adapters.base import ArchiveAPIError, SourceUnavailable
from archcheck.tess_state import compare_tess_position

BODY = (CASSETTES / "tess_state" / "3176.txt").read_text()
REPORT = {
    "time_utc": "2018-08-11T06:14:42.147Z",
    "sys": "ICRF_KM",
    "ctr": 399,
    "pos1": "121472.600",
    "pos2": "207815.323",
    "pos3": "109516.158",
}


def test_tess_geocentric_position():
    transport = FakeTransport([FakeResponse(200, raw_text=BODY)])
    client = make_client(transport)
    result = compare_tess_position(**REPORT, http=client)
    assert result.reported_km == (121472.6, 207815.323, 109516.158)
    assert result.horizons_km == pytest.approx(
        (121472.60023, 207815.32170, 109516.15778), rel=0, abs=1e-5
    )
    assert result.residual_km == pytest.approx(0.001340596, abs=1e-9)
    assert client.allowed_hosts == {"ssd.jpl.nasa.gov"}
    (req,) = transport.requests
    assert req["url"] == "https://ssd.jpl.nasa.gov/api/horizons.api"
    assert req["method"] == "GET"
    params = req["params"]
    assert params["COMMAND"] == "'-95'"
    assert params["CENTER"] == "'500@399'"
    assert params["TLIST"] == "'2458341.760210035'"
    assert params["TLIST_TYPE"] == "JD"
    assert params["TIME_TYPE"] == "UT"
    assert params["OUT_UNITS"] == "KM-S"
    assert params["REF_SYSTEM"] == "ICRF"
    assert params["REF_PLANE"] == "FRAME"
    assert params["VEC_CORR"] == "NONE"


@pytest.mark.parametrize(
    "change",
    [{"ctr": "0"}, {"sys": "ICRF_AU"}, {"pos2": "nan"}, {"pos3": float("inf")}],
)
def test_bad_position_does_not_query_horizons(change):
    transport = FakeTransport()
    with pytest.raises(ValueError):
        compare_tess_position(**(REPORT | change), http=make_client(transport))
    assert not transport.requests


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("(-95)", "(-94)"),
        ("Earth (399)", "Mars (499)"),
        ("BODY CENTER", "Site"),
        ("KM-S", "AU-D"),
        ("GEOMETRIC", "APPARENT"),
        ("ICRF", "J2000"),
        ("JDUT", "JDTDB"),
        ("2458341.760210035", "2458341.760210036"),
        ("$$SOE", ""),
        ("$$EOE", "extra row\n$$EOE"),
        ("1.214726002265680E+05", "NaN"),
        ("1.214726002265680E+05", "n/a"),
    ],
)
def test_bad_horizons_answer(before, after):
    assert before in BODY
    transport = FakeTransport([FakeResponse(200, raw_text=BODY.replace(before, after))])
    with pytest.raises(ArchiveAPIError):
        compare_tess_position(**REPORT, http=make_client(transport))


def test_outage_remains_an_exception():
    transport = FakeTransport([FakeResponse(503)], repeat_last=True)
    with pytest.raises(SourceUnavailable):
        compare_tess_position(**REPORT, http=make_client(transport))

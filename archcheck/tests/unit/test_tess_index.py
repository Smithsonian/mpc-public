"""Search three real TESS indexes without downloading any FITS files."""

import json

import pytest
from conftest import CASSETTES, FakeResponse, FakeTransport, make_client

from archcheck.adapters.base import ArchiveAPIError, ResultTruncated
from archcheck.models import SkyRegion, TimeWindow
from archcheck.tess_index import _active_days, tess_candidates
from archcheck.timing import parse_utc

DIR = CASSETTES / "mast_tess"
SECTOR = (DIR / "sector.json").read_text()
SCHEDULE = (DIR / "schedule.csv").read_text()
JUNO = (DIR / "juno.xml").read_text()
NEXT = (DIR / "juno_next.xml").read_text()
REGION = SkyRegion(ra_deg=162.597211171, dec_deg=0.249182324, radius_deg=0)
START = parse_utc("2023-11-25T23:58:28Z")
WINDOW = TimeWindow(start_mjd=START, end_mjd=START)
NAME = "tess2023329235828-s0072-4-2-0267-s_ffic.fits"


def replay(*texts):
    return make_client(FakeTransport([FakeResponse(200, raw_text=t) for t in texts]))


def test_juno_index_requests_and_calibrated_only():
    client = replay(SECTOR, SCHEDULE, JUNO)
    assert tess_candidates(client, WINDOW, REGION) == [NAME]
    sectors, times, index = client.transport.requests
    assert sectors["url"] == "https://mast.stsci.edu/tesscut/api/v0.1/sector"
    assert sectors["params"] == {
        "ra": REGION.ra_deg,
        "dec": REGION.dec_deg,
        "radius": "0.10d",
    }
    assert (
        times["url"]
        == "https://tess.mit.edu/public/files/TESS_FFI_observation_times.csv"
    )
    assert index["url"] == "https://stpubdata.s3.amazonaws.com/"
    assert index["params"] == {
        "list-type": "2",
        "prefix": "tess/public/ffi/s0072/2023/329/4-2/tess202332923",
        "max-keys": 100,
    }


def test_padding_across_midnight():
    client = replay(SECTOR, SCHEDULE, JUNO, NEXT)
    region = REGION.model_copy(update={"radius_deg": 0.011})
    window = TimeWindow(
        start_mjd=START + 59 / 86400, end_mjd=parse_utc("2023-11-26T00:00:49Z")
    )
    assert tess_candidates(client, window, region) == [
        NAME,
        "tess2023330000148-s0072-4-2-0267-s_ffic.fits",
    ]
    assert client.transport.requests[0]["params"]["radius"] == "0.12d"


@pytest.mark.parametrize(
    "radius, asked",
    [(0, "0.10d"), (0.0001, "0.11d"), (0.05, "0.15d"), (0.25, "0.35d")],
)
def test_tesscut_radius_reaches_past_the_row_1_edge(radius, asked):
    """Regression (validation A2): TESScut did not list a CCD for positions
    up to 8 px (about 0.05 degree) inside its row-1 edge, at radius 0.01
    degree. The query radius now has 0.1 degree of extra reach."""
    client = replay(SECTOR, SCHEDULE, JUNO)
    region = REGION.model_copy(update={"radius_deg": radius})
    tess_candidates(client, WINDOW, region)
    assert client.transport.requests[0]["params"]["radius"] == asked


def test_schedule_keeps_entire_day_and_recognises_bad_orbit_60_end():
    assert ("0072", "2023315") in _active_days(SCHEDULE, {"2023315"})
    assert ("0026", "2020177") in _active_days(SCHEDULE, {"2020177"})
    assert ("0026", "2020190") not in _active_days(SCHEDULE, {"2020190"})


def test_miss_stops_before_bucket():
    client = replay(SECTOR, SCHEDULE)
    before_tess = TimeWindow(start_mjd=56000, end_mjd=56000)
    assert tess_candidates(client, before_tess, REGION) == []
    assert client.n_requests == 2


@pytest.mark.parametrize(
    "span, radius", [(3601, 0), (-1, 0), (0, 0.251), (0, float("nan"))]
)
def test_refuse_large_or_invalid_search_before_http(span, radius):
    client = replay()
    with pytest.raises(ValueError):
        tess_candidates(
            client,
            TimeWindow(start_mjd=START, end_mjd=START + span / 86400),
            REGION.model_copy(update={"radius_deg": radius}),
        )
    assert not client.n_requests


@pytest.mark.parametrize(
    "texts",
    [
        [(DIR / "bad_query.json").read_text()],
        [SECTOR.replace("tess-s0009-1-4", "tess-s0009-1-3")],
        [SECTOR, SCHEDULE.replace("Start Time", "Other")],
        [SECTOR, SCHEDULE.replace("2018-08-08", "2018-01-08")],
        [SECTOR, SCHEDULE, JUNO[:-30]],
        [SECTOR, SCHEDULE, NEXT],
        [SECTOR, SCHEDULE, JUNO.replace("stpubdata", "other")],
        [SECTOR, SCHEDULE, JUNO.replace("36</KeyCount>", "35</KeyCount>")],
        [SECTOR, SCHEDULE, JUNO.replace("s0072-4-2-", "s0072-4-1-", 1)],
        [SECTOR, SCHEDULE, JUNO.replace("<Key>tess/", "<Key>other/", 1)],
        [SECTOR, SCHEDULE, JUNO.replace("_ffir.fits", "_ffix.fits", 1)],
    ],
    ids=[
        "service_error",
        "detector",
        "columns",
        "reversed",
        "xml",
        "prefix",
        "bucket",
        "count",
        "ccd",
        "key",
        "type",
    ],
)
def test_malformed_index_is_an_error(texts):
    with pytest.raises(ArchiveAPIError):
        tess_candidates(replay(*texts), WINDOW, REGION)


def test_truncated_bucket_listing():
    with pytest.raises(ResultTruncated):
        tess_candidates(
            replay(SECTOR, SCHEDULE, JUNO.replace("false", "true")), WINDOW, REGION
        )


def test_refuse_excessive_number_of_detector_hours_before_bucket():
    # Simulate an overbroad response for one small cone.
    rows = [
        {
            "sectorName": f"tess-s0072-{cam}-{ccd}",
            "sector": "0072",
            "camera": str(cam),
            "ccd": str(ccd),
        }
        for cam in range(1, 5)
        for ccd in range(1, 5)
    ]
    client = replay(json.dumps({"results": rows}), SCHEDULE)
    with pytest.raises(ResultTruncated):
        tess_candidates(client, WINDOW, REGION)
    assert client.n_requests == 2

"""Times from extension 1 of calibrated SPOC images at archive.stsci.edu/missions/tess/ffi/."""

import pytest

from archcheck.adapters.mast_tess import MastTessAdapter, read_clock
from archcheck.models import Coverage, Footprint, TimeWindow
from archcheck.timing import (
    exposure_times_many,
    parse_utc,
    tess_filename_bounds,
    tess_index_dates,
)

SPOC = {
    "TIMESYS": "TDB",
    "TIMEREF": "SOLARSYSTEM",
    "TASSIGN": "SPACECRAFT",
    "TIMEUNIT": "d",
    "BJDREFI": 2457000,
    "BJDREFF": 0.0,
}
# s0001/2018/206/1-1/tess2018206215942-s0001-1-1-0120-s_ffic.fits
S1 = dict(
    SPOC,
    TSTART=1325.422540348085,
    TSTOP=1325.443373441576,
    BARYCORR=5.2957917e-03,
    TELAPSE=0.020833324972,
    EXPOSURE=0.016499993378,
)
# s0027/2020/212/4-4/tess2020212005915-s0027-4-4-0189-s_ffic.fits
S27 = dict(
    SPOC,
    TSTART=2060.541445565563,
    TSTOP=2060.548389775345,
    BARYCORR=-4.9793679e-04,
    TELAPSE=0.006944441263,
    TMOFST44=1.059999942779541,
)
# s0101/2026/060/1-1/tess2026060042915-s0101-1-1-0303-s_ffic.fits
S101 = dict(
    SPOC,
    TSTART=4100.691580821112,
    TSTOP=4100.693895403308,
    BARYCORR=3.8174808e-03,
    TELAPSE=0.002314813678,
)


@pytest.mark.parametrize(
    ("header", "mid", "duration"),
    [
        (S1, "2018-07-25T22:14:40.736", 1800),
        (S27, "2020-07-30T01:04:14.725", 600),
        (S101, "2026-03-01T04:30:53.557", 200),
    ],
)
def test_spacecraft_midpoint_and_elapsed_seconds(header, mid, duration):
    # The adapter reads the keywords; the generic core removes the stated
    # light time and converts TDB to UTC. The expected mid-times are the
    # values of the earlier TESS-specific conversion, unchanged.
    light_time_s, elapsed = read_clock(header)
    assert light_time_s == header["BARYCORR"] * 86400
    # The duration is TSTOP - TSTART, about 20 ms shorter than the nominal
    # cadence in reprocessed releases (DRN 30, section 2.1).
    assert elapsed == (header["TSTOP"] - header["TSTART"]) * 86400
    assert elapsed == pytest.approx(duration, abs=0.05)
    exposure = MastTessAdapter().exposure(
        exposure_id="x",
        time_native=str(header["TSTART"]),
        exptime_s=elapsed,
        light_time_s=light_time_s,
        coverage=Coverage(
            kind="area",
            footprint=Footprint(kind="circle", center=(0.0, 0.0), radius_deg=1.0),
        ),
    )
    (times,) = exposure_times_many([exposure])
    assert abs(parse_utc(times.mid_utc) - parse_utc(mid)) * 86400 < 0.001


@pytest.mark.parametrize(
    "bad",
    [
        {"TIMESYS": "UTC"},
        {"TIMEREF": "LOCAL"},
        {"TIMEUNIT": "s"},
        {"BJDREFI": 0},
        {"BARYCORR": float("nan")},
        {"BARYCORR": 457.556},
        {"TSTART": S1["TSTOP"]},
        {"TELAPSE": S1["EXPOSURE"]},
    ],
)
def test_bad_image_time_is_an_error(bad):
    with pytest.raises(ValueError):
        read_clock(S1 | bad)


def test_missing_correction_is_an_error():
    with pytest.raises(ValueError):
        read_clock({k: v for k, v in S1.items() if k != "BARYCORR"})


def test_filename_search_includes_both_padded_hours():
    window = TimeWindow(
        start_mjd=parse_utc("2024-02-29T22:00:15"),
        end_mjd=parse_utc("2024-02-29T23:59:00"),
    )
    assert tess_filename_bounds(window) == ("2024060215915", "2024061000000")
    assert tess_index_dates(window) == [(2024, 60, h) for h in (21, 22, 23)] + [
        (2024, 61, 0)
    ]


def test_filename_search_includes_leap_second():
    # The first instant after padding is 23:59:60 on the previous day.
    t = parse_utc("2017-01-01T00:00:59")
    window = TimeWindow(start_mjd=t, end_mjd=t)
    assert tess_filename_bounds(window) == ("2016366235960", "2017001000159")
    assert tess_index_dates(window) == [(2016, 366, 23), (2017, 1, 0)]


def test_filename_bounds_round_out_across_year():
    window = TimeWindow(
        start_mjd=parse_utc("2023-12-31T23:58:01.789"),
        end_mjd=parse_utc("2023-12-31T23:58:59.123"),
    )
    assert tess_filename_bounds(window) == ("2023365235701", "2024001000000")
    assert tess_index_dates(window) == [(2023, 365, 23), (2024, 1, 0)]

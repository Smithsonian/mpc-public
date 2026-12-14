import pytest
from astropy.time import Time

from archcheck.models import Coverage, Exposure, Footprint, TimeMatch
from archcheck.timing import (
    classify,
    exposure_times_many,
    parse_utc,
    timescale_hint,
    utc_mjd_to_tai_mjd,
)

FP = Footprint(kind="circle", center=(0.0, 0.0), radius_deg=1.0)


def exp(time_native, scale="UTC", convention="START", exptime=90.0):
    return Exposure(
        archive="t",
        exposure_id="e",
        time_native=time_native,
        time_scale=scale,
        time_convention=convention,
        exptime_s=exptime,
        coverage=Coverage(kind="area", footprint=FP),
    )


def exposure_times(exposure):
    return exposure_times_many([exposure])[0]


def tai(iso):
    return utc_mjd_to_tai_mjd(parse_utc(iso))


INCOMPLETE = [
    "2017-08-16",
    "2017-08-16T09",
    "2017-08-16T09:58",
    "2017-08-16T09:58:4",
    "2017-08-16T09:58:4.5",
    "2017-08-16T9:58:42",
]


@pytest.mark.parametrize("time", INCOMPLETE)
def test_an_incomplete_time_is_refused(time):
    # Review of #117 (PerezHz). astropy would read each one as another time.
    with pytest.raises(ValueError, match="must be YYYY-MM-DD"):
        parse_utc(time)
    with pytest.raises(ValueError, match="must be YYYY-MM-DD"):
        exposure_times(exp(time))


@pytest.mark.parametrize("tail", ["", "Z", ".0", ".000000Z"])
def test_a_complete_time_is_read_with_or_without_fraction_and_z(tail):
    assert parse_utc("2017-08-16T09:58:42" + tail) == pytest.approx(
        57981.4157638889, abs=1e-9
    )


def test_start_convention_gives_mid_half_exposure_later():
    t = exposure_times(exp("2017-08-16T09:57:57"))
    assert t.start_utc.startswith("2017-08-16T09:57:57.000")
    assert t.mid_utc.startswith("2017-08-16T09:58:42.000")


def test_mid_convention_gives_start_half_exposure_earlier():
    t = exposure_times(exp("2017-08-16T09:58:42", convention="MID"))
    assert t.start_utc.startswith("2017-08-16T09:57:57.000")


def test_tai_native_is_converted_to_utc():
    # 2017: TAI - UTC = 37 s
    t = exposure_times(exp("2017-08-16T09:58:34", scale="TAI"))
    assert t.start_utc.startswith("2017-08-16T09:57:57.000")


def test_tt_native_is_converted_to_utc():
    t = exposure_times(exp("2017-08-16T09:59:06.184", scale="TT"))
    assert t.start_utc.startswith("2017-08-16T09:57:57.000")


@pytest.mark.parametrize(
    ("reported", "expected"),
    [
        ("2017-08-16T09:58:42.000", TimeMatch.MID),
        ("2017-08-16T09:58:42.900", TimeMatch.MID),
        ("2017-08-16T09:57:57.000", TimeMatch.START),
        ("2017-08-16T09:59:27.000", TimeMatch.END),
        ("2017-08-16T09:58:10.000", TimeMatch.IN_WINDOW),
        ("2017-08-16T10:05:00.000", TimeMatch.OUTSIDE),
    ],
)
def test_classify(reported, expected):
    t = exposure_times(exp("2017-08-16T09:57:57"))
    match, _offset = classify(tai(reported), t, tolerance_s=1.0)
    assert match is expected


def test_offset_sign_and_size():
    t = exposure_times(exp("2017-08-16T09:57:57"))
    _, offset = classify(tai("2017-08-16T09:57:57"), t, 1.0)
    assert offset == pytest.approx(-45.0, abs=1e-3)


def test_exposure_across_leap_second():
    # 2016-12-31T23:59:60 was a leap second. So a 10 s exposure that starts at
    # 23:59:55 has its mid-time at 23:59:60 UTC.
    t = exposure_times(exp("2016-12-31T23:59:55", exptime=10.0))
    assert t.mid_utc.startswith("2016-12-31T23:59:60")
    end_tai = t.start_tai_mjd + 10.0 / 86400
    assert Time(end_tai, format="mjd", scale="tai").utc.isot.startswith(
        "2017-01-01T00:00:04"
    )


def test_timescale_hint_tai():
    mjd = parse_utc("2017-08-16T10:00:00")
    assert "TAI" in timescale_hint(37.0, mjd, 1.0)
    assert "TT" in timescale_hint(69.184, mjd, 1.0)
    assert timescale_hint(12.0, mjd, 1.0) == ""


def test_parse_utc_accepts_mjd_iso_and_ades_z():
    assert parse_utc(57981.5) == 57981.5
    assert parse_utc("2017-08-16T12:00:00") == pytest.approx(57981.5, abs=1e-9)
    # Every ADES obsTime ends in "Z".
    assert parse_utc("2017-08-16T12:00:00.000Z") == pytest.approx(57981.5, abs=1e-9)


def test_mjd_native_format_gives_the_same_times_as_iso():
    iso = exposure_times(exp("2013-01-17T13:10:04.224"))
    mjd = Exposure(
        **{
            **exp("2024-01-01T00:00:00").model_dump(),
            "time_native": "56309.54866",
            "time_format": "mjd",
        }
    )
    got = exposure_times(mjd)
    assert got.start_tai_mjd == pytest.approx(iso.start_tai_mjd, abs=1e-8)
    assert got.mid_utc[:19] == "2013-01-17T13:10:49"  # start + 90 s / 2


def test_mjd_native_in_tai_is_converted_to_utc():
    e = Exposure(
        **{
            **exp("x", scale="TAI").model_dump(),
            "time_native": "60867.0",
            "time_format": "mjd",
        }
    )
    assert exposure_times(e).start_utc.startswith("2025-07-10T23:59:23")  # TAI - 37 s


def _jd_exposure(**fields):
    base = {
        "archive": "a",
        "exposure_id": "x",
        "time_native": "3274.5",
        "time_format": "jd",
        "time_zero_jd": 2457000.0,
        "time_scale": "UTC",
        "time_convention": "MID",
        "exptime_s": 0.0,
        "coverage": Coverage(kind="area", footprint=FP),
    }
    return Exposure(**(base | fields))


def test_jd_format_counts_from_its_zero_point():
    (t,) = exposure_times_many([_jd_exposure()])
    # JD 2460274.5 is MJD 60274.0, 2023-11-26 00:00 UTC.
    assert t.mid_utc == "2023-11-26T00:00:00.000"


def test_light_time_is_removed_from_any_format():
    plain, corrected = exposure_times_many(
        [_jd_exposure(), _jd_exposure(light_time_s=452.5)]
    )
    shift = (parse_utc(plain.mid_utc) - parse_utc(corrected.mid_utc)) * 86400
    assert shift == pytest.approx(452.5, abs=1e-3)
    iso = exp("2024-01-01T00:00:00").model_copy(update={"light_time_s": -60.0})
    (before,), (after,) = (
        exposure_times_many([exp("2024-01-01T00:00:00")]),
        exposure_times_many([iso]),
    )
    assert (parse_utc(after.mid_utc) - parse_utc(before.mid_utc)) * 86400 == (
        pytest.approx(60.0, abs=1e-3)
    )


def test_zero_point_needs_the_jd_format():
    with pytest.raises(ValueError):
        _jd_exposure(time_format="mjd", time_native="60274.0")

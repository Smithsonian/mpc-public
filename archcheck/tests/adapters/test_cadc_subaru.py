"""cadc_subaru on answers recorded live from CADC TAP (2026-12-30)."""

import math
from pathlib import Path

import pytest
from conftest import FakeResponse, FakeTransport, exposure_times, make_client

from archcheck.adapters.base import ArchiveAPIError, ResultTruncated
from archcheck.adapters.cadc_subaru import (
    SEARCH_PAD_DEG,
    CadcSubaruAdapter,
    _centre,
)
from archcheck.adapters.hsc_field import FIELD_RADIUS_DEG
from archcheck.footprint import angular_separation_deg, contains
from archcheck.models import SkyRegion, TimeWindow

DIR = Path(__file__).parent / "cassettes" / "cadc_subaru"
ANSWER = (DIR / "tap_HSCA021804_177.775_3.905.xml").read_text()
EMPTY = (DIR / "tap_empty.xml").read_text()
# A published observation of the centaur 2001 XZ255, see the cassette README.
RA, DEC = 177.77479, 3.90456
PUBLISHED = "2015-01-25T13:45:47.980"
START_MJD = 57047.57312434028  # HSCA021804XX, 60 s
WINDOW = TimeWindow(start_mjd=START_MJD - 600 / 86400, end_mjd=START_MJD + 600 / 86400)
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)


def subaru(text):
    t = FakeTransport([FakeResponse(200, raw_text=text)])
    return CadcSubaruAdapter(http=make_client(t)), t


def find(text):
    return subaru(text)[0].find_exposures("T09", WINDOW, POINT)


def test_parses_live_answer():
    short, e = find(ANSWER)
    assert (short.exposure_id, short.exptime_s) == ("HSCA021802XX", 3.0)
    assert (e.exposure_id, e.exptime_s) == ("HSCA021804XX", 60.0)
    assert (e.time_native, e.time_format, e.time_scale, e.time_convention) == (
        "57047.57312434028",
        "mjd",
        "UTC",
        "START",
    )
    t = exposure_times(e)
    assert t.start_utc == "2015-01-25T13:45:17.943"
    assert t.mid_utc == "2015-01-25T13:45:47.943"  # 0.04 s before the published time
    assert e.extra == {"observation_id": "HSCA02180400", "target_name": "K2C01T011"}


def test_footprint_is_the_field_circle_round_the_pointing():
    e = find(ANSWER)[1]
    fp = e.coverage.footprint
    assert (fp.kind, fp.radius_deg, e.coverage.level) == (
        "circle",
        FIELD_RADIUS_DEG,
        "field",
    )
    # The pointing in SMOKA's list is 0.1 arcsec from this centre.
    assert fp.center == pytest.approx((177.330978, 3.500608), abs=1e-6)
    assert contains(fp, RA, DEC, margin_deg=0.0)[0]
    # A corner of CADC's square is 1.25 degrees out, where HSC has no CCD.
    assert not contains(fp, 178.2157, 4.3823, margin_deg=10 / 3600)[0]


def test_query_is_bounded_in_time_sky_and_rows():
    a, t = subaru(EMPTY)
    assert a.find_exposures("T09", WINDOW, POINT) == []
    p = t.requests[0]["params"]
    assert p["MAXREC"] == a.max_rows_per_query
    sent = a.query_window(WINDOW)  # the planned window, ended later
    q = p["QUERY"]
    assert f"time_bounds_lower BETWEEN {sent.start_mjd!r} AND {sent.end_mjd!r}" in q
    assert f"CIRCLE('ICRS', {RA!r}, {DEC!r}, {SEARCH_PAD_DEG!r})" in q
    assert "o.collection = 'SUBARU' AND o.instrument_name = 'HSC'" in q
    # The same rule for sky exposures as smoka_hsc.
    assert "o.type IN ('OBJECT', 'STANDARD_STAR')" in q
    assert "o.target_name <> 'TEST'" in q


def test_a_target_without_a_name_is_kept():
    assert "o.target_name IS NULL OR" in subaru(EMPTY)[0].build_query(WINDOW, POINT)
    found = find(ANSWER.replace("<TD>K2C01T011</TD>", "<TD/>"))
    assert len(found) == 2


def test_a_frame_of_zero_seconds_does_not_block_the_others():
    found = find(ANSWER.replace("<TD>3.0</TD>", "<TD>0.0</TD>"))
    assert [e.exposure_id for e in found] == ["HSCA021804XX"]


def test_a_full_answer_is_cut_off_even_if_a_frame_of_zero_seconds_is_left_out():
    a, _ = subaru(ANSWER.replace("<TD>3.0</TD>", "<TD>0.0</TD>"))
    a.max_rows_per_query = 2  # the answer has two rows
    with pytest.raises(ResultTruncated):
        a._query("T09", WINDOW, POINT)


@pytest.mark.parametrize(("old", "new"), [('unit="d"', 'unit="s"'), ('unit="s"', "")])
def test_a_changed_unit_is_an_error(old, new):
    assert old in ANSWER
    with pytest.raises(ArchiveAPIError, match="unit"):
        find(ANSWER.replace(old, new, 1))


def test_search_adds_the_radius_of_the_region():
    a, t = subaru(EMPTY)
    wide = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.5)
    a.find_exposures("T09", WINDOW, wide)
    assert f"{0.5 + SEARCH_PAD_DEG!r})" in t.requests[0]["params"]["QUERY"]


def test_search_reaches_the_edge_of_the_field_circle():
    # The circle is a little larger than CADC's square. The search has to find
    # an exposure whose circle, but not whose square, holds the position. Here the
    # position is 0.8999 degrees north of the pointing of the recorded exposure. The
    # square's northern side is measured from its corners in the recorded answer.
    e = find(ANSWER)[1]
    ra, dec = e.coverage.footprint.center
    position = (ra, dec + 0.8999)
    assert contains(e.coverage.footprint, *position, margin_deg=0.0)[0]
    side = angular_separation_deg(ra, dec, ra, 4.382343)  # great circle, see below
    middle = math.degrees(  # the northern side bends towards the pole in the middle
        math.atan(math.tan(math.radians(4.382343)) / math.cos(math.radians(0.8847)))
    )
    assert side < middle - dec < 0.8999  # so the position is outside the square
    assert position[1] - middle < SEARCH_PAD_DEG  # and the search circle meets it


@pytest.mark.parametrize(
    ("old", "new", "match"),
    [
        ("<TD>57047.57312434028</TD>", "<TD/>", "time"),
        ("<TD>60.0</TD>", "<TD/>", "time"),
        ("<TD>60.0</TD>", "<TD>-1.0</TD>", "exposure time"),
        ("<TD>60.0</TD>", "<TD>7200.0</TD>", "exposure time"),
        ("<TD>HSCA021804XX</TD>", "<TD/>", "productID"),
        ("<TD>polygon 176.4479051459381", "<TD>circle 176.4479051459381", "square"),
        ("polygon 176.4479051459381", "polygon 176.9", "not the usual square"),
        ("polygon 176.4479051459381", "polygon NaN", "outline"),
    ],
)
def test_bad_row_raises_rather_than_dropping(old, new, match):
    assert old in ANSWER
    with pytest.raises(ArchiveAPIError, match=match):
        find(ANSWER.replace(old, new, 1))


def test_a_rectangle_with_the_same_diagonal_is_refused():
    # Half widths of 0.75 and 1.0 degrees: every corner is still 1.25 degrees
    # from the centre, but the search radius would be too small.
    corners = ((179.0, -0.75), (179.0, 0.75), (181.0, 0.75), (181.0, -0.75))
    text = " ".join(f"{ra} {dec}" for ra, dec in corners)
    with pytest.raises(ArchiveAPIError, match="not the usual square"):
        _centre("x", f"polygon {text}")


@pytest.mark.parametrize(("ra", "dec"), [(0.2, 5.0), (359.9, -5.0), (10.0, 80.0)])
def test_the_centre_is_right_across_ra_zero_and_at_high_declination(ra, dec):
    half = math.tan(math.radians(0.882))
    a, d = math.radians(ra), math.radians(dec)
    text = []
    for x, y in ((-half, -half), (-half, half), (half, half), (half, -half)):
        # From the tangent plane to the sky.
        down = math.cos(d) - y * math.sin(d)
        text.append(math.degrees(a + math.atan2(x, down)) % 360.0)
        text.append(
            math.degrees(math.atan2(math.sin(d) + y * math.cos(d), math.hypot(x, down)))
        )
    centre = _centre("x", "polygon " + " ".join(map(repr, text)))
    assert angular_separation_deg(*centre, ra, dec) < 1e-6

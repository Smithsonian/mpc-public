"""noirlab_archive on answers recorded live from astroarchive.noirlab.edu (2026-12-09)."""

import pytest
from conftest import FakeResponse, FakeTransport, cassette, make_client

from archcheck.adapters.base import ArchiveAPIError, ResultTruncated
from archcheck.adapters.noirlab_archive import (
    FOV_RADIUS_DEG,
    LONGEST_EXPTIME_S,
    NoirlabArchiveAdapter,
)
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import parse_utc

# The query recorded in find_fixture_exposure.json: the planner's window for a
# mid-time of 2014-04-28T08:08:12.434684 (raw c4d_140428_080931_ori, 40 s).
MID_MJD = parse_utc("2014-04-28T08:08:12.434684")[1]
WINDOW = TimeWindow(start_mjd=MID_MJD - 1300 / 86400, end_mjd=MID_MJD + 1 / 86400)
REGION = SkyRegion(ra_deg=227.5251615214173, dec_deg=-27.026013823449265, radius_deg=0)


def live():
    return FakeResponse(200, cassette("noirlab_archive", "find_fixture_exposure"))


def adapter(*responses):
    t = FakeTransport(list(responses))
    return NoirlabArchiveAdapter(http=make_client(t)), t


def test_parses_live_answer_and_applies_start_window():
    # The live answer holds five exposures, selected by mid-time. The two that
    # start at 08:12:40 and 08:17:22 lie after the end of the window. So three
    # remain.
    a, _t = adapter(live())
    exps = a.find_exposures("W84", WINDOW, REGION)
    assert sorted(e.exposure_id for e in exps) == [
        "c4d_140428_075947_ori",
        "c4d_140428_080440_ori",
        "c4d_140428_080931_ori",
    ]
    e = next(x for x in exps if x.exposure_id == "c4d_140428_080931_ori")
    assert e.time_native == "2014-04-28T08:07:52.434684"  # header DATE-OBS, UTC
    assert (e.time_scale, e.time_convention, e.exptime_s) == ("UTC", "START", 40.0)
    assert e.footprint.kind == "circle" and e.footprint.radius_deg == FOV_RADIUS_DEG
    assert e.extra["md5sum"] == "782fe4d679d87d50590ea5cc1fcb4148"
    assert e.extra["release_date"] == "2015-10-19"


def test_every_row_inside_window_is_returned():
    a, _ = adapter(live())
    wide = TimeWindow(start_mjd=MID_MJD - 0.1, end_mjd=MID_MJD + 0.1)
    assert len(a.find_exposures("W84", wide, REGION)) == 5


def test_request_is_bounded_and_uses_explicit_utc_mid_time_range():
    a, t = adapter(live())
    a.find_exposures("W84", WINDOW, REGION)
    req = t.requests[0]
    assert req["method"] == "POST" and req["url"].startswith(
        "https://astroarchive.noirlab.edu/"
    )
    assert req["params"]["limit"] == a.max_rows_per_query
    fields = {s[0]: s[1:] for s in req["json"]["search"]}
    assert fields["instrument"] == ["decam"] and fields["proc_type"] == ["raw"]
    assert fields["obs_type"] == ["object"]
    # dateobs_min cannot be searched by range (HTTP 400). Times without a zone are read as UTC-7.
    assert "dateobs_min" not in fields
    lo, hi = fields["dateobs_center"]
    assert lo.endswith("Z") and hi.endswith("Z")
    assert parse_utc(lo[:-1])[1] == pytest.approx(WINDOW.start_mjd, abs=1e-8)
    assert parse_utc(hi[:-1])[1] == pytest.approx(
        WINDOW.end_mjd + LONGEST_EXPTIME_S / 2 / 86400, abs=1e-8
    )
    assert fields["dec_center"][0] == pytest.approx(REGION.dec_deg - FOV_RADIUS_DEG)
    assert "ra_center" in fields


def test_ra_wrap_drops_ra_constraint_but_keeps_others():
    a, t = adapter(FakeResponse(200, cassette("noirlab_archive", "find_empty")))
    a.find_exposures("W84", WINDOW, SkyRegion(ra_deg=0.3, dec_deg=0.0, radius_deg=0.1))
    fields = {s[0] for s in t.requests[0]["json"]["search"]}
    assert "ra_center" not in fields and {"dateobs_center", "dec_center"} <= fields


def test_live_empty_answer_is_empty_list():
    a, _ = adapter(FakeResponse(200, cassette("noirlab_archive", "find_empty")))
    assert a.find_exposures("W84", WINDOW, REGION) == []


def test_truncated_answer_raises():
    a, _ = adapter(live())
    a.max_rows_per_query = 5  # type: ignore[misc]
    with pytest.raises(ResultTruncated):
        a.find_exposures("W84", WINDOW, REGION)


def test_schema_change_raises():
    a, _ = adapter(
        FakeResponse(200, cassette("noirlab_archive", "find_schema_changed"))
    )
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, REGION)


def test_row_missing_values_raises_rather_than_dropping():
    body = cassette("noirlab_archive", "find_fixture_exposure")
    for key in ("dateobs_min", "file:dateobs_min"):
        body[1][key] = None
    a, _ = adapter(FakeResponse(200, body))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, REGION)


def test_unreadable_start_time_raises_rather_than_dropping():
    body = cassette("noirlab_archive", "find_fixture_exposure")
    for key in ("dateobs_min", "file:dateobs_min"):
        body[1][key] = "not a time"
    a, _ = adapter(FakeResponse(200, body))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, REGION)


def test_bad_query_answer_is_api_error():
    # Recorded live: what the server says to a range on dateobs_min.
    a, _ = adapter(FakeResponse(400, cassette("noirlab_archive", "find_bad_query")))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, REGION)


def test_unexpected_shape_raises():
    a, _ = adapter(FakeResponse(200, {"error": "x"}))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, REGION)


def test_wrong_obscode_refused():
    a, _ = adapter(live())
    with pytest.raises(ValueError):
        a.find_exposures("G96", WINDOW, REGION)

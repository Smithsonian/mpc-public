import pytest
from conftest import FakeResponse, FakeTransport, cassette, make_client

from archcheck.adapters.base import ArchiveAPIError, ResultTruncated
from archcheck.adapters.noirlab_archive import FOV_RADIUS_DEG, NoirlabArchiveAdapter
from archcheck.models import SkyRegion, TimeWindow

WINDOW = TimeWindow(start_mjd=57981.40, end_mjd=57981.45)
REGION = SkyRegion(ra_deg=351.3, dec_deg=-1.4, radius_deg=0.2)


def adapter(*responses):
    t = FakeTransport(list(responses))
    return NoirlabArchiveAdapter(http=make_client(t)), t


def test_parses_exposures(ok_two):
    a, _t = adapter(ok_two)
    exps = a.find_exposures("W84", WINDOW, REGION)
    assert [e.exposure_id for e in exps] == [
        "c4d_170816_095757_ori",
        "c4d_170816_100002_ori",
    ]
    e = exps[0]
    assert e.time_native == "2017-08-16T09:57:57.000000"
    assert (e.time_scale, e.time_convention, e.exptime_s) == ("UTC", "START", 90.0)
    assert e.footprint.kind == "circle" and e.footprint.radius_deg == FOV_RADIUS_DEG
    assert e.extra["release_date"] == "2019-02-16"


def test_request_is_bounded(ok_two):
    a, t = adapter(ok_two)
    a.find_exposures("W84", WINDOW, REGION)
    req = t.requests[0]
    assert req["method"] == "POST" and req["url"].startswith(
        "https://astroarchive.noirlab.edu/"
    )
    assert req["params"]["limit"] == a.max_rows_per_query
    fields = {s[0]: s[1:] for s in req["json"]["search"]}
    assert fields["instrument"] == ["decam"] and fields["proc_type"] == ["raw"]
    lo, hi = fields["dateobs_min"]
    assert lo.startswith("2017-08-16T09:3") and hi.startswith("2017-08-16T10:4")
    assert fields["dec_center"][0] == pytest.approx(-1.4 - 0.2 - FOV_RADIUS_DEG)
    assert "ra_center" in fields


def test_ra_wrap_drops_ra_constraint_but_keeps_others(ok_empty):
    a, t = adapter(ok_empty)
    a.find_exposures("W84", WINDOW, SkyRegion(ra_deg=0.3, dec_deg=0.0, radius_deg=0.1))
    fields = {s[0] for s in t.requests[0]["json"]["search"]}
    assert "ra_center" not in fields and {"dateobs_min", "dec_center"} <= fields


def test_empty_answer_is_empty_list(ok_empty):
    a, _ = adapter(ok_empty)
    assert a.find_exposures("W84", WINDOW, REGION) == []


def test_truncated_answer_raises(ok_two):
    a, _ = adapter(ok_two)
    a.max_rows_per_query = 2  # type: ignore[misc]
    with pytest.raises(ResultTruncated):
        a.find_exposures("W84", WINDOW, REGION)


def test_schema_change_raises():
    a, _ = adapter(
        FakeResponse(200, cassette("noirlab_archive", "find_schema_changed"))
    )
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, REGION)


def test_row_missing_values_raises_rather_than_dropping(ok_two):
    body = cassette("noirlab_archive", "find_two_exposures")
    body[1]["file:dateobs_min"] = None
    a, _ = adapter(FakeResponse(200, body))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, REGION)


def test_unexpected_shape_raises():
    a, _ = adapter(FakeResponse(200, {"error": "x"}))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, REGION)


def test_wrong_obscode_refused(ok_two):
    a, _ = adapter(ok_two)
    with pytest.raises(ValueError):
        a.find_exposures("G96", WINDOW, REGION)

"""noirlab_archive on answers recorded live from astroarchive.noirlab.edu (2026-12-09)."""

import pytest
from conftest import FakeResponse, FakeTransport, cassette, make_client

from archcheck.adapters.base import ArchiveAPIError, ResultTruncated
from archcheck.adapters.noirlab_archive import FOV_RADIUS_DEG, NoirlabArchiveAdapter
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import parse_utc

# The query recorded in find_fixture_exposure.json: the planner's window for a
# mid-time of 2014-04-28T08:08:12.434684 (raw c4d_140428_080931_ori, 40 s).
MID_MJD = parse_utc("2014-04-28T08:08:12.434684")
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
    assert e.coverage.kind == "area"
    fp = e.coverage.footprint
    assert fp.kind == "circle" and fp.radius_deg == FOV_RADIUS_DEG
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
    # The search holds the whole window, whichever way the times are rounded
    # (review of #122, PerezHz).
    sent = a.query_window(WINDOW)  # the planned window, ended later
    latest_mid = sent.end_mjd + a.max_exptime_s / 2 / 86400
    assert 0 <= (WINDOW.start_mjd - parse_utc(lo[:-1])) * 86400 <= 0.002
    assert 0 <= (parse_utc(hi[:-1]) - latest_mid) * 86400 <= 0.002
    assert fields["dec_center"][0] == pytest.approx(REGION.dec_deg - FOV_RADIUS_DEG)
    assert "ra_center" in fields


def test_ra_wrap_drops_ra_constraint_but_keeps_others():
    a, t = adapter(FakeResponse(200, cassette("noirlab_archive", "find_empty")))
    a.find_exposures("W84", WINDOW, SkyRegion(ra_deg=0.3, dec_deg=0.0, radius_deg=0.1))
    fields = {s[0] for s in t.requests[0]["json"]["search"]}
    assert "ra_center" not in fields and {"dateobs_center", "dec_center"} <= fields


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


def changed(**values):
    """The live answer, with values of the c4d_140428_080931_ori row changed.

    Both names of each field (``name`` and ``file:name``) are changed.
    """
    body = cassette("noirlab_archive", "find_fixture_exposure")
    row = next(r for r in body[1:] if "080931" in r["archive_filename"])
    for key, value in values.items():
        row[key] = row[f"file:{key}"] = value
    return body


@pytest.mark.parametrize(
    "values",
    [
        {"instrument": "mosaic3"},
        {"proc_type": "instcal"},
        {"obs_type": "flat"},
        {"dateobs_min": "2014-04-28"},
        {"dateobs_min": "2014-04-28T08:07:52"},
        {"exposure": True},
        {"exposure": "40"},
        {"exposure": 5000.0},
        {"ra_center": -999.0},
        {"dec_center": 95.0},
    ],
    ids=[
        "other instrument",
        "not raw",
        "not an object exposure",
        "date without a time",
        "time without a zone",
        "exposure time true",
        "exposure time as text",
        "exposure time too long",
        "RA -999",
        "Dec above 90",
    ],
)
def test_a_row_with_a_bad_value_is_an_api_error(values):
    # This is the official archive, so its answer can reject. A bad row must
    # not be read as some other exposure. For example, astropy reads a date
    # alone as midnight, and the exposure would leave the window: REJECT.
    a, _ = adapter(FakeResponse(200, changed(**values)))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("W84", WINDOW, REGION)


def test_the_longest_decam_exposures_are_accepted():
    # Raw DECam science exposures of up to 1600 s exist (review of #122).
    a, _ = adapter(FakeResponse(200, changed(exposure=1600.0)))
    found = a.find_exposures("W84", WINDOW, REGION)
    assert 1600.0 in [e.exptime_s for e in found]


def test_the_two_names_of_a_field_must_agree():
    body = cassette("noirlab_archive", "find_fixture_exposure")
    body[1]["file:exposure"] = 90.0
    a, _ = adapter(FakeResponse(200, body))
    with pytest.raises(ArchiveAPIError, match="disagree"):
        a.find_exposures("W84", WINDOW, REGION)


def test_an_answer_that_does_not_state_its_row_limit_is_an_api_error():
    body = cassette("noirlab_archive", "find_fixture_exposure")
    del body[0]["PARAMETERS"]
    a, _ = adapter(FakeResponse(200, body))
    with pytest.raises(ArchiveAPIError, match="row limit"):
        a.find_exposures("W84", WINDOW, REGION)


def test_an_answer_at_the_server_row_limit_is_cut_off():
    # The server may stop at a lower limit than the one we asked for. Five
    # rows at a limit of 5 may be only part of the answer.
    body = cassette("noirlab_archive", "find_fixture_exposure")
    body[0]["PARAMETERS"]["limit"] = len(body) - 1
    a, _ = adapter(FakeResponse(200, body))
    with pytest.raises(ResultTruncated):
        a.find_exposures("W84", WINDOW, REGION)


def test_a_partial_http_answer_is_an_api_error():
    a, _ = adapter(
        FakeResponse(206, cassette("noirlab_archive", "find_fixture_exposure"))
    )
    with pytest.raises(ArchiveAPIError, match="HTTP 206"):
        a.find_exposures("W84", WINDOW, REGION)


def test_exposures_have_field_coverage():
    a, _ = adapter(live())
    assert {e.coverage.level for e in a.find_exposures("W84", WINDOW, REGION)} == {
        "field"
    }

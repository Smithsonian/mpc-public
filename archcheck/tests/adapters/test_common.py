"""Checks that every adapter must pass, on answers recorded from each archive.

One row of ``CASES`` per adapter. Each file ``test_<adapter>.py`` keeps only
the tests that are specific to that archive.
"""

from dataclasses import dataclass
from pathlib import Path

import pytest
from conftest import FakeResponse, FakeTransport, cassette, make_client, votable

from archcheck.adapters import ADAPTER_CLASSES
from archcheck.adapters.base import ArchiveAPIError, ResultTruncated
from archcheck.models import SkyRegion, TimeWindow

DIR = Path(__file__).parent / "cassettes"


def text(path):
    return (DIR / path).read_text()


@dataclass(frozen=True)
class Case:
    adapter: str
    obscode: str
    full: FakeResponse  # a real answer with rows
    n_rows: int  # rows in ``full``
    empty: FakeResponse  # a real answer with no rows
    bad_query: FakeResponse  # what the archive says to a bad query
    schema_changed: FakeResponse  # ``full`` with a needed column renamed
    ids: tuple[str, ...] = ()  # detection sources only: the IDs to look up
    more: tuple[FakeResponse, ...] = ()  # answers to the queries after the first


NSC = text("datalab_nsc/tap_fixture_227.525_-27.026.xml")
SSOIS_TSV = text("cadc_ssois/fixed_227.525_-27.026.tsv")
CFHT = text("cadc_cfht/tap_1605920_150.121_2.206.xml")
MAST = text("mast_hst/tap_jf560_112.126_26.105.xml")
PPDB = text("rubin_ppdb/diasource_synthetic_three.xml")
# Invented rows, with the columns of Rubin's public DP2 schema.
DP2_COLUMNS = {
    "diaSourceId": ("long", None),
    "visit": ("long", None),
    "detector": ("short", None),
    "ra": ("double", "deg"),
    "dec": ("double", "deg"),
    "raErr": ("float", "deg"),
    "decErr": ("float", "deg"),
    "band": ("char", None),
    "midpointMjdTai": ("double", "d"),
}
DP2 = votable(
    DP2_COLUMNS,
    [[n, 2099010100001, 10, 180.0, -30.0, 1e-5, 1e-5, "r", 60900.1] for n in (1, 2, 3)],
)
DP2_VISIT = votable(
    {
        "visit": ("long", None),
        "expMidptMJD": ("double", "d"),
        "expTime": ("double", "s"),
    },
    [[2099010100001, 60900.1, 30.0]],
)

CASES = [
    Case(
        "noirlab_archive",
        "W84",
        FakeResponse(200, cassette("noirlab_archive", "find_fixture_exposure")),
        5,
        FakeResponse(200, cassette("noirlab_archive", "find_empty")),
        FakeResponse(400, cassette("noirlab_archive", "find_bad_query")),
        FakeResponse(200, cassette("noirlab_archive", "find_schema_changed")),
    ),
    Case(
        "datalab_nsc",
        "W84",
        FakeResponse(200, raw_text=NSC),
        9,
        FakeResponse(200, raw_text=text("datalab_nsc/tap_empty_10.0_85.0.xml")),
        FakeResponse(200, raw_text=text("datalab_nsc/tap_bad_column.xml")),
        FakeResponse(200, raw_text=NSC.replace('name="ra4"', 'name="rax"')),
    ),
    Case(
        "cadc_ssois",
        "W84",
        FakeResponse(200, raw_text=SSOIS_TSV),
        431,
        FakeResponse(200, raw_text=text("cadc_ssois/fixed_empty_10.0_85.0.tsv")),
        FakeResponse(200, raw_text=""),  # SSOIS answers a bad request with nothing
        FakeResponse(200, raw_text=SSOIS_TSV.replace("Date/Time", "MJD", 1)),
    ),
    Case(
        "cadc_cfht",
        "T14",
        FakeResponse(200, raw_text=CFHT),
        1,
        FakeResponse(200, raw_text=text("cadc_cfht/tap_empty.xml")),
        FakeResponse(400, raw_text=text("cadc_cfht/tap_bad_column.txt")),
        FakeResponse(200, raw_text=CFHT.replace('name="time_exposure"', 'name="texp"')),
    ),
    Case(
        "mast_hst",
        "250",
        FakeResponse(200, raw_text=MAST),
        4,  # 2 exposures, one Exposure for each of their 2 CCD polygons
        FakeResponse(200, raw_text=text("mast_hst/tap_empty.xml")),
        FakeResponse(400, raw_text=text("mast_hst/tap_bad_column.xml")),
        FakeResponse(200, raw_text=MAST.replace('name="t_exptime"', 'name="texp"')),
    ),
    Case(
        "rubin_dp2",
        "X05",
        FakeResponse(200, raw_text=DP2),
        3,
        FakeResponse(200, raw_text=votable(DP2_COLUMNS, [])),
        FakeResponse(400, raw_text=text("rubin_dp2/bad_column_400.xml")),
        FakeResponse(200, raw_text=DP2.replace('name="band"', 'name="filter"')),
        ids=("LSST-DP2-DS-1", "LSST-DP2-DS-2"),
        more=(FakeResponse(200, raw_text=DP2_VISIT),),
    ),
    Case(
        "rubin_ppdb",
        "X05",
        FakeResponse(200, raw_text=PPDB),
        3,
        FakeResponse(200, raw_text=text("rubin_ppdb/diasource_empty_ids_1_2.xml")),
        FakeResponse(400, raw_text=text("rubin_ppdb/bad_column.xml")),
        FakeResponse(200, raw_text=PPDB.replace('name="band"', 'name="filter"')),
        # Two IDs, so that the three-row answer can test the row limit.
        ids=("LSST-AP-DS-9099010100001000001", "LSST-AP-DS-9099010100001000002"),
    ),
]
# Wide enough to hold every row of each ``full`` answer.
WINDOW = TimeWindow(start_mjd=50000.0, end_mjd=62000.0)  # 1995 to 2028
REGION = SkyRegion(ra_deg=180.0, dec_deg=0.0, radius_deg=0.0)


def run(case, response, **attrs):
    t = FakeTransport([response, *case.more])
    a = ADAPTER_CLASSES[case.adapter](http=make_client(t), credential="test-token")
    for k, v in attrs.items():
        setattr(a, k, v)
    return a.find_exposures(case.obscode, WINDOW, REGION, case.ids), t


@pytest.fixture(params=CASES, ids=[c.adapter for c in CASES])
def case(request):
    return request.param


def test_every_adapter_is_in_the_table():
    assert sorted(c.adapter for c in CASES) == sorted(ADAPTER_CLASSES)


def test_full_answer_gives_one_exposure_per_row(case):
    exposures, t = run(case, case.full)
    assert len(exposures) == case.n_rows
    assert {e.archive for e in exposures} == {case.adapter}
    cls = ADAPTER_CLASSES[case.adapter]
    assert {(e.time_scale, e.time_convention, e.time_format) for e in exposures} == {
        (cls.time_scale, cls.time_convention, cls.time_format)
    }
    assert len(t.requests) == 1 + len(case.more)


def test_empty_answer_is_empty_list(case):
    assert run(case, case.empty)[0] == []


def test_bad_query_is_api_error(case):
    with pytest.raises(ArchiveAPIError):
        run(case, case.bad_query)


def test_markup_instead_of_data_is_api_error(case):
    with pytest.raises(ArchiveAPIError):
        run(case, FakeResponse(200, raw_text="<html>maintenance</html>"))


def test_schema_change_is_api_error(case):
    with pytest.raises(ArchiveAPIError):
        run(case, case.schema_changed)


def test_row_limit_is_truncation(case):
    with pytest.raises(ResultTruncated):
        run(case, case.full, max_rows_per_query=case.n_rows)


def test_wrong_obscode_is_refused_before_any_request(case):
    t = FakeTransport([])
    a = ADAPTER_CLASSES[case.adapter](http=make_client(t), credential="test-token")
    with pytest.raises(ValueError):
        a.find_exposures("ZZZ", WINDOW, REGION)
    assert t.requests == []


def test_other_hosts_are_refused_before_sending(case):
    t = FakeTransport([case.full])
    a = ADAPTER_CLASSES[case.adapter](http=make_client(t), credential="test-token")
    with pytest.raises(ArchiveAPIError, match="allowed_hosts"):
        a.http.request_text("GET", "https://evil.example/steal")
    assert t.requests == []


def test_full_database_is_unavailable_not_an_api_error():
    # Data Lab answered like this on 2026-12-10 (QUERY_STATUS ERROR, HTTP 200).
    from archcheck.adapters.base import SourceUnavailable
    from archcheck.adapters.tap import tap_query

    body = (
        '<?xml version="1.0"?><VOTABLE version="1.3" xmlns="http://www.ivoa.net/xml/VOTable/v1.3">'
        '<RESOURCE type="results"><INFO name="QUERY_STATUS" value="ERROR">'
        "PSQLException: FATAL: sorry, too many clients already</INFO></RESOURCE></VOTABLE>"
    )
    t = FakeTransport([FakeResponse(200, raw_text=body)])
    with pytest.raises(SourceUnavailable):
        tap_query(
            make_client(t),
            "https://datalab.noirlab.edu/tap/sync",
            "SELECT 1",
            columns=("a",),
            max_rows=10,
            service="NSC TAP",
        )

"""The NSC DR2 detection lookup for DECam (W84), and NSC-first measurement.

The recorded answer (tests/imaging/data/nsc, 29 December 2026) is Data
Lab's reply for the reported position of (566442) at
2017-01-09T06:49:15.775 UTC, in exposure c4d_170109_065135. It holds that
object's row in this exposure and in the one before it (c4d_170109_064807).
"""

import math
from pathlib import Path

import pytest
from conftest import FakeResponse

from archcheck.adapters.base import ArchiveAPIError, HttpClient, SourceUnavailable
from archcheck.imaging import decam, nsc, w84

DATA = Path(__file__).parent / "data" / "nsc"
ANSWER = (DATA / "meas_c4d_170109_065135.csv").read_bytes()
STEM = "c4d_170109_065135"
POS = (160.30808, 26.71047)
MID = "2017-01-09T06:49:15.775"


class Service:
    """Answers like Data Lab's query service."""

    def __init__(self, body: bytes = ANSWER, status: int = 200) -> None:
        self.body, self.status = body, status
        self.requests: list[dict] = []

    def __call__(self, method, url, **kwargs):
        self.requests.append({"method": method, "url": url, **kwargs})
        assert url == nsc.QUERY_URL
        return FakeResponse(self.status, self.body)


def client(service: Service) -> HttpClient:
    return HttpClient(
        rate_limit_per_s=1000.0,
        transport=service,
        sleep=lambda s: None,
        allowed_hosts=frozenset({nsc.HOST}),
        max_retries=0,
        max_timeout_retries=0,
    )


def test_the_detection_in_part_as_exposure_is_matched():
    service = Service()
    c = nsc.find_detection(STEM, *POS, MID, http=client(service))
    assert c.status is nsc.NscStatus.MATCHED
    # The row from the exposure before it is not counted.
    assert c.rows_in_exposure == 1
    assert c.nearest is not None and c.nearest.measid == "c4d.607945.53.309"
    assert c.nearest.exposure == "c4d_170109_065135_ooi_z_ls9"
    assert c.nearest.separation_arcsec == pytest.approx(0.13, abs=0.01)
    assert c.nearest.band == "z" and c.nearest.mag_auto == pytest.approx(
        21.798, abs=1e-3
    )
    # NSC's mjd is the exposure start, before the reported mid-time.
    assert c.nearest.start_mjd < decam.Time(MID, scale="utc").mjd
    (req,) = service.requests
    assert req["headers"]["X-DL-AuthToken"] == nsc.ANONYMOUS_TOKEN
    assert req["params"]["ofmt"] == "csv" and req["params"]["async"] == "false"


def test_a_row_further_than_the_match_radius_is_no_match():
    ra, dec = POS
    far = (ra, dec + 2.0 / 3600)  # 2 arcsec north
    c = nsc.find_detection(STEM, *far, MID, http=client(Service()))
    assert c.status is nsc.NscStatus.NO_MATCH
    assert c.nearest is not None and c.nearest.separation_arcsec > 1.5


def test_only_another_exposures_row_is_no_match():
    c = nsc.find_detection("c4d_170109_070000", *POS, MID, http=client(Service()))
    assert c.status is nsc.NscStatus.NO_MATCH
    assert c.nearest is None and c.rows_in_exposure == 0


def test_an_empty_answer_is_no_match():
    body = ANSWER.split(b"\n", 1)[0] + b"\n"
    c = nsc.find_detection(STEM, *POS, MID, http=client(Service(body)))
    assert c.status is nsc.NscStatus.NO_MATCH and c.nearest is None


def test_after_nsc_dr2_nothing_is_asked():
    service = Service()
    c = nsc.find_detection(STEM, *POS, "2021-09-09T03:29:26", http=client(service))
    assert c.status is nsc.NscStatus.OUT_OF_COVERAGE
    assert service.requests == []


def test_a_busy_service_is_unavailable_not_no_match():
    body = b"Error: org.springframework...CannotGetJdbcConnectionException: pool error Timeout waiting for idle object"
    with pytest.raises(SourceUnavailable, match="busy"):
        nsc.find_detection(STEM, *POS, MID, http=client(Service(body)))


@pytest.mark.parametrize(
    "body",
    [
        b"Error: syntax error at or near FROM",
        b"<html>Internal error</html>",
        b"measid,ra,dec\n1,2,3\n",  # other columns
        b"",
    ],
)
def test_an_answer_that_cannot_be_trusted_is_refused(body):
    with pytest.raises(ArchiveAPIError):
        nsc.find_detection(STEM, *POS, MID, http=client(Service(body)))


def test_a_full_answer_is_refused(monkeypatch):
    monkeypatch.setattr(nsc, "MAX_ROWS", 2)
    with pytest.raises(ArchiveAPIError, match="row limit"):
        nsc.find_detection(STEM, *POS, MID, http=client(Service()))


def test_a_row_without_a_position_is_refused():
    header, row = ANSWER.decode().splitlines()[:2]
    bad = row.split(",")
    bad[3] = "nan"
    body = f"{header}\n{','.join(bad)}\n".encode()
    with pytest.raises(ArchiveAPIError, match="lacks"):
        nsc.find_detection(STEM, *POS, MID, http=client(Service(body)))


@pytest.mark.parametrize(
    ("stem", "ra", "dec"),
    [
        ("c4d_170109_065135_ori", 10.0, 0.0),  # a raw name, not a stem
        (STEM, math.nan, 0.0),
        (STEM, 360.0, 0.0),
        (STEM, 10.0, 91.0),
    ],
)
def test_bad_input_is_refused(stem, ra, dec):
    with pytest.raises(ValueError):
        nsc.find_detection(stem, ra, dec, MID, http=client(Service()))


def test_the_query_holds_only_numbers_and_wraps_at_ra_zero():
    q = nsc.build_query(0.0001, 10.0, 57000.5)
    assert "(ra >= 359.99" in q and "OR ra <= 0.00" in q
    q = nsc.build_query(359.9999, 10.0, 57000.5)
    assert "(ra >= 359.99" in q and "OR ra <= 0.00" in q
    q = nsc.build_query(160.0, -30.0, 57000.5)
    assert "ra BETWEEN 159.99" in q and "mjd BETWEEN 57000.49" in q
    assert q.startswith("SELECT measid, objectid, exposure, ra, dec, mjd")
    assert "'" not in q and ";" not in q


PRODUCTS = decam.InstcalProducts(
    stem=STEM,
    version="ls9",
    band="z",
    image="1" * 32,
    wtmap="2" * 32,
    dqmask="3" * 32,
)


def test_an_nsc_match_answers_without_the_image(monkeypatch):
    calls = []
    monkeypatch.setattr(
        w84.decam, "measure_instcal", lambda *a, **k: calls.append(a) or None
    )
    s = w84.measure_w84(PRODUCTS, *POS, MID, nsc_http=client(Service()))
    assert s.answered_by == "nsc" and s.pixels is None and calls == []
    assert s.nsc is not None and s.nsc.status is nsc.NscStatus.MATCHED


@pytest.mark.parametrize(
    ("service", "mid", "status", "error"),
    [
        (
            Service(ANSWER.split(b"\n", 1)[0] + b"\n"),
            MID,
            nsc.NscStatus.NO_MATCH,
            None,
        ),
        (Service(), "2021-09-09T03:29:26", nsc.NscStatus.OUT_OF_COVERAGE, None),
        (
            Service(b"Error: pool error Timeout waiting for idle object"),
            MID,
            None,
            "SourceUnavailable",
        ),
        (Service(b"", status=503), MID, None, "SourceUnavailable"),
        (Service(b"<html>?</html>"), MID, None, "ArchiveAPIError"),
    ],
)
def test_without_an_nsc_match_the_image_is_measured(
    monkeypatch, service, mid, status, error
):
    calls = []
    measured = decam.DecamMeasurement.model_construct(stem=STEM)

    def fake(products, ra, dec, **kwargs):
        calls.append((products.stem, ra, dec))
        return measured

    monkeypatch.setattr(w84.decam, "measure_instcal", fake)
    s = w84.measure_w84(PRODUCTS, *POS, mid, nsc_http=client(service))
    assert calls == [(STEM, *POS)]
    assert s.answered_by == "pixels" and s.pixels is measured
    assert (s.nsc.status if s.nsc else None) is status
    assert (s.nsc_error or "").split(":")[0] == (error or "")

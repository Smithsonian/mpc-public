"""End-to-end single-image tests using Metis and the public calibration data."""

from pathlib import Path

import numpy as np
import pytest
from conftest import CASSETTES, FakeResponse, make_client

from archcheck.adapters.base import ArchiveAPIError
from archcheck.adapters.mast_tess import MastTessAdapter
from archcheck.imaging import TessMeasurement, measure_ffi

DATA = Path(__file__).parent / "data"
NAME = "tess2023297115829-s0071-3-4-0266-s_ffic.fits"
RA, DEC = 96.22561561, 23.528260973
RANGES = {
    "0-23039": CASSETTES / "mast_tess/metis.fits.header",
    "17775360-17798399": DATA / "uncertainty.header",
    "10084992-10144799": DATA / "science.rows",
    "27857472-27917279": DATA / "uncertainty.rows",
}


def replay(damage=None):
    def transport(method, url, **kwargs):
        assert method == "GET"
        interval = kwargs["headers"]["Range"].removeprefix("bytes=")
        if url.endswith(NAME):
            assert (
                url
                == "https://archive.stsci.edu/missions/tess/ffi/s0071/2023/297/3-4/"
                + NAME
            )
            path = RANGES[interval]
            size = 35547840
        else:
            assert interval == "0-115199"
            assert "/start_s0004/cam3_ccd4/" in url
            path = DATA / url.split("/")[-1]
            size = 230400
        body = path.read_bytes()
        if path.name == damage:
            if damage == "uncertainty.header":
                body = body.replace(b"uncert", b"broken")
            else:
                a = np.frombuffer(body, dtype=">f4").copy().reshape(7, -1)
                a[3, 130] = np.nan if damage == "science.rows" else 0
                body = a.tobytes()
        return FakeResponse(206, body, {"Content-Range": f"bytes {interval}/{size}"})

    return make_client(transport)


def test_named_file():
    http = replay()
    m = measure_ffi(NAME, RA, DEC, http=http)
    assert http.n_requests == 8
    assert m.mid_utc == "2023-10-24T12:00:08.127"
    assert (m.data_rel, m.dquality) == (100, 0)
    assert (m.expected_x, m.expected_y) == pytest.approx(
        (129.8378655, 1180.697188), abs=0.00001
    )
    assert m.offset_arcsec == pytest.approx(1.99731, abs=0.001)
    assert m.fit.flux == pytest.approx(25467.88, abs=0.01)
    assert m.fit.reduced_chi2 > 1000
    assert TessMeasurement.model_validate_json(m.model_dump_json()) == m


def test_recorded_exposure_rechecked_before_reuse():
    client = replay()
    exp = MastTessAdapter(client).read_ffi(NAME)
    assert measure_ffi(exp, RA, DEC, http=client).fit.offset_px < 0.1
    changed = exp.model_copy(update={"extra": {**exp.extra, "data_rel": 999}})
    with pytest.raises(ArchiveAPIError, match="changed"):
        measure_ffi(changed, RA, DEC, http=client)
    with pytest.raises(ValueError, match="override"):
        measure_ffi(exp, RA, DEC, http=client, original=True)


@pytest.mark.parametrize(
    "damage", ["science.rows", "uncertainty.rows", "uncertainty.header"]
)
def test_corrupt_data_give_no_fit(damage):
    http = replay(damage)
    with pytest.raises(ArchiveAPIError):
        measure_ffi(NAME, RA, DEC, http=http)
    assert http.n_requests <= 4


def test_no_stamp_in_readout_pixels():
    http = replay()
    exp = MastTessAdapter(http).read_ffi(NAME)
    ra, dec = exp.coverage.footprint._wcs.all_pix2world([[45, 1181]], 0)[0]
    with pytest.raises(ValueError, match="science pixels"):
        measure_ffi(exp, ra, dec, http=http)
    assert http.n_requests == 2


def test_an_image_without_a_sky_wcs_is_not_measured():
    # README.md rule 18: a real Sector 47 header with no sky WCS.
    name = "tess2022006200855-s0047-4-2-0218-s_ffic.fits"

    def transport(method, url, **kwargs):
        assert url.endswith(name)
        body = (CASSETTES / "mast_tess/nowcs.fits.header").read_bytes()
        return FakeResponse(206, body, {"Content-Range": "bytes 0-23039/35547840"})

    http = make_client(transport)
    with pytest.raises(ArchiveAPIError, match="no sky WCS"):
        measure_ffi(name, RA, DEC, http=http)
    assert http.n_requests == 1


def test_invalid_position_refused_before_network():
    http = replay()
    with pytest.raises(ValueError, match="ICRS"):
        measure_ffi(NAME, float("nan"), 0, http=http)
    assert http.n_requests == 0


def test_a_superseded_exposure_is_measured_in_its_own_file():
    # README.md rule 17: an image from an original release is re-read from
    # that release (not from the current one) before any pixels are used.
    urls = []

    def transport(method, url, **kwargs):
        urls.append(url)
        body = (CASSETTES / "mast_tess/dr1.fits.header").read_bytes()
        return FakeResponse(206, body, {"Content-Range": "bytes 0-23039/35547840"})

    legacy = "tess2018223055942-s0001-1-1-0120-s_ffic.fits"
    old = MastTessAdapter(make_client(transport)).read_ffi(legacy, original=True)
    assert old.superseded
    with pytest.raises(ArchiveAPIError):  # the next range is not recorded
        measure_ffi(old, 325.34599, -42.50835, http=make_client(transport))
    assert all("/s0001_original/" in url for url in urls)

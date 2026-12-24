from pathlib import Path

import numpy as np
import pytest
from conftest import FakeResponse, make_client

from archcheck.adapters.base import ArchiveAPIError
from archcheck.imaging import fit_point_source, load_prf

DATA = Path(__file__).parent / "data"
X, Y = 129.83786681376938, 1180.6971875002648
FOLDER = "https://archive.stsci.edu/missions/tess/models/prf_fitsfiles/"


def transport(method, url, **kwargs):
    assert method == "GET"
    assert url.startswith(FOLDER + "start_s0004/cam3_ccd4/")
    assert kwargs["headers"]["Range"] == "bytes=0-115199"
    model = (DATA / url.split("/")[-1]).read_bytes()
    return FakeResponse(206, model, {"Content-Range": "bytes 0-115199/230400"})


def stamp(index=0):
    return tuple(
        np.loadtxt(DATA / name, dtype=np.float32)[:, index : index + 7]
        for name in ("science.txt", "error.txt")
    )


@pytest.fixture
def prf():
    return load_prf(make_client(transport), 71, 3, 4, X, Y)


def test_interpolation_at_metis(prf):
    assert len(prf.files) == 4
    # Reference points use one-based coordinates in the FITS headers.
    centres = np.array(
        [
            np.frombuffer(
                (DATA / name).read_bytes(), dtype=">f8", offset=2880, count=117**2
            ).reshape(117, 117)[58, 58]
            for name in sorted(prf.files)
        ]
    ).reshape(2, 2)
    wx, wy = (X - 44) / 512, (Y - 1024) / 511
    assert prf.samples[58, 58] == pytest.approx(
        [1 - wy, wy] @ centres @ [1 - wx, wx], abs=1e-12
    )


def test_point_source_at_metis(prf):
    a, e = stamp()
    result = fit_point_source(a, e, x_offset=X - 130, y_offset=Y - 1181, prf=prf)
    assert result.flags == ()
    assert result.prf_files == prf.files
    # The position is fitted continuously, so it is no longer on the 1/9-pixel
    # grid. Tolerances allow for small differences between platforms.
    assert result.x_offset == pytest.approx(-0.14838, abs=0.002)
    assert result.y_offset == pytest.approx(-0.24941, abs=0.002)
    assert result.offset_px < 0.1
    assert result.flux == pytest.approx(25567.99, abs=0.5)
    assert result.flux_error == pytest.approx(15.7229, abs=0.001)
    assert result.snr == pytest.approx(result.flux / result.flux_error)
    # The forced fit is exact at the reported position: no search, no grid.
    assert result.forced_flux == pytest.approx(25468.109, abs=0.01)
    assert result.background == pytest.approx(228.513, abs=0.01)
    assert result.reduced_chi2 == pytest.approx(result.chi2 / 43)
    # Changing the uncertainty scale leaves the position and flux unchanged.
    scaled = fit_point_source(a, 2 * e, x_offset=X - 130, y_offset=Y - 1181, prf=prf)
    assert scaled.flux == pytest.approx(result.flux, rel=1e-5)
    assert scaled.flux_error == pytest.approx(2 * result.flux_error, rel=1e-5)
    assert scaled.chi2 == pytest.approx(result.chi2 / 4, rel=1e-4)


def test_off_centre_flags():
    for i, flag in [(1, "search_boundary"), (4, "nonpositive_flux")]:
        model = load_prf(make_client(transport), 71, 3, 4, 130 + i, 1181)
        fit = fit_point_source(*stamp(i), x_offset=0, y_offset=0, prf=model)
        assert fit.flags == (flag,)
        if i == 4:
            assert fit.flux == fit.forced_flux < 0


@pytest.mark.parametrize("which,value", [(0, np.nan), (1, np.inf), (1, 0.0), (1, -1.0)])
def test_bad_pixels_are_not_silently_dropped(prf, which, value):
    pair = stamp()
    pair[which][3, 3] = value
    with pytest.raises(ValueError, match="finite"):
        fit_point_source(*pair, x_offset=0, y_offset=0, prf=prf)


def test_calibration_version_changes_after_sector_three():
    def wrong_detector(method, url, **kwargs):
        assert (
            url
            == FOLDER
            + "start_s0001/cam1_ccd1/tess2018243163600-prf-1-1-row0001-col0045.fits"
        )
        return transport(
            method,
            FOLDER
            + "start_s0004/cam3_ccd4/tess2019107181902-prf-3-4-row1025-col0045.fits",
            **kwargs,
        )

    with pytest.raises(ArchiveAPIError, match="calibration"):
        load_prf(make_client(wrong_detector), 3, 1, 1, 44, 0)
    with pytest.raises(ValueError, match="grid"):
        load_prf(make_client(transport), 71, 3, 4, 43, 10)


def test_masked_and_uncentred_pixels(prf):
    a, e = stamp()
    with pytest.raises(ValueError, match="centre"):
        fit_point_source(a, e, x_offset=0.51, y_offset=0, prf=prf)
    with pytest.raises(ValueError, match="masked"):
        fit_point_source(
            np.ma.masked_equal(a, a[3, 3]), e, x_offset=0, y_offset=0, prf=prf
        )
    with pytest.raises(ValueError, match="shape"):
        fit_point_source(a[:6], e, x_offset=0, y_offset=0, prf=prf)


@pytest.mark.parametrize("total,ok", [(80.978, True), (81.05, True), (80.9, False)])
def test_prf_files_may_lose_light_off_their_grid(total, ok):
    # Some MAST PRF files sum to 80.978: light falls off the edge of the grid.
    from archcheck.imaging.prf import _PRIMARY_BYTES, _samples

    url = (
        FOLDER + "start_s0004/cam3_ccd4/tess2019107181902-prf-3-4-row1025-col0045.fits"
    )
    data = make_client(transport).request_range(url, 0, _PRIMARY_BYTES)
    image = np.frombuffer(data, dtype=">f8", offset=2880, count=117**2)
    scaled = (image * (total / image.sum())).astype(">f8").tobytes()
    data = data[:2880] + scaled + data[2880 + len(scaled) :]
    header = {"TELESCOP": "TESS", "DATATYPE": "PRF"}
    if ok:
        assert _samples(data, header).sum() == pytest.approx(total)
    else:
        with pytest.raises(ArchiveAPIError, match="normalization"):
            _samples(data, header)

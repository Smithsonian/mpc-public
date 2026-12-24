"""Independent checks of the point-source fit on simulated stamps.

The other imaging tests compare the fit with values computed from real data
by the same code. These tests do not: they inject a source with a known flux
and position, drawn from the PRF itself, with Gaussian noise from the real
uncertainty image, and check what the fit recovers. They establish that the
fit and its errors are statistically correct WHEN THE MODEL IS EXACT. They
say nothing about real images, where the PRF is accurate only to 1-5 per cent
(MAST PRF README) and other sources share the stamp. See docs/tess-review.md.
"""

from pathlib import Path

import numpy as np
import pytest
from conftest import FakeResponse, make_client

from archcheck.imaging import fit_point_source, load_prf

DATA = Path(__file__).parent / "data"


def transport(method, url, **kwargs):
    model = (DATA / url.split("/")[-1]).read_bytes()
    return FakeResponse(206, model, {"Content-Range": "bytes 0-115199/230400"})


@pytest.fixture(scope="module")
def prf():
    return load_prf(make_client(transport), 71, 3, 4, 129.84, 1180.70)


@pytest.fixture(scope="module")
def sigma():
    return np.loadtxt(DATA / "error.txt")[:, 0:7]


def _source(prf, dx_ninths, dy_ninths, flux):
    """A source exactly on a PRF sample, as the fit models it."""
    y, x = np.indices((7, 7)) - 3
    return flux * prf.samples[58 + 9 * y - dy_ninths, 58 + 9 * x - dx_ninths]


@pytest.mark.parametrize("flux", [200.0, 2000.0])
def test_injected_sources_give_unit_pulls_and_chi2(prf, sigma, flux):
    rng = np.random.default_rng(12)
    pulls, chi2 = [], []
    for _ in range(200):
        dx, dy = (int(v) for v in rng.integers(-4, 5, 2))
        sky = 230.0 + 0.5 * (np.indices((7, 7))[1] - 3)
        image = _source(prf, dx, dy, flux) + sky + rng.normal(0.0, sigma)
        fit = fit_point_source(image, sigma, x_offset=0.0, y_offset=0.0, prf=prf)
        pulls.append((fit.flux - flux) / fit.flux_error)
        chi2.append(fit.reduced_chi2)
    assert abs(np.mean(pulls)) < 0.25
    assert 0.8 < np.std(pulls) < 1.25
    assert 0.85 < np.median(chi2) < 1.15


def test_blank_sky_rarely_gives_a_large_signal(prf, sigma):
    # The search tries 361 positions and keeps the best, so S/N is biased
    # upwards: about 2 per cent of blank stamps exceed 3. None should exceed 5.
    rng = np.random.default_rng(13)
    snr = np.array(
        [
            fit_point_source(
                230.0 + rng.normal(0.0, sigma),
                sigma,
                x_offset=0.0,
                y_offset=0.0,
                prf=prf,
            ).snr
            for _ in range(500)
        ]
    )
    assert 0.0 < np.mean(snr > 3.0) < 0.06
    assert snr.max() < 5.0


def test_a_bright_source_between_samples_is_fitted(prf, sigma):
    # The fit used to try only positions on the 1/9-pixel grid of the PRF
    # samples, and this source gave a reduced chi-square of about 280. Now
    # photutils interpolates the PRF and the position is fitted continuously.
    # The truth here is a linear average of two samples, while photutils
    # interpolates with a spline, so chi-square is a little above 1.
    y, x = np.indices((7, 7)) - 3
    cols = 58 + 9 * x - 0.5
    left = prf.samples[58 + 9 * y, np.floor(cols).astype(int)]
    right = prf.samples[58 + 9 * y, np.floor(cols).astype(int) + 1]
    image = 25000.0 * (left + right) / 2 + 230.0
    fit = fit_point_source(image, sigma, x_offset=0.0, y_offset=0.0, prf=prf)
    assert fit.reduced_chi2 < 3.0
    assert fit.flux == pytest.approx(25000.0, rel=0.002)
    assert fit.x_offset == pytest.approx(1 / 18, abs=0.003)


@pytest.mark.parametrize("flux", [2000.0, 20000.0])
def test_bright_sources_off_the_grid_give_unit_pulls(prf, sigma, flux):
    # Sources at continuous positions, made with the same photutils
    # interpolation. With the 1/9-pixel grid the pulls had a spread of 3
    # (2000 e/s) and 31 (20000 e/s).
    from photutils.psf import ImagePSF

    rng = np.random.default_rng(14)
    y, x = np.indices((7, 7)) - 3
    model = ImagePSF(prf.samples, oversampling=9)
    pulls, chi2 = [], []
    for _ in range(150):
        dx, dy = rng.uniform(-0.5, 0.5, 2)
        sky = 230.0 + 0.5 * x
        image = flux * model.evaluate(x, y, 1.0, dx, dy) + sky + rng.normal(0.0, sigma)
        fit = fit_point_source(image, sigma, x_offset=0.0, y_offset=0.0, prf=prf)
        pulls.append((fit.flux - flux) / fit.flux_error)
        chi2.append(fit.reduced_chi2)
    assert abs(np.mean(pulls)) < 0.25
    assert 0.8 < np.std(pulls) < 1.25
    assert 0.8 < np.median(chi2) < 1.2

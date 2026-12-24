"""The trail measurement on simulated stamps: noise, trails, hot pixels and masks.

These tests use simulated data only. They check the arithmetic and the
statistics of the method. They set no detection threshold.
"""

import math

import numpy as np
import pytest

from archcheck.imaging.trail import (
    NOMINAL_WIDTH_PX,
    WIDTHS_PX,
    forced_trail,
    measure_trail,
    trail_template,
)

SIGMA = 10.0


def noise(n, seed):
    rng = np.random.default_rng(seed)
    return rng.normal(0.0, SIGMA, (n, n)), np.full((n, n), SIGMA), np.ones((n, n), bool)


def add_trail(image, flux, length, angle, width, x, y):
    ix, iy = round(x), round(y)
    k = trail_template(length, angle, width, dx=x - ix, dy=y - iy)
    h = k.shape[0] // 2
    image[iy - h : iy + h + 1, ix - h : ix + h + 1] += flux * k
    return k


def test_template_sums_to_one_and_is_symmetric():
    k = trail_template(20.0, 30.0, 0.85)
    assert k.sum() == pytest.approx(1.0)
    assert np.allclose(k, k[::-1, ::-1])
    point = trail_template(0.0, 0.0, 1.0, half_size=6)
    v, u = np.mgrid[-6:7, -6:7]
    gauss = np.exp(-(u * u + v * v) / 2.0)
    assert np.allclose(point, gauss / gauss.sum())


def test_template_direction():
    # 0 degrees lies along +x (columns), 90 degrees along +y (rows).
    k0 = trail_template(20.0, 0.0, 0.85)
    k90 = trail_template(20.0, 90.0, 0.85)
    h = k0.shape[0] // 2
    assert k0[h, h + 9] > 100 * k0[h + 9, h]
    assert k90[h + 9, h] > 100 * k90[h, h + 9]


def test_recovers_an_injected_trail():
    image, error, usable = noise(181, seed=1)
    k = add_trail(image, 6000.0, 30.0, 30.0, NOMINAL_WIDTH_PX, 90.0, 90.0)
    expected_error = SIGMA / math.sqrt(np.sum(k * k))
    fit = measure_trail(
        image, error, usable, x=90.3, y=89.6, search_px=20, max_length_px=60
    )
    assert fit.flags == ()
    assert fit.length_px == pytest.approx(30.0, abs=1.5)
    assert fit.angle_deg == pytest.approx(30.0, abs=1.5)
    assert (fit.x_offset, fit.y_offset) == pytest.approx((-0.3, 0.4), abs=0.3)
    assert fit.flux_error == pytest.approx(expected_error, rel=0.02)
    assert fit.flux == pytest.approx(6000.0, abs=3 * expected_error)
    assert fit.snr == pytest.approx(6000.0 / expected_error, rel=0.05)
    # A point source at the reported position collects much less signal.
    assert fit.point_snr < fit.snr / 2


def test_hot_pixel_is_sharper_than_the_psf():
    image, error, usable = noise(101, seed=2)
    image[50, 50] += 3000.0
    fit = measure_trail(image, error, usable, x=50, y=50, search_px=3, max_length_px=20)
    assert fit.width_px == min(WIDTHS_PX)
    assert fit.length_px < 3


def test_forced_point_flux_has_unit_pulls_on_noise():
    # The point source fitted at a fixed position, on pure noise: the S/N
    # should have mean 0 and standard deviation 1.
    pulls = []
    for seed in range(300):
        image, error, usable = noise(41, seed=100 + seed)
        fit = measure_trail(
            image, error, usable, x=20, y=20, search_px=0, max_length_px=2
        )
        pulls.append(fit.point_snr)
    pulls = np.array(pulls)
    assert abs(pulls.mean()) < 0.2
    assert 0.85 < pulls.std() < 1.15


def test_best_snr_on_noise_is_well_above_zero():
    # The best of many trials is large on pure noise. This is why the best
    # S/N is not a detection probability. These numbers describe this
    # search size only (seeds fixed).
    best = []
    for seed in range(20):
        image, error, usable = noise(101, seed=500 + seed)
        fit = measure_trail(
            image, error, usable, x=50, y=50, search_px=10, max_length_px=30
        )
        best.append(fit.snr)
        assert fit.n_templates > 100
    assert 3.0 < float(np.median(best)) < 4.5
    assert max(best) < 6.0


def test_bad_pixels_get_no_weight_and_are_reported():
    image, error, usable = noise(121, seed=3)
    add_trail(image, 8000.0, 30.0, 0.0, NOMINAL_WIDTH_PX, 60.0, 60.0)
    clean = measure_trail(
        image, error, usable, x=60, y=60, search_px=5, max_length_px=40
    )
    image[55:66, 45:60] = 1e6  # a saturated region, flagged as unusable
    usable[55:66, 45:60] = False
    masked = measure_trail(
        image, error, usable, x=60, y=60, search_px=5, max_length_px=40
    )
    assert "bad_pixels" in masked.flags
    assert masked.bad_fraction == pytest.approx(0.5, abs=0.1)
    assert masked.flux == pytest.approx(clean.flux, rel=0.1)


def test_flagged_fraction():
    image, error, usable = noise(121, seed=4)
    add_trail(image, 8000.0, 30.0, 0.0, NOMINAL_WIDTH_PX, 60.0, 60.0)
    flagged = np.zeros(image.shape, bool)
    flagged[55:66, 60:80] = True  # the right half of the trail
    fit = measure_trail(
        image, error, usable, flagged=flagged, x=60, y=60, search_px=5, max_length_px=40
    )
    assert fit.flagged_fraction == pytest.approx(0.5, abs=0.1)


def test_refuses_a_stamp_that_is_too_small():
    image, error, usable = noise(41, seed=5)
    with pytest.raises(ValueError, match="too small"):
        measure_trail(image, error, usable, x=20, y=20, search_px=5, max_length_px=30)


def test_refuses_a_stamp_with_no_usable_pixels():
    image, error, usable = noise(81, seed=6)
    with pytest.raises(ValueError, match="background"):
        measure_trail(image, error, ~usable, x=40, y=40, search_px=5, max_length_px=20)


def test_forced_trail_recovers_a_known_flux():
    d, e, ok = noise(61, 11)
    add_trail(d, 4000.0, 20.0, 35.0, NOMINAL_WIDTH_PX, 30.3, 29.6)
    f = forced_trail(d, e, ok, x=30.3, y=29.6, length_px=20.0, angle_deg=35.0)
    assert f.flux == pytest.approx(4000.0, abs=4 * f.flux_error)
    assert f.snr == pytest.approx(f.flux / f.flux_error)
    assert f.flags == ()
    # The wrong direction collects much less of it.
    g = forced_trail(d, e, ok, x=30.3, y=29.6, length_px=20.0, angle_deg=125.0)
    assert g.flux < 0.5 * f.flux


def test_forced_trail_has_unit_pulls_on_noise():
    pulls = []
    for seed in range(300):
        d, e, ok = noise(41, 1000 + seed)
        f = forced_trail(d, e, ok, x=20.0, y=20.0, length_px=8.0, angle_deg=60.0)
        pulls.append(f.snr)
    assert abs(np.mean(pulls)) < 0.2
    assert np.std(pulls) == pytest.approx(1.0, abs=0.12)


def test_forced_trail_difference_of_two_exposures():
    # The same trail in one stamp, absent from the other: the difference of
    # the two forced fluxes over their combined error.
    a, e, ok = noise(41, 21)
    b, _, _ = noise(41, 22)
    add_trail(a, 3000.0, 10.0, 0.0, NOMINAL_WIDTH_PX, 20.0, 20.0)
    fa = forced_trail(a, e, ok, x=20.0, y=20.0, length_px=10.0, angle_deg=0.0)
    fb = forced_trail(b, e, ok, x=20.0, y=20.0, length_px=10.0, angle_deg=0.0)
    snr = (fa.flux - fb.flux) / math.hypot(fa.flux_error, fb.flux_error)
    assert snr == pytest.approx(3000.0 / (math.sqrt(2) * fa.flux_error), rel=0.2)


def test_forced_trail_masks_and_limits():
    d, e, ok = noise(41, 31)
    ok[18:23, 18:23] = False
    f = forced_trail(d, e, ok, x=20.0, y=20.0, length_px=0.0, angle_deg=0.0)
    assert "bad_pixels" in f.flags
    with pytest.raises(ValueError, match="too small"):
        forced_trail(d, e, ok, x=3.0, y=20.0, length_px=4.0, angle_deg=0.0)
    with pytest.raises(ValueError, match="length"):
        forced_trail(d, e, ok, x=20.0, y=20.0, length_px=-1.0, angle_deg=0.0)

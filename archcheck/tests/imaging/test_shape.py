"""The SEP shape diagnostic on simulated stamps.

These tests use simulated data only. They check that the shape numbers
mean what the docstrings say. They set no threshold for any decision.
"""

import numpy as np
import pytest

from archcheck.imaging.shape import SourceShape, measure_shape

SIGMA = 10.0
NOMINAL_WIDTH_PX = 0.85  # a Gaussian sigma, in pixels


def trail_template(length_px, angle_deg, width_px):
    """A Gaussian of sigma width_px smeared along a segment; it sums to 1."""
    h = int(np.ceil(length_px / 2 + 4 * width_px))
    y, x = np.mgrid[-h : h + 1, -h : h + 1].astype(float)
    k = np.zeros_like(x)
    a = np.radians(angle_deg)
    for t in np.linspace(-length_px / 2, length_px / 2, max(2, int(length_px * 4))):
        k += np.exp(
            -((x - t * np.cos(a)) ** 2 + (y - t * np.sin(a)) ** 2) / (2 * width_px**2)
        )
    return k / k.sum()


def stamp(seed, n=101):
    rng = np.random.default_rng(seed)
    image = rng.normal(0.0, SIGMA, (n, n))
    return image, np.full((n, n), SIGMA), np.ones((n, n), bool)


def add(image, flux, k, x=50, y=50):
    h = k.shape[0] // 2
    image[y - h : y + h + 1, x - h : x + h + 1] += flux * k


def shape(image, error, usable, x=50.0, y=50.0):
    return measure_shape(image, error, usable, x=x, y=y, background=0.0)


def test_a_trail_is_long_and_as_wide_as_the_psf():
    image, error, usable = stamp(1)
    add(image, 6000.0, trail_template(30.0, 30.0, NOMINAL_WIDTH_PX))
    s = shape(image, error, usable)
    assert s.found
    assert s.elongation > 5
    assert s.theta_deg == pytest.approx(30.0, abs=3.0)
    assert s.b_px == pytest.approx(NOMINAL_WIDTH_PX, abs=0.25)
    assert (s.x_offset, s.y_offset) == pytest.approx((0.0, 0.0), abs=0.5)
    assert SourceShape.model_validate_json(s.model_dump_json()) == s


def test_a_point_source_is_round():
    image, error, usable = stamp(2)
    add(image, 3000.0, trail_template(0.0, 0.0, NOMINAL_WIDTH_PX))
    s = shape(image, error, usable)
    assert s.found
    assert s.elongation < 1.3
    assert s.b_px == pytest.approx(NOMINAL_WIDTH_PX, abs=0.25)


def test_a_cosmic_ray_is_narrower_than_the_psf():
    image, error, usable = stamp(3)
    image[50, 48:53] += 800.0  # five pixels in one row, no PSF blur
    point_image, _, _ = stamp(3)
    add(point_image, 3000.0, trail_template(0.0, 0.0, NOMINAL_WIDTH_PX))
    ray, point = shape(image, error, usable), shape(point_image, error, usable)
    assert ray.found
    assert ray.b_px < 0.8 < point.b_px


def test_a_hot_pixel_has_most_of_its_flux_in_one_pixel():
    image, error, usable = stamp(4)
    image[50, 50] += 3000.0
    s = shape(image, error, usable)
    assert s.found
    assert s.peak_fraction > 0.5
    # SEP smooths with its default 3 x 3 kernel before the threshold, so a
    # single pixel's source covers its 3 x 3 neighbourhood.
    assert s.npix <= 9


def test_noise_alone_finds_nothing_here():
    assert shape(*stamp(5)) == SourceShape(found=False)


def test_unusable_pixels_are_left_out():
    image, error, usable = stamp(6)
    image[50, 48:53] += 800.0
    usable[50, 48:53] = False
    assert not shape(image, error, usable).found


def test_a_source_a_little_off_the_position_is_found():
    image, error, usable = stamp(7)
    add(image, 3000.0, trail_template(0.0, 0.0, NOMINAL_WIDTH_PX), x=52, y=50)
    s = shape(image, error, usable)
    assert s.found
    assert s.x_offset == pytest.approx(2.0, abs=0.3)
    far = shape(image, error, usable, x=60.0)
    assert not far.found


def test_bad_input():
    image, error, usable = stamp(8)
    with pytest.raises(ValueError, match="shape"):
        measure_shape(image[:50], error, usable, x=10, y=10, background=0.0)
    with pytest.raises(ValueError, match="stamp"):
        measure_shape(image, error, usable, x=200, y=10, background=0.0)
    with pytest.raises(ValueError, match="background"):
        measure_shape(image, error, usable, x=10, y=10, background=float("nan"))

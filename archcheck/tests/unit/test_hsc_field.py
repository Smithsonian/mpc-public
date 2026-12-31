"""The field circle of HSC against the measured size of the camera."""

from archcheck.adapters.hsc_field import field_footprint
from archcheck.footprint import contains

# docs/subaru/README.md, "The footprint"
FARTHEST_PIXEL_DEG = 0.8756
MARGIN_DEG = 10.0 / 3600.0


def test_the_circle_holds_the_farthest_measured_pixel_with_some_reserve():
    fp = field_footprint(150.0, 0.0)
    covered, distance = contains(fp, 150.0, FARTHEST_PIXEL_DEG, margin_deg=0.0)
    assert covered
    assert 60.0 < distance * 3600.0 < 120.0


def test_the_circle_ends_soon_after_the_camera():
    fp = field_footprint(150.0, 0.0)
    assert not contains(fp, 150.0, 0.91, margin_deg=MARGIN_DEG)[0]


def test_a_right_ascension_of_360_degrees_is_0():
    assert field_footprint(360.0, 5.0).center == (0.0, 5.0)

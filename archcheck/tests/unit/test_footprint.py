import pytest

from archcheck.footprint import angular_separation_deg, contains, edge_distance_deg
from archcheck.models import Footprint

SQUARE = Footprint(
    kind="polygon", vertices=((10.0, -1.0), (12.0, -1.0), (12.0, 1.0), (10.0, 1.0))
)
WRAP = Footprint(
    kind="polygon", vertices=((359.0, -1.0), (1.0, -1.0), (1.0, 1.0), (359.0, 1.0))
)
CIRCLE = Footprint(kind="circle", center=(351.0, -1.5), radius_deg=1.1)


def test_separation():
    assert angular_separation_deg(0, 0, 1, 0) == pytest.approx(1.0)
    assert angular_separation_deg(359.5, 0, 0.5, 0) == pytest.approx(1.0)


def test_polygon_inside_outside():
    assert edge_distance_deg(SQUARE, 11.0, 0.0) == pytest.approx(1.0, abs=1e-3)
    assert edge_distance_deg(SQUARE, 13.0, 0.0) == pytest.approx(-1.0, abs=1e-3)


def test_polygon_across_ra_zero():
    assert contains(WRAP, 0.0, 0.0, 0.0)[0]
    assert contains(WRAP, 359.5, 0.5, 0.0)[0]
    assert not contains(WRAP, 2.0, 0.0, 0.0)[0]


def test_edge_margin():
    just_out = 12.0 + 5.0 / 3600.0
    assert not contains(SQUARE, just_out, 0.0, 0.0)[0]
    assert contains(SQUARE, just_out, 0.0, 10.0 / 3600.0)[0]


def test_circle():
    assert contains(CIRCLE, 351.3, -1.4, 0.0)[0]
    assert not contains(CIRCLE, 353.5, -1.5, 0.0)[0]


def test_point_on_far_side_of_sky():
    assert edge_distance_deg(SQUARE, 191.0, 0.0) < 0


def test_bad_footprints():
    with pytest.raises(ValueError):
        edge_distance_deg(Footprint(kind="circle"), 0, 0)
    with pytest.raises(ValueError):
        edge_distance_deg(Footprint(kind="polygon", vertices=((0, 0), (1, 1))), 0, 0)


def test_polygon_edge_distance_at_high_dec():
    # A 1-degree-wide box at Dec 80 spans about 5.76 degrees of RA.
    half_ra = 0.5 / 0.17364817766693041  # 0.5 / cos(80 deg)
    box = Footprint(
        kind="polygon",
        vertices=(
            (100.0 - half_ra, 79.5),
            (100.0 + half_ra, 79.5),
            (100.0 + half_ra, 80.5),
            (100.0 - half_ra, 80.5),
        ),
    )
    assert edge_distance_deg(box, 100.0, 80.0) == pytest.approx(0.5, abs=0.02)
    # The east edge lies along a meridian. A point 20 arcsec east of it, on the
    # sky, is 20 arcsec / cos(80 deg) = 115 arcsec east of it in RA.
    ra = 100.0 + half_ra + (20 / 3600) / 0.17364817766693041
    assert edge_distance_deg(box, ra, 80.0) == pytest.approx(-20 / 3600, abs=0.5 / 3600)
    assert not contains(box, ra, 80.0, 10 / 3600)[0]

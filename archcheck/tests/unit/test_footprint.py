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


@pytest.mark.parametrize(
    "vertices",
    [
        ((10.0, 10.0), (10.0, 10.0), (10.0, 10.0)),
        ((10.0, 10.0), (10.1, 10.0), (10.2, 10.0)),
        ((10.0, 10.0), (10.2, 10.0), (10.1, 95.0)),
        ((10.0, 10.0), (10.2, 10.2), (10.2, 10.0), (10.0, 10.2)),
        ((0.0, 0.0), (11.0, 0.0), (11.0, 1.0), (0.0, 1.0)),
        ((10.0, 10.0), (10.2, 10.0), (10.2, 10.0), (10.0, 10.2)),
        ((10.0, 10.0), (10.2, 10.0), (10.2, 10.0001), (10.0, 10.2)),
    ],
    ids=[
        "identical vertices",
        "collinear vertices",
        "Dec above 90",
        "self-crossing",
        "wider than 10 deg",
        "repeated corner",
        "two corners 0.4 arcsec apart",
    ],
)
def test_unusable_polygons_are_refused(vertices):
    # A refused footprint makes the adapter fail, which gives UNVERIFIED.
    # If it were accepted, "not covered" would give REJECT.
    with pytest.raises(ValueError):
        Footprint(kind="polygon", vertices=vertices)


@pytest.mark.parametrize(
    ("center", "radius"),
    [((10.0, 95.0), 1.0), ((10.0, 10.0), 181.0)],
    ids=["Dec above 90", "radius above 180"],
)
def test_unusable_circles_are_refused(center, radius):
    with pytest.raises(ValueError):
        Footprint(kind="circle", center=center, radius_deg=radius)


def test_a_repeated_corner_would_have_hidden_a_covered_position():
    # With the repeated corner, the square would become a triangle, and this
    # position near the missing corner would look uncovered.
    square = Footprint(
        kind="polygon",
        vertices=((10.0, 10.0), (10.2, 10.0), (10.2, 10.2), (10.0, 10.2)),
    )
    assert contains(square, 10.19, 10.19, 0.0)[0]
    with pytest.raises(ValueError, match="less than 1 arcsec apart"):
        Footprint(
            kind="polygon",
            vertices=((10.0, 10.0), (10.2, 10.0), (10.2, 10.0), (10.0, 10.2)),
        )


def test_a_closed_ring_of_vertices_is_accepted():
    # Some archives repeat the first vertex at the end.
    ring = (*SQUARE.vertices, SQUARE.vertices[0])
    assert Footprint(kind="polygon", vertices=ring).vertices == ring


@pytest.mark.parametrize("shift", [0, 1, 2, 3])
def test_a_last_corner_close_to_the_first_is_refused_in_any_order(shift):
    # Review of #117 (PerezHz): the fourth corner (10.0, 10.2) was corrupted
    # to a point 0.36 arcsec from the first. Treated as a closed ring, the
    # square became a triangle, and (10.01, 10.19) looked uncovered.
    corners = [(10.0, 10.0), (10.2, 10.0), (10.2, 10.2), (10.0, 10.0001)]
    vertices = tuple(corners[shift:] + corners[:shift])
    with pytest.raises(ValueError, match="less than 1 arcsec apart"):
        Footprint(kind="polygon", vertices=vertices)

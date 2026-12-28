"""Footprint containment with an edge margin.

A position counts as covered when it is inside the footprint. It also counts
as covered when it is outside, but by no more than ``margin_deg``. The margin
allows for WCS errors at chip edges. (WCS is the mapping from pixels to sky
coordinates.)
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from archcheck.models import Footprint

# Wider polygons are refused. The tangent-plane geometry used here is exact
# enough up to this width: at 10 degrees, the edge distance is wrong by at most
# about 0.11 arcsec.
MAX_POLYGON_WIDTH_DEG = 10.0
MIN_VERTEX_GAP_DEG = 1.0 / 3600.0


def angular_separation_deg(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    """Great-circle distance in degrees (Vincenty formula)."""
    r1, d1, r2, d2 = map(math.radians, (ra1, dec1, ra2, dec2))
    dra = r2 - r1
    num = math.hypot(
        math.cos(d2) * math.sin(dra),
        math.cos(d1) * math.sin(d2) - math.sin(d1) * math.cos(d2) * math.cos(dra),
    )
    den = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(dra)
    return math.degrees(math.atan2(num, den))


def _gnomonic(ra: float, dec: float, ra0: float, dec0: float) -> tuple[float, float]:
    """Project (ra, dec) onto the tangent plane at (ra0, dec0), in degrees."""
    r, d, r0, d0 = map(math.radians, (ra, dec, ra0, dec0))
    cos_c = math.sin(d0) * math.sin(d) + math.cos(d0) * math.cos(d) * math.cos(r - r0)
    if cos_c <= 0:
        return math.inf, math.inf
    x = math.cos(d) * math.sin(r - r0) / cos_c
    y = (
        math.cos(d0) * math.sin(d) - math.sin(d0) * math.cos(d) * math.cos(r - r0)
    ) / cos_c
    return math.degrees(x), math.degrees(y)


def _polygon_center(vertices: tuple[tuple[float, float], ...]) -> tuple[float, float]:
    vec = np.zeros(3)
    for ra, dec in vertices:
        r, d = math.radians(ra), math.radians(dec)
        vec += (math.cos(d) * math.cos(r), math.cos(d) * math.sin(r), math.sin(d))
    x, y, z = vec / np.linalg.norm(vec)
    return math.degrees(math.atan2(y, x)) % 360.0, math.degrees(math.asin(z))


def _segment_distance(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    dx, dy = bx - ax, by - ay
    seg2 = dx * dx + dy * dy
    t = (
        0.0
        if seg2 == 0
        else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
    )
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def polygon_problem(vertices: tuple[tuple[float, float], ...]) -> str:
    """Say what makes a polygon unusable, or return "" if it is usable.

    The vertices must already be finite numbers. An unusable polygon would make
    a covered observation look uncovered, and so wrongly reject it.
    """
    if any(not -90.0 <= dec <= 90.0 for _, dec in vertices):
        return "a vertex has Dec outside -90 to 90 degrees"
    ring = vertices
    if len(ring) > 3 and ring[0] == ring[-1]:
        # A closed ring repeats its first vertex exactly. A last vertex that is
        # only close to the first is a bad corner, and is refused below.
        ring = ring[:-1]
    for i, a in enumerate(ring):
        for b in ring[i + 1 :]:
            if angular_separation_deg(*a, *b) < MIN_VERTEX_GAP_DEG:
                # A repeated corner makes a 4-corner CCD into a triangle, so
                # a covered position could look uncovered.
                return "two vertices are less than 1 arcsec apart"
    width = max(
        angular_separation_deg(*a, *b)
        for i, a in enumerate(vertices)
        for b in vertices[i + 1 :]
    )
    if width > MAX_POLYGON_WIDTH_DEG:
        return f"wider than {MAX_POLYGON_WIDTH_DEG:g} degrees"
    ra0, dec0 = _polygon_center(vertices)
    pts = [_gnomonic(r, d, ra0, dec0) for r, d in vertices]
    n = len(pts)
    area = 0.5 * sum(
        pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1]
        for i in range(n)
    )
    # Area / width is the mean thickness. A real chip is arcminutes across.
    if abs(area) / width < 1.0 / 3600.0:
        return "thinner than 1 arcsec (the vertices lie almost on one line)"
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue  # these two edges share a vertex
            if _cross(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n]):
                return "two edges cross"
    return ""


def _cross(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> bool:
    """True if segments ab and cd cross at a point inside both of them."""

    def side(
        p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]
    ) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def edge_distance_deg(fp: Footprint, ra: float, dec: float) -> float:
    """Signed distance from the footprint edge: positive inside, negative outside."""
    if fp.kind == "circle":
        if fp.center is None or fp.radius_deg is None:
            raise ValueError("circle footprint needs center and radius_deg")
        return fp.radius_deg - angular_separation_deg(
            fp.center[0], fp.center[1], ra, dec
        )
    if len(fp.vertices) < 3:
        raise ValueError("polygon footprint needs at least 3 vertices")
    ra0, dec0 = _polygon_center(fp.vertices)
    pts = [_gnomonic(r, d, ra0, dec0) for r, d in fp.vertices]
    px, py = _gnomonic(ra, dec, ra0, dec0)
    if not math.isfinite(px):
        return -180.0
    inside = False
    n = len(pts)
    for i in range(n):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % n]
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            inside = not inside
    dist = min(_segment_distance(px, py, *pts[i], *pts[(i + 1) % n]) for i in range(n))
    return dist if inside else -dist


def contains(
    fp: Footprint, ra: float, dec: float, margin_deg: float
) -> tuple[bool, float]:
    """Return (covered, signed edge distance) for one position."""
    d = edge_distance_deg(fp, ra, dec)
    return d >= -margin_deg, d

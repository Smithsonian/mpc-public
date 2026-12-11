"""Footprint containment with an edge margin.

A position counts as covered when it is inside the footprint. It also counts
as covered when it is outside, but by no more than ``margin_deg``. The margin
allows for WCS errors at chip edges. (WCS is the mapping from pixels to sky
coordinates.)
"""

from __future__ import annotations

import math

import numpy as np

from archcheck.models import Footprint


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

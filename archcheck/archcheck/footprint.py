"""Footprint containment with an edge margin.

A position counts as covered when it is inside the footprint. It also counts
as covered when it is outside, but by no more than ``margin_deg``. The margin
allows for WCS errors at chip edges. (WCS is the mapping from pixels to sky
coordinates.)
"""

from __future__ import annotations

import math
import re
import warnings
from typing import TYPE_CHECKING

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS, FITSFixedWarning, NoConvergence

if TYPE_CHECKING:
    from archcheck.models import Footprint

# Wider polygons are refused. The tangent-plane geometry used here is exact
# enough up to this width: at 10 degrees, the edge distance is wrong by at most
# about 0.11 arcsec.
MAX_POLYGON_WIDTH_DEG = 10.0
MIN_VERTEX_GAP_DEG = 1.0 / 3600.0

PixelBounds = tuple[float, float, float, float]

# The primary spatial WCS only. A FITS header may also describe times,
# physical pixel coordinates and the instrument.
_SPATIAL = re.compile(
    r"WCSAXES|RADESYS|EQUINOX|LONPOLE|LATPOLE|"
    r"(?:CTYPE|CUNIT|CRPIX|CRVAL|CDELT)[12]|(?:CD|PC)[12]_[12]|"
    r"(?:A|B|AP|BP)_(?:ORDER|[0-9]_[0-9])"
)


class ImageProjectionError(ValueError):
    """The image mapping cannot be trusted at the reported position."""


def image_footprint(header: fits.Header, bounds: PixelBounds) -> Footprint:
    """Build a footprint from an image WCS and zero-based science pixel edges."""
    from archcheck.models import Footprint

    if header.get("NAXIS", 2) != 2:
        raise ValueError("expected a two-dimensional image")
    for axis, upper in enumerate((bounds[1], bounds[3]), start=1):
        length = header.get(f"NAXIS{axis}")
        if length is not None and upper > length - 0.5:
            raise ValueError("science pixel bounds extend beyond the image")
    # Keep each original card. Reformatting a coefficient can lose digits.
    cards = fits.Header(
        card for card in header.cards if _SPATIAL.fullmatch(card.keyword)
    )
    return Footprint(
        kind="image",
        wcs_header=cards.tostring(padding=False),
        pixel_bounds=bounds,
    )


def image_wcs(text: str, bounds: PixelBounds) -> WCS:
    """Check the stored TAN-SIP sky mapping, including the pixel distortion."""
    xmin, xmax, ymin, ymax = bounds
    if not (
        all(map(math.isfinite, bounds)) and -0.5 <= xmin < xmax and -0.5 <= ymin < ymax
    ):
        raise ValueError("invalid science pixel bounds")
    header = fits.Header.fromstring(text)
    if len(set(header)) != len(header) or any(
        not _SPATIAL.fullmatch(k) for k in header
    ):
        raise ValueError("unexpected or duplicate image WCS card")
    if (header.get("CTYPE1"), header.get("CTYPE2")) != ("RA---TAN-SIP", "DEC--TAN-SIP"):
        raise ValueError("expected a TAN-SIP mapping of RA and Dec")
    # Astropy supplies defaults for missing coordinates and scales. These
    # defaults could put a real exposure at the wrong position.
    required = {"CRVAL1", "CRVAL2", "CRPIX1", "CRPIX2"}
    if any(k.startswith(("CD1_", "CD2_")) for k in header):
        required.update(("CD1_1", "CD1_2", "CD2_1", "CD2_2"))
    else:
        required.update(("CDELT1", "CDELT2"))
    if not required.issubset(header):
        raise ValueError("incomplete image WCS")
    if header.get("WCSAXES", 2) != 2:
        raise ValueError("expected a two-dimensional image WCS")
    for key in ("A_ORDER", "B_ORDER"):
        if header.get(key) not in range(2, 10):
            raise ValueError(f"missing or invalid SIP order {key}")
    for key in ("AP_ORDER", "BP_ORDER"):
        if key in header and header[key] not in range(1, 10):
            raise ValueError(f"invalid inverse SIP order {key}")
    try:
        # An invalid number can be silently replaced by a default if the
        # warning from the FITS reader is ignored.
        with warnings.catch_warnings():
            warnings.simplefilter("error", FITSFixedWarning)
            wcs = WCS(header, fix=False)
        if (
            wcs.naxis != 2
            or not wcs.is_celestial
            or wcs.sip is None
            or wcs.wcs.radesys != "ICRS"
        ):
            raise ValueError(
                "expected a two-dimensional ICRS image with SIP distortion"
            )
        # A transform can load successfully but fold or diverge at the edge.
        # Check the corners, edge midpoints and centre in both directions.
        grid = np.array(
            [
                (x, y)
                for x in np.linspace(xmin, xmax, 3)
                for y in np.linspace(ymin, ymax, 3)
            ]
        )
        sky = wcs.all_pix2world(grid, 0)
        back = wcs.all_world2pix(sky, 0, tolerance=1e-8, maxiter=50)
        if not np.allclose(back, grid, rtol=0, atol=1e-5):
            raise ValueError("image WCS fails the pixel round trip")
    except (
        FITSFixedWarning,
        NoConvergence,
        ValueError,
        TypeError,
        ArithmeticError,
        RuntimeError,
    ) as exc:
        raise ValueError(f"unusable image WCS: {exc}") from exc
    return wcs


def image_pixel(fp: Footprint, ra: float, dec: float) -> tuple[float, float]:
    """Map a sky position to a zero-based pixel, including SIP distortion.

    A failed inverse gives no evidence about coverage. Raise an error so
    that a failure cannot be treated as a position outside the image.
    """
    try:
        wcs = fp._wcs
        xy = wcs.all_world2pix([[ra, dec]], 0, tolerance=1e-8, maxiter=50)
        if not np.isfinite(xy).all():
            raise ValueError("no finite image position")
        check = wcs.all_pix2world(xy, 0)[0]
        if not angular_separation_deg(ra, dec, *check) <= 1e-8:
            raise ValueError("image position fails the sky round trip")
    except (NoConvergence, ValueError, ArithmeticError, RuntimeError) as exc:
        raise ImageProjectionError(
            f"cannot locate the sky position on the image: {exc}"
        ) from exc
    return float(xy[0, 0]), float(xy[0, 1])


def _image_edge_distance(fp: Footprint, ra: float, dec: float) -> float:
    """Measure the distance to the science edges on the sky."""
    if fp.pixel_bounds is None:
        raise ImageProjectionError("missing science pixel bounds")
    if angular_separation_deg(ra, dec, *fp._wcs.wcs.crval) >= 90.0:
        # A tangent-plane projection cannot cover the opposite hemisphere.
        return -180.0
    x, y = image_pixel(fp, ra, dec)
    xmin, xmax, ymin, ymax = fp.pixel_bounds
    cx = min(max(x, xmin), xmax)
    cy = min(max(y, ymin), ymax)
    edges = np.array([(xmin, cy), (xmax, cy), (cx, ymin), (cx, ymax)])
    # SIP can tilt the rows relative to the columns. Improve each initial
    # estimate by moving along that edge's local direction on the sky.
    steps = np.array([(0, 1), (0, 1), (1, 0), (1, 0)])
    try:
        with np.errstate(invalid="raise", divide="raise", over="raise"):
            directions = fp._wcs.all_pix2world(np.vstack((edges, edges + steps)), 0)
            plane = np.array([_gnomonic(r, d, ra, dec) for r, d in directions])
            move = plane[4:] - plane[:4]
            offset = -np.sum(plane[:4] * move, axis=1) / np.sum(move**2, axis=1)
            closest = np.clip(
                edges + offset[:, None] * steps, [xmin, ymin], [xmax, ymax]
            )
            sky = fp._wcs.all_pix2world(closest, 0)
        if not np.isfinite(sky).all():
            raise ValueError("no finite sky position")
    except (ValueError, ArithmeticError, RuntimeError) as exc:
        raise ImageProjectionError("cannot project an image edge onto the sky") from exc
    distance = min(angular_separation_deg(ra, dec, *point) for point in sky)
    if distance < 1e-10:
        return 0.0
    return distance if xmin <= x <= xmax and ymin <= y <= ymax else -distance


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
    if fp.kind == "unknown":
        raise ValueError("the footprint is unknown, so no distance can be measured")
    if fp.kind == "image":
        return _image_edge_distance(fp, ra, dec)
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

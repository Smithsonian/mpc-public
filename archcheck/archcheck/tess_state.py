"""Compare a TESS (C57) observer position with the JPL Horizons ephemeris.

This optional diagnostic runs separately from Checker. It sends only the
spacecraft, centre, epoch and output options. It makes no archive decision.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from archcheck.adapters.base import ArchiveAPIError, HttpClient
from archcheck.timing import parse_utc

_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"
_HOSTS = frozenset({"ssd.jpl.nasa.gov"})
_HTTP = HttpClient(allowed_hosts=_HOSTS)
type Vector = tuple[float, float, float]


@dataclass(frozen=True)
class TessPositionComparison:
    """Geometric Earth-centred ICRF positions and their distance in kilometres."""

    mjd_utc: float
    reported_km: Vector
    horizons_km: Vector
    residual_km: float


def compare_tess_position(
    time_utc: str | float,
    *,
    sys: str,
    ctr: str | float,
    pos1: str | float,
    pos2: str | float,
    pos3: str | float,
    http: HttpClient | None = None,
) -> TessPositionComparison:
    """Compare the ADES satellite coordinates at the reported UTC mid-time.

    Use an ISO UTC time or MJD(UTC). Only sys=ICRF_KM and ctr=399 are supported.
    An injected HTTP client must be dedicated to JPL Horizons. Call serially.
    Invalid inputs raise ValueError. A service failure raises an AdapterError.
    """
    if sys != "ICRF_KM" or ctr not in (399, "399"):
        raise ValueError("TESS requires Earth-centred ICRF_KM coordinates (ctr=399)")
    reported = (float(pos1), float(pos2), float(pos3))
    if not all(map(math.isfinite, reported)):
        raise ValueError("TESS position components must be finite")
    mjd = parse_utc(time_utc)
    # Horizons prints nine decimal places in the JDUT column. For the
    # entire TESS mission Horizons uses UTC for UT.
    jd = f"{mjd + 2400000.5:.9f}"
    params = {
        "format": "text",
        "COMMAND": "'-95'",
        "CENTER": "'500@399'",
        "MAKE_EPHEM": "YES",
        "EPHEM_TYPE": "VECTORS",
        "REF_PLANE": "FRAME",
        "OUT_UNITS": "KM-S",
        "REF_SYSTEM": "ICRF",
        "VEC_CORR": "NONE",
        "TIME_TYPE": "UT",
        "TLIST": f"'{jd}'",
        "TLIST_TYPE": "JD",
        "OBJ_DATA": "NO",
        "CSV_FORMAT": "YES",
        "VEC_TABLE": "1",
    }
    client = http or _HTTP
    if client.allowed_hosts not in (None, _HOSTS):
        raise ValueError("Use a dedicated JPL Horizons HTTP client")
    client.allowed_hosts = _HOSTS
    body = client.request_text("GET", _URL, params=params)
    expected = _read_position(body, jd)
    return TessPositionComparison(
        mjd, reported, expected, math.dist(reported, expected)
    )


def _read_position(body: str, jd: str) -> Vector:
    """Require one position for TESS at the exact requested epoch."""
    if body.count("$$SOE") != 1 or body.count("$$EOE") != 1:
        raise ArchiveAPIError("Horizons did not return one ephemeris")
    header, data = body.split("$$SOE")
    lines = {" ".join(line.split()) for line in header.splitlines()}
    required = {
        "Center-site name: BODY CENTER",
        "Output units : KM-S",
        "Output type : GEOMETRIC cartesian states",
        "Reference frame : ICRF",
        "JDUT , Calendar Date (UT ), X, Y, Z,",
    }
    if not required.issubset(lines):
        raise ArchiveAPIError("Unexpected Horizons reference frame, units or columns")
    for field, value in (
        ("Target body name:", "TESS (spacecraft) (-95)"),
        ("Center body name:", "Earth (399)"),
    ):
        matches = [
            line.split("{")[0].strip() for line in lines if line.startswith(field)
        ]
        if matches != [f"{field} {value}"]:
            raise ArchiveAPIError(f"Expected {value} in Horizons response")
    rows = data.partition("$$EOE")[0].strip().splitlines()
    if len(rows) != 1:
        raise ArchiveAPIError("Expected one Horizons position")
    cells = [cell.strip() for cell in rows[0].rstrip(",").split(",")]
    if len(cells) != 5 or cells[0] != jd:
        raise ArchiveAPIError("Unexpected Horizons epoch or position columns")
    try:
        result = (float(cells[2]), float(cells[3]), float(cells[4]))
    except ValueError as exc:
        raise ArchiveAPIError("Unreadable Horizons position") from exc
    if not all(map(math.isfinite, result)):
        raise ArchiveAPIError("Non-finite Horizons position")
    return result

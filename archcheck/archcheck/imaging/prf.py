"""Read the TESS pixel response function (PRF) at one detector location.

MAST supplies a grid of 5 by 5 models per CCD. Each samples the light
distribution of a point source at 9 subpixels per pixel in both directions.
See the 00README.txt files in the two calibration directories at
https://archive.stsci.edu/missions/tess/models/prf_fitsfiles/.
"""

from bisect import bisect_right
from dataclasses import dataclass
from io import BytesIO

import numpy as np
from astropy.io import fits
from numpy.typing import NDArray

from archcheck.adapters.base import ArchiveAPIError, HttpClient

_BASE = "https://archive.stsci.edu/missions/tess/models/prf_fitsfiles"
# The filenames use one-based FFI coordinates, including the 44 leading columns.
_COLUMNS = (45, 557, 1069, 1580, 2092)
_ROWS = (1, 513, 1025, 1536, 2048)
# Last digit of each model's timestamp, by camera (row) and CCD (column).
_V1 = ("0000", "0001", "1111", "1111")
_V2 = ("0111", "1111", "1222", "2222")
_PRIMARY_BYTES = 115200  # One 2880-byte header block and 39 padded data blocks.


@dataclass(frozen=True)
class PrfModel:
    """Interpolated PRF and the calibration files that contributed to it."""

    samples: NDArray[np.float64]
    files: tuple[str, ...]


def _weights(grid: tuple[int, ...], p: float) -> tuple[tuple[int, float], ...]:
    if not grid[0] <= p <= grid[-1]:
        raise ValueError("position outside the TESS calibration grid")
    j = min(bisect_right(grid, p), len(grid) - 1)
    lo, hi = grid[j - 1], grid[j]
    fraction = (p - lo) / (hi - lo)
    return ((lo, 1 - fraction), (hi, fraction))


def _samples(data: bytes, expected: dict[str, object]) -> NDArray[np.float64]:
    # Read just the primary image. The second HDU holds model uncertainties.
    stream = BytesIO(data)
    try:
        header = fits.Header.fromfile(stream)
    except (ValueError, OSError) as exc:
        raise ArchiveAPIError("unreadable TESS PRF header") from exc
    if (
        len(data) != _PRIMARY_BYTES
        or stream.tell() != 2880
        or any(header.get(k) != v for k, v in expected.items())
        or header.get("BZERO", 0) != 0
        or header.get("BSCALE", 1) != 1
    ):
        raise ArchiveAPIError("unexpected TESS PRF calibration or FITS format")
    image = np.frombuffer(data, dtype=">f8", offset=2880, count=117**2).reshape(
        117, 117
    )
    # Each file sums to 81 (9 by 9 samples per pixel), less any light that
    # falls outside its 117 by 117 grid: up to about 0.03% in some files.
    if not np.isfinite(image).all() or not np.isclose(image.sum(), 9**2, rtol=1e-3):
        raise ArchiveAPIError("invalid TESS PRF samples or normalization")
    return image


def load_prf(
    http: HttpClient, sector: int, camera: int, ccd: int, x: float, y: float
) -> PrfModel:
    """Interpolate a PRF at zero-based FFI column x and row y."""
    if sector < 1 or not (1 <= camera <= 4 and 1 <= ccd <= 4):
        raise ValueError("invalid TESS sector, camera or CCD")
    if sector < 4:
        start, date, digits = 1, "201824316360", _V1
    else:
        start, date, digits = 4, "201910718190", _V2
    folder = f"{_BASE}/start_s{start:04d}/cam{camera}_ccd{ccd}"
    prefix = f"tess{date}{digits[camera - 1][ccd - 1]}-prf-{camera}-{ccd}"
    columns, rows = _weights(_COLUMNS, x + 1), _weights(_ROWS, y + 1)
    expected = {
        "TELESCOP": "TESS",
        "DATATYPE": "PRF",
        "BITPIX": -64,
        "NAXIS": 2,
        "NAXIS1": 117,
        "NAXIS2": 117,
        "NSAMP": 9,
        "CRPIX1P": 59,
        "CRPIX2P": 59,
        "CAM": camera,
        "CCD": ccd,
        "VERSION": None if sector < 4 else "UPDATED_2.0",
    }
    image = np.zeros((117, 117))
    files = []
    for col, wx in columns:
        for row, wy in rows:
            if wx * wy == 0:
                continue
            name = f"{prefix}-row{row:04d}-col{col:04d}.fits"
            data = http.request_range(f"{folder}/{name}", 0, _PRIMARY_BYTES)
            grid = _samples(data, {**expected, "CCD_CREF": col, "CCD_RREF": row})
            image += wx * wy * grid
            files.append(name)
    return PrfModel(image, tuple(files))

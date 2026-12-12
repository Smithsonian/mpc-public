"""TESS calibrated full-frame images (FFIs) at MAST, for MPC code C57.

The search services suggest files. Only the science header gives evidence
of time and coverage. The current index can miss older releases, so this
adapter can confirm a match but cannot support rejection.
"""

from __future__ import annotations

import io
import re
from typing import ClassVar

from astropy.io import fits

from archcheck.adapters.base import ArchiveAdapter, ArchiveAPIError
from archcheck.footprint import image_footprint
from archcheck.models import Exposure, SkyRegion, TimeWindow
from archcheck.tess_index import tess_candidates

_ROOT = "https://archive.stsci.edu/missions/tess/ffi/"
_NAME = re.compile(
    r"tess([0-9]{4})([0-9]{3})[0-9]{6}-s([0-9]{4})-([1-4])-([1-4])-([0-9]{4})-s_ffic\.fits"
)
_HEADER_BYTES = 8 * 2880  # primary + science headers, with room for one more FITS block
_CLOCK = (
    "TIMESYS",
    "TIMEREF",
    "TASSIGN",
    "TIMEUNIT",
    "BJDREFI",
    "BJDREFF",
    "TSTART",
    "TSTOP",
    "BARYCORR",
    "TELAPSE",
)


def ffi_path(filename: str, *, original: bool = False) -> str:
    """Build a relative path at MAST from a calibrated SPOC file name."""
    m = _NAME.fullmatch(filename)
    if m is None:
        raise ValueError("expected a SPOC calibrated TESS FFI basename")
    year, day, sector, camera, ccd, _ = m.groups()
    if original and sector != "0001":
        raise ValueError("only the original Sector 1 release has been tested")
    directory = f"s{sector}" + ("_original" if original else "")
    return f"{directory}/{year}/{day}/{camera}-{ccd}/{filename}"


def _science_header(primary: fits.Header, image: fits.Header, filename: str) -> None:
    """Check the file type, detector and science area before using its WCS."""
    if (
        primary["SIMPLE"] is not True
        or primary["NAXIS"] != 0
        or primary["TELESCOP"] != "TESS"
        or primary["SIMDATA"] is not False
        or image["TELESCOP"] != "TESS"
        or image["SIMDATA"] is not False
    ):
        raise ValueError("expected an observed TESS image")
    if (
        image["XTENSION"] != "IMAGE"
        or image["IMAGTYPE"] != "cal"
        or image["BITPIX"] != -32
        or image["BUNIT"] != "electrons/s"
        or (image["NAXIS"], image["NAXIS1"], image["NAXIS2"]) != (2, 2136, 2078)
        or image.get("BSCALE", 1) != 1
        or image.get("BZERO", 0) != 0
        or image["GCOUNT"] != 1
        or image["PCOUNT"] != 0
    ):
        raise ValueError("unsupported calibrated TESS image layout")
    if tuple(image[k] for k in ("SCCSA", "SCCED", "SCIROWS", "SCIROWE")) != (
        45,
        2092,
        1,
        2048,
    ):
        raise ValueError("unexpected TESS science pixel bounds")
    _, _, camera, ccd, config, _ = filename.split("-")
    if (image["CAMERA"], image["CCD"], primary["SCCONFIG"]) != (
        int(camera),
        int(ccd),
        int(config),
    ):
        raise ValueError("TESS detector or configuration differs from the file name")
    if not isinstance(image["DQUALITY"], int) or image["DQUALITY"] < 0:
        raise ValueError("invalid TESS image quality flags")
    if not isinstance(primary["DATA_REL"], int) or not primary["PROCVER"]:
        raise ValueError("missing TESS release information")


class MastTessAdapter(ArchiveAdapter):
    """Search public SPOC FFIs and retain the release and the native image clock."""

    name = "mast_tess"
    obscodes: ClassVar[frozenset[str]] = frozenset({"C57"})
    allowed_hosts: ClassVar[frozenset[str]] = frozenset(
        {
            "mast.stsci.edu",
            "tess.mit.edu",
            "stpubdata.s3.amazonaws.com",
            "archive.stsci.edu",
        }
    )
    rate_limit_per_s = 2.0
    max_window_days = 1 / 24
    max_region_deg = 0.5
    max_exptime_s = 1801.0
    max_rows_per_query = 100
    server_applies_window = False
    can_reject = False
    time_format = "btjd"
    time_scale = "TDB"
    time_convention = "START"

    def _query(self, obscode: str, window: TimeWindow, region: SkyRegion) -> list[str]:
        return tess_candidates(self.http, window, region)

    def _exposure(self, row: str, obscode: str, region: SkyRegion) -> Exposure:
        return self.read_ffi(row)

    def read_ffi(self, filename: str, *, original: bool = False) -> Exposure:
        """Read one named FFI, optionally from the original Sector 1 directory.

        Use exposure_times_many to interpret its clock. A named file can be
        inspected independently of the sector and product search services.
        """
        path = ffi_path(filename, original=original)
        buf = io.BytesIO(self.http.request_range(_ROOT + path, 0, _HEADER_BYTES))
        try:
            primary = fits.Header.fromfile(buf)
            image = fits.Header.fromfile(buf)
            _science_header(primary, image, filename)
            # FITS gives one-based pixel centres. The footprint uses zero-based edges.
            fp = image_footprint(image, (43.5, 2091.5, -0.5, 2047.5))
            return self.exposure(
                exposure_id=path,
                ccd=f"{image['CAMERA']}-{image['CCD']}",
                time_native=str(image["TSTART"]),
                exptime_s=float(image["TELAPSE"]) * 86400,
                coverage=self.area(fp),
                extra={
                    "url": _ROOT + path,
                    "sector": int(path[1:5]),
                    "camera": image["CAMERA"],
                    "ccd": image["CCD"],
                    "data_rel": primary["DATA_REL"],
                    "procver": primary["PROCVER"],
                    "ffiindex": primary.get("FFIINDEX"),
                    "dquality": image["DQUALITY"],
                    "clock": {k: image[k] for k in _CLOCK},
                    "science_offset": buf.tell(),
                    "checksum": image["CHECKSUM"],
                },
            )
        except (KeyError, ValueError, TypeError, OSError, EOFError) as exc:
            raise ArchiveAPIError(f"unusable TESS FFI {path}: {exc}") from exc

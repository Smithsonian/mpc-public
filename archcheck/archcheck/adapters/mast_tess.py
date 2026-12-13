"""TESS calibrated full-frame images (FFIs) at MAST, for MPC code C57.

The search services suggest files. Only the science header gives evidence
of time and coverage. The current index can miss older releases, so this
adapter can confirm a match but cannot support rejection.
"""

from __future__ import annotations

import io
import math
import re
from collections.abc import Mapping
from typing import Any, ClassVar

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


_CLOCK_REQUIRED = {
    "TIMESYS": "TDB",
    "TIMEREF": "SOLARSYSTEM",
    "TASSIGN": "SPACECRAFT",
    "TIMEUNIT": "d",
    "BJDREFI": 2457000,
    "BJDREFF": 0.0,
}


def read_clock(image: Mapping[str, Any]) -> tuple[float, float]:
    """Check the time keywords of one science header. Return (light_time_s, exptime_s).

    TSTART and TSTOP are TDB Julian dates minus 2457000 (BTJD), measured at
    the spacecraft, to which the pipeline ADDED ``BARYCORR``: the light travel
    time to the Solar System barycentre, for the direction of the reference
    pixel (``BTC_PIX1``, ``BTC_PIX2``, one-based), at mid-time. The core
    subtracts it (``light_time_s``). Checked against JPL Horizons to 1.7 ms
    (docs/tess-review.md, section 2.1).

    The duration returned is TSTOP - TSTART, so that the core's mid-time is
    the middle of TSTART and TSTOP. It is NOT TELAPSE: in reprocessed
    releases the electronics correction moved starts by +31 ms and ends by
    +11 ms (TESS DRN 30, section 2.1), so TSTOP - TSTART is 20 ms shorter
    than TELAPSE, which stays nominal. Using TELAPSE would move the mid-time
    10 ms late. TELAPSE is only a consistency check. EXPOSURE is much
    shorter (dead time and cosmic-ray rejection) and is not used.

    This reads keywords and subtracts two numbers in the same scale; it
    converts no time. Raise ValueError if anything is missing or
    implausible.
    """
    for key, value in _CLOCK_REQUIRED.items():
        if image.get(key) != value:
            raise ValueError(f"TESS image requires {key} = {value}")
    try:
        start, stop, correction, elapsed = (
            float(image[k]) for k in ("TSTART", "TSTOP", "BARYCORR", "TELAPSE")
        )
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError("missing or invalid TESS image time") from exc
    if not all(map(math.isfinite, (start, stop, correction, elapsed))):
        raise ValueError("non-finite TESS image time")
    # The light travel time across one astronomical unit is about 499 s.
    if abs(correction) * 86400 > 600.0:
        raise ValueError("implausible TESS BARYCORR")
    span = (stop - start) * 86400
    if start >= stop or elapsed <= 0 or abs(span - elapsed * 86400) > 1.0:
        raise ValueError("inconsistent TESS time bounds and TELAPSE")
    return correction * 86400, span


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
    # TSTART is a TDB Julian date minus 2457000 (BTJD), with the barycentric
    # correction BARYCORR added. See read_clock.
    time_format = "jd"
    time_zero_jd = 2457000.0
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
            light_time_s, exptime_s = read_clock(image)
            # FITS gives one-based pixel centres. The footprint uses zero-based edges.
            fp = image_footprint(image, (43.5, 2091.5, -0.5, 2047.5))
            exposure = self.exposure(
                exposure_id=path,
                ccd=f"{image['CAMERA']}-{image['CCD']}",
                time_native=str(image["TSTART"]),
                exptime_s=exptime_s,
                light_time_s=light_time_s,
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
        # The file name holds the start (UTC, to the second). A header from
        # another file would disagree. The name's clock can differ from the
        # header by a few seconds (for example in reprocessed releases).
        self.check_start(exposure, filename[4:17], "%Y%j%H%M%S", 60.0)
        return exposure

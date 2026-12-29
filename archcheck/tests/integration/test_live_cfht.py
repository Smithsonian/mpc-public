"""Live checks for CFHT (T14). Nightly only: pytest -m integration.

T14 is registered as testing, so the Checker does not ask it yet. This asks
the adapter directly for raw exposure 1605920o (2013-01-17, 120 s, COSMOS
field).
"""

import pytest

from archcheck.adapters.base import SourceUnavailable
from archcheck.adapters.cadc_cfht import CadcCfhtAdapter
from archcheck.footprint import contains
from archcheck.models import SkyRegion, TimeWindow

RA, DEC = 150.1208, 2.2057
START_MJD = 56309.54866
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)
WINDOW = TimeWindow(start_mjd=START_MJD - 2 / 86400, end_mjd=START_MJD + 2 / 86400)


@pytest.mark.integration
def test_cadc_returns_the_raw_exposure():
    try:
        exps = CadcCfhtAdapter().find_exposures("T14", WINDOW, POINT)
    except SourceUnavailable as exc:
        pytest.skip(f"CADC TAP unavailable: {exc}")
    found = {e.exposure_id: (e.time_native, round(e.exptime_s, 3)) for e in exps}
    assert found == {"1605920o": ("56309.54866", 120.115)}
    # The position check relies on CADC's outline, so check it holds the field.
    (e,) = exps
    assert contains(e.coverage.footprint, RA, DEC, margin_deg=0.0)[0]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("start", "ra", "dec", "exposure", "time", "hidden"),
    [
        # SITELLE: the shutter time from the raw header.
        (58753.31503, 328.40, 17.67, "2438730o", "2019-09-27T07:33:41.218", False),
        # CFH12K, 2000-01-01: CADC's start is 7 minutes late, the header is right.
        (51544.60505, 142.57, 19.69, "515611o", "2000-01-01T14:31:16.00", False),
        # On CFHT's own list, but hidden at CADC. If this fails because CADC now
        # shows the exposure, choose another one.
        (60910.60631, 81.7535, 33.6120, "3214603o", None, True),
    ],
)
def test_other_cameras_and_hidden_exposures(start, ra, dec, exposure, time, hidden):
    a = CadcCfhtAdapter()
    window = TimeWindow(start_mjd=start - 5 / 86400, end_mjd=start + 5 / 86400)
    try:
        exps = a.find_exposures(
            "T14", window, SkyRegion(ra_deg=ra, dec_deg=dec, radius_deg=0.0)
        )
    except SourceUnavailable as exc:
        pytest.skip(f"CADC or CFHT unavailable: {exc}")
    (e,) = [e for e in exps if e.exposure_id == exposure]
    assert time is None or e.time_native == time
    assert (e.time_error_s > 0) is hidden

"""Live checks for CFHT MegaCam (T14). Nightly only: pytest -m integration.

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
    assert contains(e.footprint, RA, DEC, margin_deg=0.0)[0]

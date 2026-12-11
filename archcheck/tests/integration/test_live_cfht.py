"""Live checks for CFHT MegaCam (568). Nightly only: pytest -m integration.

568 is registered as shadow until its times are checked against raw headers,
so the Checker does not route to it yet; these ask the adapters directly for
raw exposure 1605920o (2013-01-17, 120 s, COSMOS field).
"""

import pytest

from archcheck.adapters.base import SourceUnavailable
from archcheck.adapters.cadc_cfht import CadcCfhtAdapter
from archcheck.adapters.cadc_ssois import CadcSsoisAdapter
from archcheck.models import SkyRegion, TimeWindow

RA, DEC = 150.1208, 2.2057
START_MJD = 56309.54866
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)
WINDOW = TimeWindow(start_mjd=START_MJD - 2 / 86400, end_mjd=START_MJD + 2 / 86400)


@pytest.mark.integration
def test_cadc_returns_the_raw_exposure():
    try:
        exps = CadcCfhtAdapter().find_exposures("568", WINDOW, POINT)
    except SourceUnavailable as exc:
        pytest.skip(f"CADC TAP unavailable: {exc}")
    found = {e.exposure_id: (e.time_native, round(e.exptime_s, 3)) for e in exps}
    assert found == {"1605920o": ("56309.54866", 120.115)}


@pytest.mark.integration
def test_ssois_returns_the_raw_exposure_for_568():
    try:
        exps = CadcSsoisAdapter().find_exposures("568", WINDOW, POINT)
    except SourceUnavailable as exc:
        pytest.skip(f"SSOIS unavailable: {exc}")
    found = {e.exposure_id: e.time_native for e in exps}
    assert found.get("1605920o") == "2013-01-17T13:11:03", sorted(found)

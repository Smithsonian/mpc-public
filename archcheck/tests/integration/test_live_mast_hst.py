"""Live checks for Hubble (250) at MAST. Nightly only: pytest -m integration.

250 is registered as testing, so the Checker does not ask it yet. This asks
the adapter directly for ACS/WFC exposure jffv42k6q (2025-02-25, 375 s,
program 17797). Its start time and exposure time were checked against the
_flc file's header (EXPSTART 60731.49578864, EXPTIME 375.0).
"""

import pytest

from archcheck.adapters.base import SourceUnavailable
from archcheck.adapters.mast_hst import MastHstAdapter
from archcheck.footprint import contains
from archcheck.models import SkyRegion, TimeWindow

RA, DEC = 162.4132487, 10.9310847  # on CCD polygon 1 of jffv42k6q
START_MJD = 60731.495788622684  # t_min of jffv42k6q
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)
WINDOW = TimeWindow(start_mjd=START_MJD - 2 / 86400, end_mjd=START_MJD + 2 / 86400)


@pytest.mark.integration
def test_mast_returns_the_exposure_with_one_footprint_per_ccd():
    try:
        exps = MastHstAdapter().find_exposures("250", WINDOW, POINT)
    except SourceUnavailable as exc:
        pytest.skip(f"MAST TAP unavailable: {exc}")
    found = {(e.exposure_id, e.ccd): (e.time_native, e.exptime_s) for e in exps}
    assert found == {
        ("jffv42k6q", "1"): ("60731.495788622684", 375.0),
        ("jffv42k6q", "2"): ("60731.495788622684", 375.0),
    }
    # The position check relies on MAST's polygons, so check that the CCD
    # that holds the position covers it.
    (e,) = [x for x in exps if x.ccd == "1"]
    assert contains(e.coverage.footprint, RA, DEC, margin_deg=0.0)[0]

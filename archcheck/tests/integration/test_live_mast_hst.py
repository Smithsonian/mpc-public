"""Live checks for Hubble (250) at MAST. Nightly only: pytest -m integration.

250 is registered as testing, so the Checker does not ask it yet. This asks
the adapter directly for ACS/WFC exposure jf560redq (2024-09-14, 337 s). Its
start time and exposure time were checked against the _flc file's header
(EXPSTART 60567.24181286, EXPTIME 337.0). Asteroid (327962) 2007 EJ151 is in
it. The position is from JPL Horizons (observer: Hubble, @-48; astrometric)
at EXPSTART + EXPTIME / 2.
"""

import pytest

from archcheck.adapters.base import SourceUnavailable
from archcheck.adapters.mast_hst import MastHstAdapter
from archcheck.footprint import contains
from archcheck.models import SkyRegion, TimeWindow

RA, DEC = 112.125867059, 26.104515196  # on CCD polygon 1 of jf560redq
START_MJD = 60567.24181284722  # t_min of jf560redq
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
        ("jf560redq", "1"): ("60567.24181284722", 337.0),
        ("jf560redq", "2"): ("60567.24181284722", 337.0),
    }
    # The position check relies on MAST's polygons, so check that the CCD
    # that holds the position covers it.
    (e,) = [x for x in exps if x.ccd == "1"]
    assert contains(e.coverage.footprint, RA, DEC, margin_deg=0.0)[0]

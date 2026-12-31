"""Live checks for Subaru HSC (T09). Nightly only: pytest -m integration.

The same exposure is asked at both archives: HSCA021804XX (2015-01-25, 60 s).
"""

import pytest

from archcheck.adapters.base import SourceUnavailable
from archcheck.adapters.cadc_subaru import CadcSubaruAdapter
from archcheck.adapters.smoka_hsc import SmokaHscAdapter
from archcheck.models import SkyRegion, TimeWindow

RA, DEC = 177.77479, 3.90456
START_MJD = 57047.57312434028
POINT = SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)
WINDOW = TimeWindow(start_mjd=START_MJD - 2 / 86400, end_mjd=START_MJD + 2 / 86400)


def ask(adapter):
    try:
        found = adapter.find_exposures("T09", WINDOW, POINT)
    except SourceUnavailable as exc:
        pytest.skip(f"{adapter.name} unavailable: {exc}")
    return [(e.exposure_id, e.exptime_s) for e in found]


@pytest.mark.integration
def test_cadc_returns_the_exposure():
    assert ask(CadcSubaruAdapter()) == [("HSCA021804XX", 60.0)]


@pytest.mark.integration
@pytest.mark.skip(reason="SMOKA's robots.txt forbids robots. Ask NAOJ first (TODO.md).")
def test_smoka_returns_the_exposure():
    assert ask(SmokaHscAdapter()) == [("HSCA021804XX", 60.0)]

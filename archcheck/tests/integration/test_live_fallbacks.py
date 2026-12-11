"""Live checks of the W84 fallbacks (NSC via TAP, CADC SSOIS). Nightly only: -m integration.

The fixture test cannot reach these adapters, because the Checker asks a fallback
only while the official archive is down. So these tests ask the adapters directly
for the noirlab_archive fixture exposure. NSC DR2 holds it as an InstCal product.
"""

import pytest

from archcheck.adapters.base import SourceUnavailable
from archcheck.adapters.datalab_nsc import DatalabNscAdapter
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import parse_utc

RA, DEC = 227.5251615214173, -27.026013823449265
START_MJD = parse_utc("2014-04-28T08:07:52.434684")[1]


@pytest.mark.integration
def test_nsc_returns_the_ccd_covering_the_fixture_position():
    a = DatalabNscAdapter()
    window = TimeWindow(start_mjd=START_MJD - 1 / 86400, end_mjd=START_MJD + 1 / 86400)
    try:
        exps = a.find_exposures(
            "W84", window, SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0)
        )
    except SourceUnavailable as exc:  # Data Lab's database is sometimes down
        pytest.skip(f"NSC TAP unavailable: {exc}")
    found = {(e.exposure_id, e.ccd) for e in exps}
    assert ("c4d_140428_080931_ooi_VR_v1", "26") in found, sorted(found)


@pytest.mark.integration
def test_ssois_returns_the_fixture_raw_exposure():
    from archcheck.adapters.cadc_ssois import CadcSsoisAdapter

    a = CadcSsoisAdapter()
    window = TimeWindow(start_mjd=START_MJD - 2 / 86400, end_mjd=START_MJD + 2 / 86400)
    try:
        exps = a.find_exposures(
            "W84", window, SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0)
        )
    except SourceUnavailable as exc:
        pytest.skip(f"SSOIS unavailable: {exc}")
    found = {e.exposure_id: e.time_native for e in exps}
    assert found.get("c4d_140428_080931_ori") == "2014-04-28T08:08:12", sorted(found)

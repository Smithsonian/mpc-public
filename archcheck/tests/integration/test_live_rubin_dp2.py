"""Live check of the Rubin DP2 adapter (X05). Needs a Rubin token.

Run with: pytest -m "integration and credentialed". It is skipped when no
token is configured. The position and time are those of a DP2 DiaSource on
visit 2025071100176, which was checked by hand on 2026-12-09. DP2 data may only
be seen by Rubin data-rights holders, so the test prints no row values.
"""

import pytest
from astropy.time import Time
from conftest import exposure_times

from archcheck.adapters.rubin_dp2 import RubinDp2Adapter
from archcheck.config import resolve_credential
from archcheck.models import SkyRegion, TimeWindow

RA, DEC = 251.21589108913207, -31.690101675835358
START_UTC = Time(60867.97319598658, format="mjd", scale="tai").utc.mjd


@pytest.mark.integration
@pytest.mark.credentialed
def test_dp2_returns_the_detectors_under_a_known_diasource():
    if not resolve_credential(RubinDp2Adapter.credential_name):
        pytest.skip("no Rubin token configured (see README.md, rule 10)")
    window = TimeWindow(
        start_mjd=START_UTC - 120 / 86400, end_mjd=START_UTC + 120 / 86400
    )
    exps = RubinDp2Adapter().find_exposures(
        "X05", window, SkyRegion(ra_deg=RA, dec_deg=DEC, radius_deg=0.0)
    )
    assert {e.exposure_id for e in exps} == {"2025071100176"}
    assert sorted(e.ccd or "" for e in exps) == ["93", "94", "96", "97"]
    assert {exposure_times(e).mid_utc for e in exps} == {"2025-07-11T23:21:02.134"}

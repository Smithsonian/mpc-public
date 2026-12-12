"""Live MAST check for the Juno cadence crossing midnight."""

import pytest
from conftest import all_active

from archcheck import Checker, Decision, Reason


@pytest.mark.integration
def test_juno_mid_time_and_ccd():
    r = Checker(registry=all_active("C57")).check_observation(
        "C57", "2023-11-26T00:00:07.326Z", 162.597211171, 0.249182324
    )
    if r.reason is Reason.SOURCE_DOWN:
        pytest.skip(f"TESS services unavailable: {r.attempts}")
    assert r.decision is Decision.PASS, r.attempts
    assert r.match.exposure.extra["ffiindex"] == 884322
    assert r.match.exposure.ccd == "4-2"

"""Live checks for ZTF (I41), at IRSA and Fink. Run with: pytest -m integration."""

import pytest

from archcheck.adapters.base import SourceUnavailable
from archcheck.adapters.fink_ztf import FinkZtfAdapter
from archcheck.adapters.irsa_ztf import IrsaZtfAdapter
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import parse_utc


@pytest.mark.integration
@pytest.mark.parametrize(
    ("adapter", "start", "ra", "dec", "exposure"),
    [
        (IrsaZtfAdapter, "2020-01-07T11:02:17.273", 150.1, 2.2, "110145991"),
        (FinkZtfAdapter, "2026-12-24T08:57:15", 51.2995068, 19.179544, "364437309"),
    ],
)
def test_known_exposure_is_found(adapter, start, ra, dec, exposure):
    t = parse_utc(start)
    window = TimeWindow(start_mjd=t - 0.005, end_mjd=t + 0.005)
    point = SkyRegion(ra_deg=ra, dec_deg=dec, radius_deg=0.0)
    try:
        exps = adapter().find_exposures("I41", window, point)
    except SourceUnavailable as exc:
        pytest.skip(f"unavailable: {exc}")
    assert {e.exposure_id for e in exps} == {exposure}

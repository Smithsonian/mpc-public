"""Live checks for Roman WFI (289). Nightly only: pytest -m integration.

289 is registered as testing, so the Checker does not ask it yet. These ask
the adapter directly for one hour of commissioning dataset K (program 1083,
2026-09-30, near RA 303.1, Dec -19.9: 294 s exposures at one attitude). The
dataset starts at 16:20 UTC that day. On 2026-12-12 this hour gave 180
detector rows (the cassette search_dataset_k.json).

Read a failure as news about the service, and write what it shows in the
cassette README.
"""

import pytest
from conftest import exposure_times

from archcheck.adapters.base import SourceUnavailable
from archcheck.adapters.mast_roman_wfi import MastRomanWfiAdapter
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import parse_utc

FIELD = SkyRegion(ra_deg=303.1, dec_deg=-19.9, radius_deg=0.2)
HOUR = TimeWindow(
    start_mjd=parse_utc("2026-09-30T17:00:00"), end_mjd=parse_utc("2026-09-30T18:00:00")
)
DETECTORS = {f"WFI{n:02d}" for n in range(1, 19)}


def ask(window):
    try:
        return MastRomanWfiAdapter().find_exposures("289", window, FIELD)
    except SourceUnavailable as exc:
        pytest.skip(f"MAST unavailable: {exc}")


@pytest.mark.integration
def test_mast_returns_detector_rows_for_dataset_k():
    exposures = ask(HOUR)
    assert exposures, "no rows: check the cone, the time range and the row kinds"
    assert {e.ccd for e in exposures} <= DETECTORS
    for e in exposures:
        t = exposure_times(e)  # the start time can be read
        assert HOUR.start_mjd <= parse_utc(t.start_utc) <= HOUR.end_mjd
        assert 60.0 <= e.exptime_s <= 1200.0
        assert len(e.coverage.footprint.vertices) >= 4


@pytest.mark.integration
def test_mast_has_nothing_in_that_field_a_year_earlier():
    year_before = TimeWindow(
        start_mjd=HOUR.start_mjd - 365.0, end_mjd=HOUR.end_mjd - 365.0
    )
    assert ask(year_before) == []

"""Live check of the DP2 lookup. It needs a Rubin token.

Run with ``pytest -m credentialed``. The test is skipped unless a Rubin token
is configured (the ``rubin`` credential). It looks up the 18 DP2 detections
that Rubin published as its example for submitters. The live rows must agree
with the published values.
"""

import csv
from pathlib import Path

import pytest

from archcheck.adapters.rubin_dp2 import RubinDp2Adapter
from archcheck.config import resolve_credential
from archcheck.models import SkyRegion, TimeWindow

pytestmark = [pytest.mark.integration, pytest.mark.credentialed]

EXAMPLE = (
    Path(__file__).parents[1]
    / "adapters"
    / "cassettes"
    / "rubin_dp2"
    / "rubin_example.db.csv"
)


def test_rubins_published_example_is_found():
    if not resolve_credential(RubinDp2Adapter.credential_name):
        pytest.skip("no Rubin token configured (see README.md, rule 10)")
    want = {f"LSST-DP2-S-{r['id']}": r for r in csv.DictReader(EXAMPLE.open())}
    found = RubinDp2Adapter().find_exposures(
        "X05",
        TimeWindow(start_mjd=60000.0, end_mjd=60001.0),  # not used by an ID lookup
        SkyRegion(ra_deg=0, dec_deg=0, radius_deg=0),
        list(want),
    )
    assert {e.source_id for e in found} == set(want)
    for e in found:
        r = want[e.source_id]
        seconds = (float(e.time_native) - float(r["midpointMjdTai"])) * 86400
        assert abs(seconds) < 0.001
        assert e.coverage.position == pytest.approx(
            (float(r["ra"]), float(r["dec"])), abs=1e-7
        )

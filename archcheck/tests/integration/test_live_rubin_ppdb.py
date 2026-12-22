"""Live check of the Rubin PPDB adapter. It needs a Rubin token.

Run with ``pytest -m credentialed``. The test is skipped unless a Rubin token
is configured (the ``rubin`` credential). It takes a few detections that
the MPC accepted from ``ppdb.SSObservation``, then looks up their IDs with the
adapter. Every one must be found, at the position and mid-time the MPC holds.
"""

import pytest
from astropy.time import Time
from conftest import exposure_times

from archcheck.adapters.rubin_ppdb import TAP_URL, RubinPpdbAdapter
from archcheck.adapters.tap import tap_query
from archcheck.config import resolve_credential
from archcheck.footprint import angular_separation_deg
from archcheck.models import SkyRegion, TimeWindow

pytestmark = [pytest.mark.integration, pytest.mark.credentialed]

QUERY = (
    "SELECT TOP 5 obssubid, ra, dec, midpointMjdTai FROM ppdb.SSObservation"
    " WHERE processing = 'AP-DS' AND diaSourceId IS NOT NULL"
)


def test_accepted_detections_are_found_by_their_ids():
    if not resolve_credential(RubinPpdbAdapter.credential_name):
        pytest.skip("no Rubin token configured (see README.md, rule 10)")
    a = RubinPpdbAdapter()
    accepted = tap_query(
        a.http,
        TAP_URL,
        QUERY,
        columns=("obssubid", "ra", "dec", "midpointMjdTai"),
        max_rows=10,
        service="PPDB TAP",
        headers={"Authorization": f"Bearer {a.credential()}"},
    )
    ids = [str(r["obssubid"]) for r in accepted]
    window = TimeWindow(start_mjd=60000.0, end_mjd=60001.0)  # not used by an ID lookup
    found = {
        e.source_id: e
        for e in a.find_exposures(
            "X05", window, SkyRegion(ra_deg=0, dec_deg=0, radius_deg=0), ids
        )
    }
    assert sorted(found) == sorted(ids)
    for r in accepted:
        e = found[str(r["obssubid"])]
        assert not e.detection.withdrawn
        ra, dec = e.coverage.position
        assert angular_separation_deg(ra, dec, r["ra"], r["dec"]) * 3600 < 1.0
        # SSObservation's mid-time is corrected for the shutter's motion, so it
        # can differ from the DiaSource mid-time by up to about 0.24 s.
        mid = Time(exposure_times(e).mid_utc, scale="utc").tai.mjd
        assert abs(mid - r["midpointMjdTai"]) * 86400 < 0.5

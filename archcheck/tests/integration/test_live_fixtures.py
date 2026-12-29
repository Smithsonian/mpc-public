"""Live checks of each adapter's fixture. Nightly only: pytest -m integration."""

import tomllib
from pathlib import Path

import pytest
from astropy.time import Time, TimeDelta
from conftest import all_active

from archcheck import Checker

FIXTURES = sorted((Path(__file__).parent.parent / "fixtures").glob("*.toml"))


@pytest.mark.integration
@pytest.mark.parametrize("path", FIXTURES, ids=[p.stem for p in FIXTURES])
def test_fixture_cases_live(path):
    fx = tomllib.loads(path.read_text())
    exp = fx["exposure"]
    if exp.get("verified_by") == "PLACEHOLDER":
        pytest.skip(
            f"{path.name} is a placeholder; verify it against the live archive first"
        )
    start = Time(exp["start_native"], scale=exp["time_scale"].lower()).utc
    times = {
        "start": start.isot,
        "mid": (start + TimeDelta(exp["exptime_s"] / 2, format="sec")).isot,
    }
    # Packaged sources are "testing". Here we test the adapters themselves.
    checker = Checker(registry=all_active())
    for case in fx["case"]:
        r = checker.check_observation(
            exp["obscode"], times[case["time"]], case["ra_deg"], case["dec_deg"]
        )
        assert r.reason.value == case["expect_part_a"], (case["name"], r.model_dump())
        # The fixture's own adapter must decide, not a fallback that answered
        # while it failed. The file name is the adapter name.
        assert r.decided_by == path.stem, (case["name"], r.model_dump())
        if case["expect_part_a"] == "MID_MATCH":
            assert r.match.exposure.exposure_id == exp["exposure_id"]

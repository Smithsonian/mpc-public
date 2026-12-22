"""Tests for the observer position of ground-based observations."""

import math
from dataclasses import replace

import pytest

from digest2 import Digest2
from digest2.observation import Observation

EARTH_RADIUS_AU = 6.37814e6 / 149.59787e9

# Longitude (degrees east), rho cos(phi'), rho sin(phi')
SITES = {
    "G96": (249.21128, 0.845107, 0.533611),
    "X05": (289.25058, 0.864981, -0.500958),
}


def _geocentric(mjd, site):
    """Equatorial position of a site in AU, from the IAU 1982 mean sidereal time."""
    longitude, rho_cos, rho_sin = SITES[site]
    theta = math.radians(280.46061837 + 360.98564736629 * (mjd - 51544.5) + longitude)
    return [
        EARTH_RADIUS_AU * rho_cos * math.cos(theta),
        EARTH_RADIUS_AU * rho_cos * math.sin(theta),
        EARTH_RADIUS_AU * rho_sin,
    ]


# First and last observations of sample.obs, and a 3 hour arc.
TRACKLETS = [
    [(59938.38496508, 128.1511792, 17.1766500), (59938.40040208, 128.1478042, 17.1770500)],
    [(61000.200, 60.0, 20.0), (61000.325, 59.9667, 20.00625)],
]


@pytest.mark.parametrize("site", SITES)
@pytest.mark.parametrize("points", TRACKLETS)
def test_ground_site_scores_as_its_geocentric_position(
        points, site, model_path, obscodes_path, mpc_config_path):
    """A ground-based tracklet scores the same as with its observer position given."""
    ground = [
        Observation(mjd=mjd, ra=ra, dec=dec, mag=21.0, obscode=site)
        for mjd, ra, dec in points
    ]
    given = [
        replace(o, spacebased=True, earth_obs=_geocentric(o.mjd, site)) for o in ground
    ]
    with Digest2(
        model_path=model_path,
        obscodes_path=obscodes_path,
        config_path=mpc_config_path,
        repeatable=True,
    ) as d2:
        expected = d2.classify_tracklet(given).noid
        actual = d2.classify_tracklet(ground).noid

    assert actual.NEO == pytest.approx(expected.NEO, abs=0.5)
    assert actual.MB1 == pytest.approx(expected.MB1, abs=0.5)

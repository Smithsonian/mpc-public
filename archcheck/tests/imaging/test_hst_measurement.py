"""End-to-end test on a recorded Hubble exposure of asteroid (79184).

See tests/imaging/README.md, section "Hubble", for where the data come from
and which parts are filled in by the replay.
"""

from pathlib import Path

import numpy as np
import pytest
from conftest import FakeResponse, make_client

from archcheck.adapters.base import ArchiveAPIError
from archcheck.imaging.hst import (
    FLC_URL,
    HstMeasurement,
    forced_flc,
    measure_flc,
    rate_difference_snr,
)

DATA = np.load(Path(__file__).parent / "data" / "hst" / "jfcpaoatq.npz")
OBS = "jfcpaoatq"
SIZE = 168439680
# JPL Horizons, (79184) 1993 KO3 seen from Hubble (@-48), astrometric ICRF,
# at EXPSTART + EXPTIME / 2 = 2025-06-22 00:11:17.987 UTC.
RA, DEC = 16.246249626, 1.964545970
# The same at EXPSTART and EXPSTART + EXPTIME: the trail is 1.668 arcsec
# long, at position angle 73.1 degrees.
LENGTH, PA = 1.668, 73.1


def body(start, size):
    key = f"h_{start}_{size}"
    if key in DATA:
        return DATA[key].tobytes()
    for item, dtype, fill in ((4, ">f4", np.nan), (2, ">i2", 1)):
        key = f"d_{start}_{size}_{item}"
        if key in DATA:
            stamp = DATA[key]
            rows = np.full((stamp.shape[0], 4096), fill, dtype=dtype)
            rows[:, int(DATA["c0"]) : int(DATA["c1"]) + 1] = stamp
            return rows.tobytes()
    raise AssertionError(f"no recorded bytes for {start}+{size}")


def body_within(start, size):
    """Bytes inside recorded image ranges, for a request they cover."""
    pieces = sorted(
        (int(a), int(n))
        for _, a, n, _item in (k.split("_") for k in DATA.files if k.startswith("d_"))
    )
    out, at = b"", start
    for a, n in pieces:
        if a <= at < a + n:
            take = min(a + n, start + size) - at
            out += body(a, n)[at - a : at - a + take]
            at += take
            if at == start + size:
                return out
    raise AssertionError(f"no recorded bytes for {start}+{size}")


def replay(damage=None, blank=False):
    def transport(method, url, **kwargs):
        assert method == "GET"
        assert url == FLC_URL.format(OBS)
        interval = kwargs["headers"]["Range"].removeprefix("bytes=")
        a, b = map(int, interval.split("-"))
        # blank: answer bytes that were never recorded with spaces.
        try:
            data = body(a, b - a + 1)
        except AssertionError:
            try:
                data = body_within(a, b - a + 1)
            except AssertionError:
                if not blank:
                    raise
                data = b" " * (b - a + 1)
        if damage:
            data = damage(a, data)
        return FakeResponse(206, data, {"Content-Range": f"bytes {interval}/{SIZE}"})

    return make_client(transport)


def test_known_asteroid():
    http = replay()
    m = measure_flc(OBS, RA, DEC, http=http)
    assert isinstance(m, HstMeasurement)
    assert http.n_requests == 18
    assert (m.instrument, m.detector, m.filters) == ("ACS", "WFC", ("F814W",))
    assert (m.ccdchip, m.extver) == (1, 2)
    assert (m.expstart_mjd, m.exptime_s) == (60848.00732045, 91.0)
    assert m.pixel_scale_arcsec == pytest.approx(0.049, abs=0.001)
    # The trail found in the image agrees with the ephemeris.
    assert m.offset_arcsec < 0.1
    assert m.length_arcsec == pytest.approx(LENGTH, abs=0.05)
    assert m.position_angle_deg == pytest.approx(PA, abs=1.0)
    assert m.fit.snr > 100
    assert m.fit.flags == ()
    # Moving objects get the cosmic-ray bit 4096, as HSTCheck found.
    assert m.fit.flagged_fraction > 0.9
    # Warm and hot pixels (bits 64 and 16) lie under a few trail pixels.
    assert 0.0 < m.fit.bad_fraction < 0.1
    # SEP sees one long source along the fitted trail, about as wide as the
    # PSF: not the sharp, narrow shape of a cosmic ray.
    assert m.shape.found
    assert m.shape.elongation > 5
    assert m.shape.b_px == pytest.approx(1.54, abs=0.05)
    assert abs((m.shape.theta_deg - m.fit.angle_deg + 90) % 180 - 90) < 3


def test_position_off_both_ccds():
    with pytest.raises(ValueError, match="not on either CCD"):
        measure_flc(OBS, RA, DEC + 0.2, http=replay())


def test_wrong_exposure_name_in_header():
    def damage(start, data):
        return data.replace(b"jfcpaoatq", b"jfcpaoxxq") if start == 0 else data

    with pytest.raises(ArchiveAPIError, match="not an ACS/WFC or WFC3/UVIS"):
        measure_flc(OBS, RA, DEC, http=replay(damage))


def test_unexpected_units():
    def damage(start, data):
        return (
            data.replace(b"'ELECTRONS'", b"'COUNTS   '") if start == 117527040 else data
        )

    with pytest.raises(ArchiveAPIError, match="ERR,2"):
        measure_flc(OBS, RA, DEC, http=replay(damage))


def test_header_without_end():
    def damage(start, data):
        return (
            data.replace(b"END" + b" " * 77, b"XND" + b" " * 77)
            if start == 28800
            else data
        )

    # The reader asks for more blocks, up to 64, then gives up.
    http = replay(damage, blank=True)
    with pytest.raises(ArchiveAPIError, match="no END card"):
        measure_flc(OBS, RA, DEC, http=http)
    assert http.n_requests == 2 + 8  # two for the primary header


@pytest.mark.parametrize(
    ("obs_id", "ra", "dec"),
    [("JFCPAOATQ", RA, DEC), ("jfcpao", RA, DEC), (OBS, 360.0, DEC), (OBS, RA, 91.0)],
)
def test_bad_input_sends_nothing(obs_id, ra, dec):
    http = replay()
    with pytest.raises(ValueError):
        measure_flc(obs_id, ra, dec, http=http)
    assert http.n_requests == 0


def _image_header(rows):
    from astropy.io import fits

    h = fits.Header()
    for k, v in (
        ("XTENSION", "IMAGE"),
        ("BITPIX", -32),
        ("NAXIS", 2),
        ("NAXIS1", 4096),
        ("NAXIS2", rows),
        ("PCOUNT", 0),
        ("GCOUNT", 1),
        ("EXTNAME", "SCI"),
        ("EXTVER", 1),
        ("BUNIT", "ELECTRONS"),
        ("CCDCHIP", 2),
    ):
        h[k] = v
    return h


def test_image_heights_follow_the_instrument():
    # WFC3/UVIS images have 2051 rows, ACS/WFC 2048 (found by study B1).
    from archcheck.imaging.hst import HEIGHTS, _check_image

    assert HEIGHTS == {"ACS": 2048, "WFC3": 2051}
    _check_image(_image_header(2051), "SCI", 1, HEIGHTS["WFC3"])
    _check_image(_image_header(2048), "SCI", 1, HEIGHTS["ACS"])
    with pytest.raises(ArchiveAPIError, match="NAXIS2"):
        _check_image(_image_header(2051), "SCI", 1, HEIGHTS["ACS"])
    with pytest.raises(ArchiveAPIError, match="NAXIS2"):
        _check_image(_image_header(1024), "SCI", 1, HEIGHTS["WFC3"])


def test_forced_trail_at_the_ephemeris():
    m = measure_flc(OBS, RA, DEC, http=replay())
    f = forced_flc(
        OBS, RA, DEC, length_arcsec=LENGTH, position_angle_deg=PA, http=replay()
    )
    assert (f.instrument, f.filters, f.ccdchip) == ("ACS", ("F814W",), 1)
    # The sky length and direction become this exposure's pixel trail.
    assert f.length_px == pytest.approx(LENGTH / m.pixel_scale_arcsec, rel=0.02)
    assert abs((f.angle_deg - m.fit.angle_deg + 90) % 180 - 90) < 1.5
    assert f.fit.snr > 100
    # At the searched trail's own centre, length, direction and width, the
    # forced fit gives the search's flux. At the ephemeris (1 pixel away)
    # with the nominal width it collects less of it.
    same = forced_flc(
        OBS,
        m.fitted_ra_deg,
        m.fitted_dec_deg,
        length_arcsec=m.length_arcsec,
        position_angle_deg=m.position_angle_deg,
        width_px=m.fit.width_px,
        http=replay(),
    )
    assert same.fit.flux == pytest.approx(m.fit.flux, rel=0.02)
    assert 0.7 * m.fit.flux < f.fit.flux < m.fit.flux
    assert f.rate == pytest.approx(f.fit.flux / 91.0)
    assert f.rate_error == pytest.approx(f.fit.flux_error / 91.0)
    # Against itself the difference is zero; a stamp 3 arcsec away, with no
    # asteroid, is far below the asteroid.
    assert rate_difference_snr(f, f) == 0.0
    away = forced_flc(
        OBS,
        RA,
        DEC + 3 / 3600,
        length_arcsec=LENGTH,
        position_angle_deg=PA,
        http=replay(),
    )
    assert rate_difference_snr(f, away) > 50
    assert abs(away.fit.snr) < 10


def test_forced_trail_refuses_bad_input():
    with pytest.raises(ValueError, match="length_arcsec"):
        forced_flc(OBS, RA, DEC, length_arcsec=40, position_angle_deg=PA)
    with pytest.raises(ValueError, match="not on either CCD"):
        forced_flc(
            OBS, RA, DEC + 0.2, length_arcsec=1, position_angle_deg=0, http=replay()
        )

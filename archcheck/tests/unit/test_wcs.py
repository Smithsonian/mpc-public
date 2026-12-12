"""The science pixels of a TESS full-frame image have curved edges on the sky."""

import pytest
from astropy.io import fits
from astropy.wcs import WCS, NoConvergence
from conftest import CASSETTES

from archcheck.footprint import (
    ImageProjectionError,
    angular_separation_deg,
    contains,
    edge_distance_deg,
    image_footprint,
    image_pixel,
)
from archcheck.models import Footprint

BOUNDS = (43.5, 2091.5, -0.5, 2047.5)
JUNO = (162.59719, 0.24919)


@pytest.fixture
def header():
    with (CASSETTES / "mast_tess" / "juno.fits.header").open("rb") as f:
        fits.Header.fromfile(f)  # primary header
        return fits.Header.fromfile(f)


def test_sip_position_and_stored_result(header):
    fp = image_footprint(header, BOUNDS)
    assert fp.kind == "image" and fp.pixel_bounds == BOUNDS
    cards = fits.Header.fromstring(fp.wcs_header)
    assert cards["A_2_0"] == header["A_2_0"]
    assert not {"DATE-OBS", "CTYPE1P", "TELESCOP", "CHECKSUM"}.intersection(cards)
    restored = Footprint.model_validate_json(fp.model_dump_json())
    assert fp == restored
    # Omitting the distortion puts this object four rows away.
    assert image_pixel(restored, *JUNO) == pytest.approx(
        (1017.1159624, 1462.8891242), abs=1e-6
    )
    assert contains(restored, *JUNO, 0.0)[0]


def test_science_edges_exclude_virtual_columns_and_smear_rows(header):
    fp = image_footprint(header, BOUNDS)
    wcs = WCS(header, fix=False)
    for x, y in [(43.5, 1024), (2091.5, 1024), (800, -0.5), (800, 2047.5)]:
        ra, dec = wcs.all_pix2world([[x, y]], 0)[0]
        assert contains(fp, ra, dec, 0.0) == (True, 0.0)
    for x, y in [(30, 1024), (2099, 1024), (800, -1.5), (800, 2059)]:
        ra, dec = wcs.all_pix2world([[x, y]], 0)[0]
        assert not contains(fp, ra, dec, 10 / 3600)[0]


def test_margin_uses_local_scale_and_distance_to_corner(header):
    fp = image_footprint(header, BOUNDS)
    wcs = WCS(header, fix=False)
    near, far, corner, outside = wcs.all_pix2world(
        [[43.25, 1024], [43.0, 1024], [43.5, -0.5], [43.1, -0.9]], 0
    )
    assert edge_distance_deg(fp, *near) * 3600 == pytest.approx(-5.25, abs=0.01)
    assert contains(fp, *near, 10 / 3600)[0]
    assert not contains(fp, *far, 10 / 3600)[0]
    # The point is within 10 arcsec of both extended sides, but the
    # nearest actual point on the chip is the corner, more than 10 arcsec away.
    assert edge_distance_deg(fp, *outside) == pytest.approx(
        -angular_separation_deg(*outside, *corner), abs=1e-9
    )
    assert not contains(fp, *outside, 10 / 3600)[0]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("CTYPE1", "RA---TAN"),
        ("CRPIX1", None),
        ("CD1_1", None),
        ("CRVAL1", "NaN"),
        ("WCSAXES", 3),
        ("RADESYS", "FK5"),
        ("A_ORDER", None),
        ("A_2_0", 1.0),
    ],
)
def test_unusable_mapping_fails_when_the_row_is_read(header, key, value):
    if value is None:
        del header[key]
    else:
        header[key] = value
    with pytest.raises(ValueError):
        image_footprint(header, BOUNDS)


def test_bad_bounds_or_stored_header(header):
    with pytest.raises(ValueError, match="bounds"):
        image_footprint(header, (0.0, 2136.0, 0.0, 2047.5))
    fields = image_footprint(header, BOUNDS).model_dump()
    with pytest.raises(ValueError, match="bounds"):
        Footprint.model_validate({**fields, "pixel_bounds": (0, 0, 0, 1)})
    with pytest.raises(ValueError):
        Footprint.model_validate({**fields, "wcs_header": ""})


def test_failed_inverse_is_an_error_not_a_miss(header, monkeypatch):
    fp = image_footprint(header, BOUNDS)
    assert not contains(fp, 340.0, 0.0, 0.0)[0]

    def fail(*args, **kwargs):
        raise NoConvergence("bad inverse")

    monkeypatch.setattr(WCS, "all_world2pix", fail)
    with pytest.raises(ImageProjectionError):
        contains(fp, *JUNO, 0.0)

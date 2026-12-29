"""The DECam (W84) image measurement, with data recorded from NOIRLab.

The recorded data (tests/imaging/data/decam, 28 December 2026) are the
InstCal product search and every extension's header for exposure 307212
(c4d_140428_080931), and 170 x 170 pixel cut-outs of its image, weight map
and mask on CCD N5 (extension 35). The cut-outs keep the real pixels; only
CRPIX and NAXIS change. They hold a star and a blank position 60 pixels
away.
"""

import io
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from astropy.io import fits
from conftest import FakeResponse

from archcheck.adapters.base import ArchiveAPIError, HttpClient
from archcheck.imaging import decam

DATA = Path(__file__).parent / "data" / "decam"
RAW = "c4d_140428_080931_ori"
MID = "2014-04-28T08:08:12.434684"
STAR = (228.37015, -27.180096)
BLANK = (228.375092, -27.184483)
FIELD_CENTRE = (227.99166666666665, -27.12361111111111)  # in a gap between CCDs
FILES = {
    "a27d8d736661f06cca1ada17cac90ccf": "cut_image_307212_n5.fits.fz",
    "8bd26056f59268f5fed7cfdd3061ac0b": "cut_wtmap_307212_n5.fits.fz",
    "9de23492d06a293cb7c882f260149f1f": "cut_dqmask_307212_n5.fits.fz",
}


KINDS = {
    "i": FILES["a27d8d736661f06cca1ada17cac90ccf"],
    "w": FILES["8bd26056f59268f5fed7cfdd3061ac0b"],
    "d": FILES["9de23492d06a293cb7c882f260149f1f"],
}


class Archive:
    """Answers like the NOIRLab archive and Data Lab, from the recorded data.

    cutouts is what Data Lab's cut-out service does: "ok" answers with the
    recorded cut-outs, an int is an HTTP status, "html" an error page.
    """

    def __init__(self, find: Any = None, cutouts: str | int = 500) -> None:
        self.find = find
        self.cutouts = cutouts
        self.requests: list[dict[str, Any]] = []

    def __call__(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append({"method": method, "url": url, **kwargs})
        if url.startswith(decam.CUTOUT_URL + "?"):
            assert kwargs.get("params") is None and "%2C" not in url
            params = dict(q.split("=", 1) for q in url.split("?", 1)[1].split("&"))
            params["extn"] = int(params["extn"])
            assert params["extn"] == 35 and params["col"] == ""
            kind = params["siaRef"].split("_")[3][2]
            assert params["siaRef"] == f"c4d_140428_080931_oo{kind}_VR_v1.fits.fz"
            if self.cutouts == "ok":
                return FakeResponse(200, (DATA / KINDS[kind]).read_bytes())
            if self.cutouts == "html":
                return FakeResponse(200, b"<html>Internal Server Error</html>")
            return FakeResponse(int(self.cutouts), raw_text="<html>error</html>")
        path = url.removeprefix(decam.BASE_URL)
        if path == "/api/adv_search/find/":
            rows = self.find
            if rows is None:
                rows = json.loads((DATA / "find_products_307212.json").read_text())
            return FakeResponse(200, rows)
        if path.startswith("/api/header/"):
            return FakeResponse(
                200, json.loads((DATA / "headers_307212.json").read_text())
            )
        if path.startswith("/api/retrieve/"):
            md5 = path.split("/")[3]
            assert kwargs["params"] == {"hdus": 35}
            return FakeResponse(200, (DATA / FILES[md5]).read_bytes())
        raise AssertionError(f"unexpected request {url}")


def client(archive: Archive) -> HttpClient:
    return HttpClient(
        rate_limit_per_s=1000.0,
        transport=archive,
        sleep=lambda s: None,
        allowed_hosts=frozenset({decam.HOST}),
    )


def cutout_client(archive: Archive) -> HttpClient:
    return HttpClient(
        rate_limit_per_s=1000.0,
        transport=archive,
        sleep=lambda s: None,
        allowed_hosts=frozenset({decam.CUTOUT_HOST}),
        max_retries=0,
        max_timeout_retries=0,
    )


def measure(products, ra, dec, archive, **kwargs):
    return decam.measure_instcal(
        products,
        ra,
        dec,
        http=client(archive),
        cutout_http=cutout_client(archive),
        **kwargs,
    )


@pytest.fixture(scope="module")
def products():
    return decam.find_products(RAW, MID, http=client(Archive()))


@pytest.fixture(scope="module")
def headers():
    return json.loads((DATA / "headers_307212.json").read_text())


def test_products_are_found_by_name_and_mid_time(products):
    assert products.stem == "c4d_140428_080931"
    assert products.version == "v1" and products.band == "VR"
    assert products.image == "a27d8d736661f06cca1ada17cac90ccf"
    assert products.wtmap == "8bd26056f59268f5fed7cfdd3061ac0b"
    assert products.dqmask == "9de23492d06a293cb7c882f260149f1f"


def _rows(names: list[tuple[str, str]]) -> list[dict[str, Any]]:
    head = json.loads((DATA / "find_products_307212.json").read_text())[0]
    kinds = {"i": "image", "w": "wtmap", "d": "dqmask"}
    return [head] + [
        {
            "archive_filename": f"/net/archive/pipe/x/{name}",
            "md5sum": md5,
            "prod_type": kinds[name.split("_")[3][2]],
        }
        for name, md5 in names
    ]


def test_the_newest_complete_version_is_used():
    rows = _rows(
        [
            ("c4d_140428_080931_ooi_VR_v1.fits.fz", "1" * 32),
            ("c4d_140428_080931_oow_VR_v1.fits.fz", "2" * 32),
            ("c4d_140428_080931_ood_VR_v1.fits.fz", "3" * 32),
            ("c4d_140428_080931_ooi_VR_v2.fits.fz", "4" * 32),
            ("c4d_140428_080931_oow_VR_v2.fits.fz", "5" * 32),
            ("c4d_140428_080931_ood_VR_v2.fits.fz", "6" * 32),
            # Another exposure with a mid-time in the same window.
            ("c4d_140428_081042_ooi_VR_v3.fits.fz", "7" * 32),
        ]
    )
    p = decam.find_products(RAW, MID, http=client(Archive(rows)))
    assert (p.version, p.image, p.wtmap, p.dqmask) == (
        "v2",
        "4" * 32,
        "5" * 32,
        "6" * 32,
    )


def test_a_newest_version_without_its_mask_is_refused():
    rows = _rows(
        [
            ("c4d_140428_080931_ooi_VR_v1.fits.fz", "1" * 32),
            ("c4d_140428_080931_oow_VR_v1.fits.fz", "2" * 32),
            ("c4d_140428_080931_ood_VR_v1.fits.fz", "3" * 32),
            ("c4d_140428_080931_ooi_VR_v2.fits.fz", "4" * 32),
            ("c4d_140428_080931_oow_VR_v2.fits.fz", "5" * 32),
        ]
    )
    with pytest.raises(ArchiveAPIError, match="lacks"):
        decam.find_products(RAW, MID, http=client(Archive(rows)))


def test_no_products_and_bad_names_are_refused():
    with pytest.raises(ArchiveAPIError, match="no InstCal"):
        decam.find_products(RAW, MID, http=client(Archive(_rows([]))))
    with pytest.raises(ValueError, match="non-empty"):
        decam.find_products("", MID, http=client(Archive()))


def _three(stem, label, start=1):
    return [
        (f"{stem}_oo{k}_VR_{label}.fits.fz", str(start + i) * 32)
        for i, k in enumerate("iwd")
    ]


def test_a_fallback_name_is_matched_by_time_alone():
    # SSOIS names a 2013 exposure dec<number>; the archive names its products
    # c4d_..., so the name cannot be matched, only the mid-time.
    rows = _rows(_three("c4d_130911_062753", "v1"))
    p = decam.find_products("dec104376", MID, http=client(Archive(rows)))
    assert (p.stem, p.version, p.image) == ("c4d_130911_062753", "v1", "1" * 32)


def test_a_fallback_name_with_two_exposures_in_the_window_is_refused():
    rows = _rows(
        _three("c4d_130911_062753", "v1") + _three("c4d_130911_062900", "v1", 4)
    )
    with pytest.raises(ArchiveAPIError, match="several exposures"):
        decam.find_products("dec104376", MID, http=client(Archive(rows)))


@pytest.mark.parametrize(
    ("labels", "chosen"),
    [
        (["d1", "v1", "ls9"], "v1"),  # the Community Pipeline first
        (["v1", "v3", "v2"], "v3"),  # its newest numbered version
        (["vx", "d1"], "vx"),  # its unnumbered run before other pipelines
        (["ls9", "d1"], "d1"),  # otherwise other pipelines, by name
    ],
)
def test_the_preferred_processing_is_used(labels, chosen):
    rows: list[tuple[str, str]] = []
    for n, label in enumerate(labels):
        rows += _three("c4d_140428_080931", label, 3 * n + 1)
    p = decam.find_products(RAW, MID, http=client(Archive(_rows(rows))))
    assert p.version == chosen
    assert decam._filename(p, "i") == f"c4d_140428_080931_ooi_VR_{chosen}.fits.fz"


def test_version_rank_orders_processings():
    labels = ["ls9", "v1", "vx", "d1", "v10", "v2"]
    assert sorted(labels, key=decam.version_rank) == [
        "v10",
        "v2",
        "v1",
        "vx",
        "d1",
        "ls9",
    ]


def test_a_full_answer_is_refused():
    head = json.loads((DATA / "find_products_307212.json").read_text())[0]
    rows = [head] + [{"archive_filename": "x", "md5sum": "0" * 32}] * 500
    with pytest.raises(ArchiveAPIError, match="row limit"):
        decam.find_products(RAW, MID, http=client(Archive(rows)))


def test_the_ccd_is_found_from_the_headers(headers):
    index, x, y = decam.locate(headers, *STAR)
    assert index == 35 and headers[35]["EXTNAME"] == "N5"
    assert x == pytest.approx(659.8, abs=0.5) and y == pytest.approx(2401.1, abs=0.5)
    assert decam.locate(headers, *FIELD_CENTRE) is None


@pytest.fixture(scope="module")
def star(products, headers):
    archive = Archive()
    m = measure(products, *STAR, archive, headers=headers, use_cutouts=False)
    # Three extensions, and no header request: the headers were given.
    assert [r["url"].split("/")[5] for r in archive.requests] == list(FILES)
    assert m.pixels_from == "archive" and m.cutout_error is None
    return m


def test_a_star_is_measured(star):
    assert star.status == "measured" and star.ccd == "N5" and star.hdu == 35
    assert star.band == "VR" and star.exptime_s == 40.0
    assert star.forced.snr > 500
    assert star.free_offset_arcsec < 0.1
    assert star.core_masked_fraction == 0.0
    assert star.shape.found and star.shape.elongation < 1.2
    assert star.scale == pytest.approx(10 ** (-0.4 * (star.magzero - 25)))
    assert not star.at_edge


def test_a_blank_position_is_consistent_with_noise(products, headers):
    m = measure(products, *BLANK, Archive(cutouts="ok"), headers=headers)
    assert m.pixels_from == "cutout"
    assert m.status == "measured"
    assert abs(m.forced.snr) < 5
    assert m.forced.chi2_dof < 3
    # The nearby star is left out of the fit.
    assert m.neighbour_masked_fraction > 0


def test_headers_are_fetched_when_not_given(products):
    archive = Archive()
    m = measure(products, *STAR, archive, use_cutouts=False)
    assert m.status == "measured"
    assert archive.requests[0]["params"] == {"format": "json"}
    assert len(archive.requests) == 4


def test_a_position_off_every_ccd_fetches_no_pixels(products, headers):
    archive = Archive()
    m = measure(products, *FIELD_CENTRE, archive, headers=headers)
    assert m.status == "off_ccd" and m.forced is None
    assert archive.requests == []


def test_the_psf_has_unit_total():
    psf = decam.gaussian_psf((61, 61), 30.3, 29.8, 5.0)
    assert psf.sum() == pytest.approx(1.0, abs=1e-6)
    y, x = np.unravel_index(np.argmax(psf), psf.shape)
    assert (x, y) == (30, 30)


def test_the_forced_flux_and_its_error_are_right():
    # Simulated stamps: a Gaussian source of known flux on a known background
    # with Gaussian noise. The pulls must have mean 0 and spread 1.
    rng = np.random.default_rng(20261228)
    shape, fwhm, sigma, flux = (49, 49), 5.0, 10.0, 2000.0
    psf = decam.gaussian_psf(shape, 24.2, 23.7, fwhm)
    weight = np.full(shape, 1 / sigma**2)
    pulls = []
    for _ in range(400):
        data = flux * psf + 400.0 + rng.normal(0, sigma, shape)
        fit = decam.fit_fixed(data, weight, psf)
        pulls.append((fit.flux - flux) / fit.flux_error)
    assert abs(np.mean(pulls)) < 0.15
    assert np.std(pulls) == pytest.approx(1.0, abs=0.1)


def test_too_few_usable_pixels_give_no_fit():
    psf = decam.gaussian_psf((21, 21), 10, 10, 4.0)
    weight = np.zeros((21, 21))
    weight[0, :5] = 1.0
    assert decam.fit_fixed(np.ones((21, 21)), weight, psf) is None


def test_a_bright_neighbour_does_not_bias_a_blank_position():
    rng = np.random.default_rng(1)
    shape, fwhm, sigma = (61, 61), 5.0, 10.0
    neighbour = 3e5 * decam.gaussian_psf(shape, 52.0, 30.0, fwhm)
    pulls_with, pulls_without = [], []
    for _ in range(200):
        noise = rng.normal(0, sigma, shape) + 400.0
        data = noise + neighbour
        weight = np.full(shape, 1 / sigma**2)
        psf = decam.gaussian_psf(shape, 30.0, 30.0, fwhm)
        cleaned, fraction = decam._mask_neighbours(data, weight, 30.0, 30.0, fwhm)
        assert fraction > 0
        pulls_with.append(decam.fit_fixed(data, cleaned, psf).snr)
        pulls_without.append(decam.fit_fixed(data, weight, psf).snr)
    assert abs(np.mean(pulls_with)) < 0.3
    assert np.mean(pulls_without) < -1  # the reason for the mask


def _measured(star, stem, band, mjd, flux, error, magzero):
    forced = star.forced.model_copy(update={"flux": flux, "flux_error": error})
    return star.model_copy(
        update={
            "stem": stem,
            "band": band,
            "mjd_obs": mjd,
            "magzero": magzero,
            "scale": 10 ** (-0.4 * (magzero - 25)),
            "forced": forced,
        }
    )


def test_a_difference_is_on_one_flux_scale(star):
    # The same star, 1 magnitude fainter in counts because of a smaller zero
    # point, cancels once both are on the magnitude-25 scale.
    a = _measured(star, "c4d_a", "r", 57000.0, 1000.0, 10.0, 30.0)
    b = _measured(star, "c4d_b", "r", 57000.5, 1000.0 / 10**0.4, 10.0, 29.0)
    d = decam.difference_instcal(a, b)
    assert d.flux == pytest.approx(0.0, abs=1e-9)
    assert d.days == pytest.approx(0.5) and d.same_band
    assert d.flux_error == pytest.approx(math.hypot(10.0 * a.scale, 10.0 * b.scale))
    c = _measured(star, "c4d_c", "g", 57001.0, 1000.0, 10.0, 30.0)
    assert not decam.difference_instcal(a, c).same_band


def test_a_difference_needs_two_measured_exposures(star):
    off = decam.DecamMeasurement(stem="c4d_x", status="off_ccd", band="VR")
    assert decam.difference_instcal(star, off) is None
    with pytest.raises(ValueError, match="another exposure"):
        decam.difference_instcal(star, star)


def test_references_are_filtered_and_sorted():
    head = json.loads((DATA / "find_products_307212.json").read_text())[0]
    mid = 57000.0

    def row(name, md5, days, ra=10.0, dec=-20.0):
        return {
            "archive_filename": f"/net/archive/pipe/x/{name}",
            "md5sum": md5,
            "dateobs_center": decam._iso(mid + days),
            "ra_center": ra,
            "dec_center": dec,
        }

    earlier = [head, row("c4d_141001_010101_ooi_r_v1.fits.fz", "a" * 32, -3.0)]
    later = [
        head,
        row("c4d_141005_010101_ooi_r_v1.fits.fz", "b" * 32, 1.0),
        row("c4d_141005_010101_ooi_r_v2.fits.fz", "c" * 32, 1.0),
        row("c4d_141006_010101_ooi_g_v1.fits.fz", "d" * 32, 2.0),  # other filter
        row("c4d_141007_010101_ooi_r_v1.fits.fz", "e" * 32, 2.5, ra=12.0),  # far
        row("c4d_141007_020202_oow_r_v1.fits.fz", "f" * 32, 2.5),  # weight map
    ]
    answers = iter([earlier, later])

    class Seq(Archive):
        def __call__(self, method, url, **kwargs):
            self.requests.append({"url": url, **kwargs})
            return FakeResponse(200, next(answers))

    archive = Seq()
    refs = decam.find_references(
        10.0,
        -20.0,
        mid,
        band="r",
        min_gap_days=0.1,
        max_gap_days=5.0,
        http=client(archive),
    )
    assert [(r.stem, r.version, r.md5) for r in refs] == [
        ("c4d_141005_010101", "v2", "c" * 32),
        ("c4d_141001_010101", "v1", "a" * 32),
    ]
    search = archive.requests[0]["json"]["search"]
    assert ["prod_type", "image"] in search and ["proc_type", "instcal"] in search


def test_a_cut_off_reference_search_is_split_in_time(monkeypatch):
    head = json.loads((DATA / "find_products_307212.json").read_text())[0]
    mid = 57000.0
    monkeypatch.setattr(decam, "MAX_REFERENCE_ROWS", 3)
    # Six images 1.5 to 4 days after mid; a search may return at most 2.
    images = [
        {
            "archive_filename": f"/x/c4d_14100{n}_010101_ooi_r_v1.fits.fz",
            "md5sum": str(n) * 32,
            "dateobs_center": decam._iso(mid + 1.5 + n / 2),
            "ra_center": 10.0,
            "dec_center": -20.0,
        }
        for n in range(6)
    ]
    spans = []

    class Busy(Archive):
        def __call__(self, method, url, **kwargs):
            self.requests.append({"url": url, **kwargs})
            lo, hi = next(
                t[1:] for t in kwargs["json"]["search"] if t[0] == "dateobs_center"
            )
            lo_mjd = decam.Time(lo.removesuffix("Z"), scale="utc").mjd
            hi_mjd = decam.Time(hi.removesuffix("Z"), scale="utc").mjd
            spans.append(hi_mjd - lo_mjd)
            inside = [
                r
                for r in images
                if lo_mjd
                <= decam.Time(r["dateobs_center"].removesuffix("Z"), scale="utc").mjd
                <= hi_mjd
            ]
            return FakeResponse(200, [head, *inside])

    refs = decam.find_references(
        10.0,
        -20.0,
        mid,
        band="r",
        min_gap_days=1.0,
        max_gap_days=5.0,
        http=client(Busy()),
    )
    assert sorted(r.md5 for r in refs) == sorted(str(n) * 32 for n in range(6))
    assert min(spans) < 4.0  # the later window was split


def test_a_busy_hour_is_still_refused(monkeypatch):
    monkeypatch.setattr(decam, "MAX_REFERENCE_ROWS", 1)
    head = json.loads((DATA / "find_products_307212.json").read_text())[0]
    full = [head, {"archive_filename": "/x/y", "md5sum": "0" * 32}]

    class Full(Archive):
        def __call__(self, method, url, **kwargs):
            self.requests.append({"url": url, **kwargs})
            return FakeResponse(200, full)

    with pytest.raises(decam.SearchTruncated):
        decam.find_references(
            10.0,
            -20.0,
            57000.0,
            band="r",
            min_gap_days=0.01,
            max_gap_days=0.03,
            http=client(Full()),
        )


def test_reference_gaps_must_make_sense():
    with pytest.raises(ValueError):
        decam.find_references(
            10.0, -20.0, 57000.0, band="r", min_gap_days=1.0, max_gap_days=0.5
        )


@pytest.mark.parametrize(
    "pos", [(math.nan, 0.0), (10.0, math.inf), (360.0, 0.0), (10.0, 91.0)]
)
def test_a_bad_position_is_refused_not_reported_off_ccd(products, headers, pos):
    with pytest.raises(ValueError):
        measure(products, *pos, Archive(), headers=headers)


def test_a_cut_out_gives_the_same_measurement_as_the_whole_ccd(products, headers, star):
    archive = Archive(cutouts="ok")
    m = measure(products, *STAR, archive, headers=headers)
    assert m.pixels_from == "cutout" and m.cutout_error is None
    # Only the three cut-outs: nothing from the archive.
    urls = [r["url"] for r in archive.requests]
    assert len(urls) == 3 and all(u.startswith(decam.CUTOUT_URL + "?") for u in urls)
    size = float(urls[0].split("SIZE=")[1].split(",")[0])
    half = m.stamp_half_px + decam.CUTOUT_MARGIN_PX
    assert size == pytest.approx(2 * half * decam.PIXEL_SCALE_ARCSEC / 3600, abs=1e-6)
    assert m.forced == star.forced and m.free == star.free
    assert (m.x, m.y, m.ccd) == (star.x, star.y, star.ccd)


@pytest.mark.parametrize("failure", [500, 404, "html"])
def test_a_failed_cut_out_falls_back_to_the_archive(products, headers, star, failure):
    archive = Archive(cutouts=failure)
    m = measure(products, *STAR, archive, headers=headers)
    assert m.pixels_from == "archive" and m.cutout_error
    urls = [r["url"].split("?")[0] for r in archive.requests]
    # One try at the first cut-out, then the archive's three extensions.
    assert urls[0] == decam.CUTOUT_URL and urls.count(decam.CUTOUT_URL) == 1
    assert len(urls) == 4
    assert m.forced == star.forced


def test_a_cut_out_from_another_ccd_is_refused(products, headers, monkeypatch):
    real = decam._hdu

    def renamed(raw, what):
        hdu = real(raw, what)
        if "cut-out" in what:
            hdu.header["EXTNAME"] = "N4"
        return hdu

    monkeypatch.setattr(decam, "_hdu", renamed)
    m = measure(products, *STAR, Archive(cutouts="ok"), headers=headers)
    assert m.pixels_from == "archive" and "not N5" in m.cutout_error


def test_the_cut_out_request_keeps_its_commas():
    url = decam._cutout_url(
        "c4d_161107_043618_ood_z_v1.fits.fz", 22, 16.41, 4.44, 0.0041
    )
    assert url.endswith("&POS=16.4100000,4.4400000&SIZE=0.004100,0.004100")
    with pytest.raises(ValueError):
        decam._cutout_url("c4d_161107_043618_ood_z_v1.fits.fz&extn=S12", 22, 1, 2, 0.01)


def test_the_cut_out_client_tries_once_and_refuses_a_whole_ccd():
    # A whole CCD (34 MB) is refused (test_http checks the limit itself),
    # and any failure falls back at once (the tests above).
    c = decam._cutout_client(None)
    assert c.allowed_hosts == frozenset({decam.CUTOUT_HOST})
    assert c.max_retries == 0 and c.max_timeout_retries == 0
    assert 1024 * 1024 <= c.max_body_bytes <= 8 * 1024 * 1024


# The header-free path: the CCD from the packaged layout, confirmed by the
# cut-out's own header.

POINTING = (228.0, -27.12)  # stands in for the archive's ra/dec_center


@pytest.fixture
def layout(headers, monkeypatch):
    built = {
        "absent_ccdnums_from": [["140101", [2, 61]], ["170201", [61]]],
        "ccds": decam.build_layout(headers, *POINTING),
    }
    monkeypatch.setattr(decam, "decam_layout", lambda: built)
    return built


@pytest.fixture
def pointed(products):
    return products.model_copy(
        update={"ra_center": POINTING[0], "dec_center": POINTING[1]}
    )


class DataLab(Archive):
    """Cut-outs as Data Lab gives them: the exposure's keys in the CCD header,
    and for a wrong extension a cut-out of that other CCD."""

    def __init__(self, ccd_of=lambda extn: extn + 1, **kwargs: Any) -> None:
        super().__init__(cutouts="ok", **kwargs)
        self.ccd_of = ccd_of

    def __call__(self, method, url, **kwargs):
        if not url.startswith(decam.CUTOUT_URL + "?"):
            return super().__call__(method, url, **kwargs)
        self.requests.append({"url": url})
        q = dict(x.split("=", 1) for x in url.split("?", 1)[1].split("&"))
        kind = q["siaRef"].split("_")[3][2]
        hdul = fits.open(DATA / KINDS[kind])
        hdu = hdul[1]
        cards = json.loads((DATA / "headers_307212.json").read_text())
        for key in ("MAGZERO", "EXPTIME", "MJD-OBS"):
            hdu.header[key] = cards[0].get(key, cards[35].get(key))
        ccdnum = self.ccd_of(int(q["extn"]))
        hdu.header["CCDNUM"] = ccdnum
        if ccdnum != 36:
            hdu.header["EXTNAME"] = f"X{ccdnum}"
        buf = io.BytesIO()
        fits.HDUList([fits.PrimaryHDU(), fits.ImageHDU(hdu.data, hdu.header)]).writeto(
            buf
        )
        return FakeResponse(200, buf.getvalue())


def test_the_layout_predicts_the_ccd(headers, layout):
    assert decam.predict_ccd(*POINTING, *STAR, layout=layout) == ("N5", 36)
    # The field centre is in a gap: no prediction, the headers decide.
    assert decam.predict_ccd(*POINTING, *FIELD_CENTRE, layout=layout) is None


def test_a_position_near_a_ccd_edge_gets_no_prediction(headers, layout):
    outline = np.array(layout["ccds"]["N5"]["outline_deg"])
    # A point 5 arcsec inside the CCD's first edge.
    edge = (outline[0] + outline[1]) / 2
    inward = outline.mean(axis=0) - edge
    inward /= np.hypot(*inward)
    xi, eta = edge + inward * 5 / 3600
    ra, dec = _from_tangent(*POINTING, xi, eta)
    assert decam.predict_ccd(*POINTING, ra, dec, layout=layout) is None
    assert decam.predict_ccd(*POINTING, ra, dec, margin_arcsec=2, layout=layout) == (
        "N5",
        36,
    )


def _from_tangent(ra0, dec0, xi, eta):
    """The inverse of decam.tangent_plane (degrees)."""
    ra0, dec0, xi, eta = (math.radians(v) for v in (ra0, dec0, xi, eta))
    d = math.cos(dec0) - eta * math.sin(dec0)
    ra = ra0 + math.atan2(xi, d)
    dec = math.atan2(math.sin(dec0) + eta * math.cos(dec0), math.hypot(xi, d))
    return math.degrees(ra) % 360, math.degrees(dec)


def test_the_tangent_plane_round_trip():
    xi, eta = decam.tangent_plane(*POINTING, *STAR)
    ra, dec = _from_tangent(*POINTING, float(xi), float(eta))
    assert (ra, dec) == pytest.approx(STAR, abs=1e-10)


def test_without_headers_the_layout_cut_outs_give_the_same_measurement(
    pointed, layout, star
):
    archive = DataLab()
    m = measure(pointed, *STAR, archive)
    assert m.ccd_from == "layout" and m.pixels_from == "cutout"
    assert m.layout_note == "" and (m.x, m.y) == (None, None)
    # Three cut-outs and nothing else: no header answer.
    urls = [r["url"] for r in archive.requests]
    assert len(urls) == 3 and all(u.startswith(decam.CUTOUT_URL) for u in urls)
    assert "extn=35&" in urls[0] and "_ood_" in urls[0]
    assert m.ccd == "N5" and m.forced == star.forced and m.free == star.free


def test_a_wrong_extension_guess_is_corrected_from_the_ccd_number(
    pointed, layout, star
):
    # As if S30 were present in 2014: the guess is one too high.
    layout["absent_ccdnums_from"] = [["000000", [61]]]
    archive = DataLab(ccd_of=lambda extn: {36: 37, 35: 36}[extn])
    m = measure(pointed, *STAR, archive)
    urls = [r["url"] for r in archive.requests]
    assert ["extn=36&" in urls[0], "extn=35&" in urls[1]] == [True, True]
    assert m.ccd_from == "layout" and m.forced == star.forced


def test_the_headers_decide_when_the_layout_cannot(pointed, layout, products):
    # In a gap: the header answer is fetched, and says off the CCD.
    archive = DataLab()
    m = measure(pointed, *FIELD_CENTRE, archive)
    assert m.status == "off_ccd" and m.ccd_from == "headers"
    assert "gap" in m.layout_note
    assert [r["url"].split("/")[4] for r in archive.requests] == ["header"]
    # Without the archive's pointing, the layout is not used either.
    m = measure(products, *STAR, DataLab())
    assert m.ccd_from == "headers" and m.layout_note == "no pointing"


def test_a_cut_out_lacking_the_exposure_keys_falls_back_to_the_headers(
    pointed, layout, star
):
    archive = Archive(cutouts="ok")  # the recorded cut-outs lack MAGZERO etc.
    m = measure(pointed, *STAR, archive)
    assert m.ccd_from == "headers" and "lacks" in m.layout_note
    assert m.forced == star.forced


def test_a_layout_that_points_at_another_ccd_falls_back(pointed, layout, star):
    archive = DataLab(ccd_of=lambda extn: 20)  # always some other CCD
    m = measure(pointed, *STAR, archive)
    assert m.ccd_from == "headers" and m.layout_note
    assert m.forced == star.forced


def test_the_extension_guess_follows_the_file_date(layout):
    # N5 is CCDNUM 36: extension 35 while S30 (CCDNUM 2) is absent, 36 after.
    assert decam._guess_index(36, layout, "c4d_140428_080931") == 35
    assert decam._guess_index(36, layout, "c4d_180316_042039") == 36
    assert decam._guess_index(1, layout, "c4d_140428_080931") == 1


def test_a_ccd_absent_at_the_file_date_sends_it_to_the_headers(pointed, layout):
    # Pretend N5 (CCDNUM 36) were absent in 2014, as S30 was.
    layout["absent_ccdnums_from"] = [["140101", [2, 36, 61]]]
    archive = DataLab()
    m = measure(pointed, *STAR, archive)
    assert m.ccd_from == "headers" and "absent" in m.layout_note
    assert archive.requests[0]["url"].split("/")[4] == "header"


def test_an_image_without_magzero_is_measured_but_not_differenced(products, headers):
    # Some images (VR without a photometric calibration) have no MAGZERO.
    bare = [{k: v for k, v in h.items() if k != "MAGZERO"} for h in headers]
    m = measure(products, *STAR, Archive(), headers=bare, use_cutouts=False)
    assert m.status == "measured" and m.forced is not None and m.forced.snr > 50
    assert m.magzero is None and m.scale is None
    other = m.model_copy(update={"stem": "c4d_140429_080931"})
    assert decam.difference_instcal(m, other) is None

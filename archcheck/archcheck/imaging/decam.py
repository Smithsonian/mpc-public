"""Measure the signal at a reported position in one DECam (W84) image.

A Part B prototype for DECam, diagnostic only: nothing here changes a
verdict. It is for detections bright enough to be seen in a single
exposure; a measurement that needed stacked images is out of scope.

Data, from the NOIRLab Astro Data Archive (checked live on 2026-12-28):

* Each raw DECam exposure that Part A matches has "InstCal" products with
  the same mid-time: the calibrated image (``_ooi``), its weight map
  (``_oow``, inverse variance) and its data-quality mask (``_ood``, 0 =
  good). They are found by the exposure's mid-time. Part A's exposure name
  is ``c4d_YYMMDD_HHMMSS_ori`` from the archive, but a fallback source may
  name it otherwise (SSOIS: ``dec<number>``), so a name of another form is
  matched by time alone. One exposure may have several processings, told
  apart by the file name's last part: the Community Pipeline's ``v1``,
  ``v2`` ... (the newest is used), ``vx`` (an unnumbered Community Pipeline
  run, used when there is no numbered one), and others such as DES (``d1``)
  or the Legacy Surveys (``ls9``), used only when there is no Community
  Pipeline one. All three products must come from the same processing.
* ``/api/header/<md5>/?format=json`` gives every extension's header as
  JSON (about 150 kB, but slow: 15-100 s). Each CCD's TPV WCS in it is the
  same as in the CCD's own file. It is used to find the CCD that holds the
  position before any pixels are fetched.
* ``/api/retrieve/<md5>/?hdus=N`` gives one extension, about 5 MB for an
  image. The whole exposure (300 MB) is never fetched.

The measurement, at the reported position (x, y) on that CCD:

* A pixel-integrated circular Gaussian with the CCD's FWHM (header FWHM,
  in pixels) and a constant background are fitted by weighted least
  squares to a stamp of 4 FWHM around the position, with the weight map
  as weights and masked pixels left out. Other sources in the stamp
  (pixels well above a clipped background, away from the position) are
  left out too. The flux and its error are exact for that model; the
  error includes the background's.
* The same fit with the centre free within ``SEARCH_RADIUS_ARCSEC``, on a
  grid of ``SEARCH_STEP_PX``: where the strongest source near the position
  is, and how strong.
* The SEP shape of the source at the position (``measure_shape``).
* The flux on a common scale: ``flux * 10**(-0.4 * (MAGZERO - 25))``, so
  that one unit is magnitude 25. This assumes MAGZERO applies to the
  total counts in the image; step B1 of docs/decam-image-plan.md checks it.

``difference_instcal`` subtracts the same forced measurement in another
exposure of the same sky. Stars and galaxies cancel; an object that has
moved does not. As for TESS (docs/tess-validation.md, step B3), the
reference should be as close in time as the object's motion allows, and
in the same filter.
"""

from __future__ import annotations

import io
import json
import math
import re
import warnings
from functools import cache
from importlib import resources
from typing import Any, Literal

import numpy as np
from astropy.io import fits
from astropy.stats import sigma_clipped_stats
from astropy.time import Time
from astropy.wcs import WCS, FITSFixedWarning
from pydantic import BaseModel, ConfigDict

from archcheck.adapters.base import AdapterError, ArchiveAPIError, HttpClient
from archcheck.imaging.shape import SourceShape, measure_shape

BASE_URL = "https://astroarchive.noirlab.edu"
HOST = "astroarchive.noirlab.edu"
FIND_URL = BASE_URL + "/api/adv_search/find/"
PIXEL_SCALE_ARCSEC = 0.263
STAMP_HALF_FWHM = 4.0  # stamp half-size, in units of the FWHM
MIN_STAMP_HALF_PX = 12
SEARCH_RADIUS_ARCSEC = 1.0
SEARCH_STEP_PX = 0.25
CORE_RADIUS_FWHM = 1.0  # masked pixels this close to the position are reported
# Other sources: pixels this many errors above the background, this many
# FWHM beyond the search radius, are left out of the fit.
NEIGHBOUR_SIGMA = 4.0
NEIGHBOUR_RADIUS_FWHM = 1.5
# The field is within this radius of an exposure's centre (as for Part A).
FIELD_RADIUS_DEG = 1.1
MAX_REFERENCE_ROWS = 500
_STEM = re.compile(r"(c4d_\d{6}_\d{6})_o[or]i")
# A processing label: v1, v2 ... or vx (Community Pipeline), or another
# pipeline's, such as d1 (DES) or ls9 (Legacy Surveys).
_VERSION = r"(v\d+|vx|[a-z]+\d+)"
_PRODUCT = re.compile(
    rf"(c4d_\d{{6}}_\d{{6}})_oo([iwd])_([A-Za-z]+)_{_VERSION}\.fits\.fz"
)
_KINDS = {"i": "image", "w": "wtmap", "d": "dqmask"}
CUTOUT_HOST = "datalab.noirlab.edu"
CUTOUT_URL = f"https://{CUTOUT_HOST}/svc/cutout"
_FILE = re.compile(rf"c4d_\d{{6}}_\d{{6}}_oo[iwd]_[A-Za-z]+_{_VERSION}\.fits\.fz")
CUTOUT_MARGIN_PX = 8  # beyond the stamp, so a cut-out is clipped only by the CCD
_KEYWORD = re.compile(r"[A-Z0-9_-]{1,8}")


def version_rank(label: str) -> tuple[int, int, str]:
    """Sort key for processings: the preferred one sorts first.

    Numbered Community Pipeline versions (newest first), then its
    unnumbered ``vx``, then any other pipeline's.
    """
    m = re.fullmatch(r"v(\d+)", label)
    if m:
        return (0, -int(m[1]), "")
    return (1, 0, "") if label == "vx" else (2, 0, label)


def _client(http: HttpClient | None) -> HttpClient:
    return http or HttpClient(allowed_hosts=frozenset({HOST}), timeout_s=180.0)


def _cutout_client(http: HttpClient | None) -> HttpClient:
    # One try: on any failure the archive's whole CCD is used instead.
    return http or HttpClient(
        allowed_hosts=frozenset({CUTOUT_HOST}),
        timeout_s=60.0,
        max_download_s=120.0,
        max_retries=0,
        max_timeout_retries=0,
        rate_limit_per_s=4.0,
        # A cut-out is about 0.1 MB; a whole CCD (34 MB) means the request
        # was misread, and the archive's compressed CCD is faster.
        max_body_bytes=4 * 1024 * 1024,
    )


class InstcalProducts(BaseModel):
    """The three InstCal files of one exposure, by md5 (the archive's file ID)."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    stem: str
    version: str  # the processing label, such as "v1" (see version_rank)
    band: str
    image: str
    wtmap: str
    dqmask: str
    # The image's ra_center and dec_center at the archive: the pointing the
    # CCD layout is measured from.
    ra_center: float | None = None
    dec_center: float | None = None


class SearchTruncated(ArchiveAPIError):
    """An archive search answer reached the row limit, so it may be cut off."""


# A reference search that reaches the row limit is split in time, down to
# this span; a busier hour than that is an error.
MIN_SPLIT_DAYS = 1 / 24


def _find(
    http: HttpClient, search: list[Any], fields: list[str]
) -> list[dict[str, Any]]:
    """One archive search; refuse an answer that may be cut off."""
    body = {"outfields": fields, "search": search}
    rows = http.request_json(
        "POST",
        FIND_URL,
        params={"rectype": "file", "limit": MAX_REFERENCE_ROWS},
        json_body=body,
    )
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise ArchiveAPIError("NOIRLab search answer has an unexpected form")
    found = rows[1:]
    if len(found) >= MAX_REFERENCE_ROWS:
        raise SearchTruncated("NOIRLab search answer reached its row limit")
    if not all(isinstance(r, dict) for r in found):
        raise ArchiveAPIError("NOIRLab search answer has an unexpected row")
    return found


def _iso(mjd: float) -> str:
    return str(Time(mjd, format="mjd", scale="utc").isot) + "Z"


def find_products(
    exposure_id: str, mid_utc: str, *, http: HttpClient | None = None
) -> InstcalProducts:
    """The InstCal image, weight map and mask of a raw DECam exposure.

    exposure_id is Part A's; mid_utc its UTC mid-time. For an archive name
    (``c4d_YYMMDD_HHMMSS_ori``) only products of that name are used; for
    any other name (a fallback source's, such as SSOIS's ``dec<number>``)
    the products at that mid-time must all have one name. Raises
    ArchiveAPIError if the preferred processing lacks a product.
    """
    if not isinstance(exposure_id, str) or not exposure_id:
        raise ValueError("exposure_id must be a non-empty string")
    match = _STEM.fullmatch(exposure_id)
    want = match[1] if match else None
    mid = Time(mid_utc, scale="utc").mjd
    rows = _find(
        _client(http),
        [
            ["instrument", "decam"],
            ["proc_type", "instcal"],
            ["dateobs_center", _iso(mid - 2 / 86400), _iso(mid + 2 / 86400)],
        ],
        ["archive_filename", "md5sum", "prod_type", "ra_center", "dec_center"],
    )
    versions: dict[str, dict[str, tuple[str, str]]] = {}
    centres: dict[str, tuple[Any, Any]] = {}
    stems: set[str] = set()
    for row in rows:
        name = str(row.get("archive_filename", "")).rsplit("/", 1)[-1]
        m = _PRODUCT.fullmatch(name)
        if not m or (want is not None and m[1] != want):
            continue
        stems.add(m[1])
        md5 = row.get("md5sum")
        if not isinstance(md5, str) or not re.fullmatch(r"[0-9a-f]{32}", md5):
            raise ArchiveAPIError(f"bad md5sum for {name}")
        if row.get("prod_type") != _KINDS[m[2]]:
            raise ArchiveAPIError(f"{name} has prod_type {row.get('prod_type')!r}")
        versions.setdefault(m[4], {})[_KINDS[m[2]]] = (md5, m[3])
        if m[2] == "i":
            centres[m[4]] = (row.get("ra_center"), row.get("dec_center"))
    if not versions:
        raise ArchiveAPIError(f"no InstCal products for {exposure_id}")
    if len(stems) != 1:
        raise ArchiveAPIError(f"InstCal products of several exposures: {sorted(stems)}")
    stem = stems.pop()
    version = min(versions, key=version_rank)
    have = versions[version]
    if set(have) != set(_KINDS.values()):
        raise ArchiveAPIError(
            f"{stem} {version} lacks {sorted(set(_KINDS.values()) - set(have))}"
        )
    bands = {band for _, band in have.values()}
    if len(bands) != 1:
        raise ArchiveAPIError(f"{stem} products disagree on the filter")
    ra_c, dec_c = centres.get(version, (None, None))
    pointing = isinstance(ra_c, (int, float)) and isinstance(dec_c, (int, float))
    return InstcalProducts(
        stem=stem,
        version=version,
        band=bands.pop(),
        image=have["image"][0],
        wtmap=have["wtmap"][0],
        dqmask=have["dqmask"][0],
        ra_center=float(ra_c) if pointing else None,
        dec_center=float(dec_c) if pointing else None,
    )


def _header(card: dict[str, Any]) -> fits.Header:
    header = fits.Header()
    for key, value in card.items():
        if not _KEYWORD.fullmatch(key) or key in ("COMMENT", "HISTORY"):
            continue  # for example the archive's own "time_recorded"
        if isinstance(value, (list, dict)):
            continue
        if value is None:
            continue
        header[key] = value
    return header


def _wcs(header: fits.Header) -> WCS:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FITSFixedWarning)
        return WCS(header)


def read_headers(md5: str, *, http: HttpClient | None = None) -> list[dict[str, Any]]:
    """Every extension's header of one archive file, primary first."""
    if not re.fullmatch(r"[0-9a-f]{32}", md5):
        raise ValueError("md5 must be 32 hexadecimal digits")
    cards = _client(http).request_json(
        "GET", f"{BASE_URL}/api/header/{md5}/", params={"format": "json"}
    )
    if not isinstance(cards, list) or len(cards) < 2:
        raise ArchiveAPIError(f"header answer for {md5} has an unexpected form")
    if not all(isinstance(c, dict) for c in cards):
        raise ArchiveAPIError(f"header answer for {md5} has an unexpected entry")
    return cards


def _check_position(ra_deg: float, dec_deg: float) -> None:
    if not (math.isfinite(ra_deg) and math.isfinite(dec_deg)):
        raise ValueError("ra and dec must be finite")
    if not (0 <= ra_deg < 360 and -90 <= dec_deg <= 90):
        raise ValueError("ra or dec out of range")


def tangent_plane(
    ra0_deg: float, dec0_deg: float, ra_deg: Any, dec_deg: Any
) -> tuple[Any, Any]:
    """Gnomonic offsets (xi, eta), in degrees, of (ra, dec) from (ra0, dec0)."""
    ra0, dec0 = math.radians(ra0_deg), math.radians(dec0_deg)
    ra, dec = np.radians(ra_deg), np.radians(dec_deg)
    cos_c = np.sin(dec0) * np.sin(dec) + np.cos(dec0) * np.cos(dec) * np.cos(ra - ra0)
    xi = np.cos(dec) * np.sin(ra - ra0) / cos_c
    eta = (
        np.cos(dec0) * np.sin(dec) - np.sin(dec0) * np.cos(dec) * np.cos(ra - ra0)
    ) / cos_c
    return np.degrees(xi), np.degrees(eta)


def ccd_outline(header: fits.Header, points_per_side: int = 4) -> np.ndarray:
    """The CCD's edge on the sky, as (ra, dec) rows, from its own WCS.

    Several points per side follow the distortion, which bends the edges.
    """
    nx, ny = int(header["NAXIS1"]), int(header["NAXIS2"])
    t = np.linspace(0.0, 1.0, points_per_side, endpoint=False)
    lo_x, hi_x, lo_y, hi_y = -0.5, nx - 0.5, -0.5, ny - 0.5
    x = np.concatenate(
        [
            lo_x + t * (hi_x - lo_x),
            np.full_like(t, hi_x),
            hi_x - t * (hi_x - lo_x),
            np.full_like(t, lo_x),
        ]
    )
    y = np.concatenate(
        [
            np.full_like(t, lo_y),
            lo_y + t * (hi_y - lo_y),
            np.full_like(t, hi_y),
            hi_y - t * (hi_y - lo_y),
        ]
    )
    ra, dec = _wcs(header).pixel_to_world_values(x, y)
    return np.column_stack([ra, dec])


def build_layout(
    headers: list[dict[str, Any]], ra0_deg: float, dec0_deg: float
) -> dict[str, dict[str, Any]]:
    """Each CCD's outline as offsets (degrees) from the archive's ra/dec_center.

    headers are one exposure's header answer (read_headers); (ra0, dec0) is
    that exposure's ra_center and dec_center from the archive search, the
    same values find_products gives for any exposure.
    """
    layout = {}
    for card in headers[1:]:
        header = _header(card)
        name, ccdnum = header.get("EXTNAME"), header.get("CCDNUM")
        if not isinstance(name, str) or not isinstance(ccdnum, int):
            continue
        sky = ccd_outline(header)
        xi, eta = tangent_plane(ra0_deg, dec0_deg, sky[:, 0], sky[:, 1])
        layout[name] = {
            "ccdnum": ccdnum,
            "outline_deg": np.column_stack([xi, eta]).tolist(),
        }
    return layout


# MAGZERO is not among them: some images have none (for example VR images
# without a photometric calibration), and then only the difference with
# another exposure is lost.
_EXPOSURE_KEYS = ("FWHM", "EXPTIME", "MJD-OBS")
LAYOUT_MARGIN_ARCSEC = 20.0
FAST_HALF_PX = 40  # the stamp half-size a layout cut-out allows (FWHM up to 10 px)
MAX_INDEX_TRIES = 3


@cache
def decam_layout() -> dict[str, Any]:
    """The packaged CCD layout (see decam_layout.json's "source")."""
    text = (
        resources.files("archcheck.imaging").joinpath("decam_layout.json").read_text()
    )
    data: dict[str, Any] = json.loads(text)
    return data


def _inside(point: tuple[float, float], polygon: np.ndarray) -> bool:
    x, y = point
    xs, ys = polygon[:, 0], polygon[:, 1]
    x2, y2 = np.roll(xs, -1), np.roll(ys, -1)
    crosses = (ys > y) != (y2 > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        at = xs + (y - ys) * (x2 - xs) / (y2 - ys)
    return bool(np.count_nonzero(crosses & (x < at)) % 2)


def _edge_distance(point: tuple[float, float], polygon: np.ndarray) -> float:
    p = np.asarray(point)
    a, b = polygon, np.roll(polygon, -1, axis=0)
    ab = b - a
    t = np.clip(np.sum((p - a) * ab, axis=1) / np.sum(ab * ab, axis=1), 0.0, 1.0)
    return float(np.min(np.hypot(*(a + t[:, None] * ab - p).T)))


def predict_ccd(
    ra0_deg: float,
    dec0_deg: float,
    ra_deg: float,
    dec_deg: float,
    *,
    margin_arcsec: float = LAYOUT_MARGIN_ARCSEC,
    layout: dict[str, Any] | None = None,
) -> tuple[str, int] | None:
    """The CCD (name, CCDNUM) that should hold (ra, dec), from the layout.

    (ra0, dec0) is the exposure's ra_center and dec_center at the archive.
    None unless the position is inside one CCD by at least margin_arcsec:
    near an edge or in a gap the header answer must decide. This is only a
    prediction; a cut-out's own header confirms it.
    """
    _check_position(ra_deg, dec_deg)
    ccds = (layout or decam_layout())["ccds"]
    xi, eta = tangent_plane(ra0_deg, dec0_deg, ra_deg, dec_deg)
    point = (float(xi), float(eta))
    for name, ccd in ccds.items():
        outline = np.asarray(ccd["outline_deg"])
        if _inside(point, outline):
            if _edge_distance(point, outline) * 3600 < margin_arcsec:
                return None
            return name, int(ccd["ccdnum"])
    return None


def _absent(layout: dict[str, Any], stem: str) -> list[int]:
    """The CCDNUMs absent from InstCal files of the stem's date."""
    date = stem.split("_")[1]  # YYMMDD
    absent: list[int] = []
    for since, numbers in layout["absent_ccdnums_from"]:
        if date >= since:
            absent = numbers
    return absent


def _guess_index(ccdnum: int, layout: dict[str, Any], stem: str) -> int:
    """The extension number of a CCD, from the CCDs absent at the file's date.

    InstCal files list the CCDs present in CCDNUM order. Which are absent
    changes over the years (S30, CCDNUM 2, is absent before 2017 and present
    after); a wrong guess is corrected from the cut-out's own CCDNUM.
    """
    return ccdnum - sum(1 for n in _absent(layout, stem) if n < ccdnum)


def _layout_cutouts(
    http: HttpClient, products: InstcalProducts, ra_deg: float, dec_deg: float
) -> tuple[tuple[fits.ImageHDU, fits.ImageHDU, fits.ImageHDU, int] | None, str]:
    """Cut-outs of the CCD the layout predicts, without the header answer.

    Returns the three cut-outs and the extension, or None and the reason
    the header answer is needed instead. The CCD a cut-out comes from is
    read from its own header; a wrong extension number is corrected from
    the CCD number it names.
    """
    if products.ra_center is None or products.dec_center is None:
        return None, "no pointing"
    layout = decam_layout()
    predicted = predict_ccd(
        products.ra_center, products.dec_center, ra_deg, dec_deg, layout=layout
    )
    if predicted is None:
        return None, "near a CCD edge or in a gap"
    name, ccdnum = predicted
    if ccdnum in _absent(layout, products.stem):
        return None, f"{name} is absent from files of this date"
    index = _guess_index(ccdnum, layout, products.stem)
    size = 2 * (FAST_HALF_PX + CUTOUT_MARGIN_PX) * PIXEL_SCALE_ARCSEC / 3600
    for _ in range(MAX_INDEX_TRIES):
        if not 1 <= index <= 70:
            return None, f"extension {index} out of range"
        raw = http.request_bytes(
            _cutout_url(_filename(products, "d"), index, ra_deg, dec_deg, size)
        )
        if not raw.startswith(b"SIMPLE  ="):
            raise ArchiveAPIError(f"{products.stem}: a cut-out is not FITS")
        dqmask = _hdu(raw, f"{products.stem} cut-out d")
        got = dqmask.header.get("CCDNUM")
        if not isinstance(got, int):
            return None, "a cut-out without CCDNUM"
        if got == ccdnum:
            break
        index += ccdnum - got
    else:
        return None, f"no extension found for {name}"
    if dqmask.header.get("EXTNAME") != name:
        return None, f"extension {index} is {dqmask.header.get('EXTNAME')}, not {name}"
    image, wtmap = (
        _hdu(
            http.request_bytes(
                _cutout_url(_filename(products, k), index, ra_deg, dec_deg, size)
            ),
            f"{products.stem} cut-out {k}",
        )
        for k in ("i", "w")
    )
    return (image, wtmap, dqmask, index), ""


def locate(
    headers: list[dict[str, Any]], ra_deg: float, dec_deg: float
) -> tuple[int, float, float] | None:
    """The extension whose CCD holds (ra, dec), and the zero-based pixel there."""
    _check_position(ra_deg, dec_deg)
    for index, card in enumerate(headers[1:], start=1):
        nx, ny = card.get("NAXIS1"), card.get("NAXIS2")
        if not isinstance(nx, int) or not isinstance(ny, int):
            continue
        x, y = _wcs(_header(card)).world_to_pixel_values(ra_deg, dec_deg)
        x, y = float(x), float(y)
        if -0.5 <= x < nx - 0.5 and -0.5 <= y < ny - 0.5:
            return index, x, y
    return None


def _extension(http: HttpClient, md5: str, index: int) -> fits.ImageHDU:
    raw = http.request_bytes(f"{BASE_URL}/api/retrieve/{md5}/", params={"hdus": index})
    return _hdu(raw, f"{md5} extension {index}")


def _hdu(raw: bytes, what: str) -> fits.ImageHDU:
    """The one 2-D image in a FITS file, without non-FITS header cards."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FITSFixedWarning)
        # Some DECam headers carry a card that is not FITS (for example a
        # keyword "TOO15B_20151227_...[N4,noinherit]..."); it is dropped.
        warnings.simplefilter("ignore", fits.verify.VerifyWarning)
        hdul = fits.open(io.BytesIO(raw))
        hdus = [h for h in hdul if h.data is not None and h.data.ndim == 2]
        if len(hdus) != 1:
            raise ArchiveAPIError(f"{what}: expected one image")
        hdu = hdus[0]
        header = fits.Header(
            [
                c
                for c in hdu.header.cards
                if c.keyword == "" or _KEYWORD.fullmatch(c.keyword)
            ]
        )
        return fits.ImageHDU(data=np.asarray(hdu.data), header=header)


def _filename(products: InstcalProducts, kind: str) -> str:
    return f"{products.stem}_oo{kind}_{products.band}_{products.version}.fits.fz"


def _cutout_url(
    name: str, index: int, ra_deg: float, dec_deg: float, size: float
) -> str:
    """A cut-out request, with the commas in POS and SIZE left as commas.

    Sent as %2C (as an HTTP library encodes them), the service ignores POS
    and SIZE and answers with the whole CCD, uncompressed (34 MB; seen 28
    December 2026).
    """
    if not _FILE.fullmatch(name):
        raise ValueError(f"not an InstCal file name: {name}")
    return (
        f"{CUTOUT_URL}?col=&siaRef={name}&extn={int(index)}"
        f"&POS={ra_deg:.7f},{dec_deg:.7f}&SIZE={size:.6f},{size:.6f}"
    )


def _cutouts(
    http: HttpClient,
    products: InstcalProducts,
    index: int,
    ra_deg: float,
    dec_deg: float,
    half_px: int,
    ccd: str,
) -> tuple[fits.ImageHDU, fits.ImageHDU, fits.ImageHDU]:
    """Cut-outs of one CCD of the three products from Astro Data Lab.

    The service needs only the archive file name and the extension; the
    file does not have to be in Data Lab's image index. Raises on any
    failure, so that the caller can use the archive instead.
    """
    size = 2 * (half_px + CUTOUT_MARGIN_PX) * PIXEL_SCALE_ARCSEC / 3600
    out = []
    for kind in ("i", "w", "d"):
        raw = http.request_bytes(
            _cutout_url(_filename(products, kind), index, ra_deg, dec_deg, size)
        )
        if not raw.startswith(b"SIMPLE  ="):
            raise ArchiveAPIError(f"{products.stem}: a cut-out is not FITS")
        hdu = _hdu(raw, f"{products.stem} cut-out {kind}")
        if hdu.header.get("EXTNAME") != ccd:
            raise ArchiveAPIError(
                f"{products.stem}: cut-out of {hdu.header.get('EXTNAME')}, not {ccd}"
            )
        out.append(hdu)
    return out[0], out[1], out[2]


def gaussian_psf(
    shape: tuple[int, int], x0: float, y0: float, fwhm: float
) -> np.ndarray:
    """A circular Gaussian with unit total, integrated over each pixel."""
    if not fwhm > 0:
        raise ValueError("fwhm must be positive")
    s = fwhm / (2 * math.sqrt(2 * math.log(2))) * math.sqrt(2)

    def axis(n: int, c: float) -> np.ndarray:
        edges = np.array([math.erf((i - 0.5 - c) / s) for i in range(n + 1)])
        return np.asarray(0.5 * np.diff(edges))

    return np.outer(axis(shape[0], y0), axis(shape[1], x0))


class ForcedFit(BaseModel):
    """Flux and background of the Gaussian model at one position."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    flux: float
    flux_error: float
    snr: float
    background: float
    chi2_dof: float
    n_pixels: int


def fit_fixed(
    data: np.ndarray, weight: np.ndarray, psf: np.ndarray
) -> ForcedFit | None:
    """Weighted least squares for data = flux * psf + background.

    weight is the inverse variance, 0 for unusable pixels. None if the
    model cannot be fitted (too few usable pixels near the source).
    """
    w = np.where(np.isfinite(data) & np.isfinite(weight) & (weight > 0), weight, 0.0)
    d = np.where(w > 0, data, 0.0)
    n = int(np.count_nonzero(w))
    a = np.array(
        [
            [np.sum(w * psf * psf), np.sum(w * psf)],
            [np.sum(w * psf), np.sum(w)],
        ]
    )
    rhs = np.array([np.sum(w * psf * d), np.sum(w * d)])
    if n < 10 or not np.linalg.cond(a) < 1e12:
        return None
    cov = np.linalg.inv(a)
    flux, background = cov @ rhs
    error = math.sqrt(cov[0, 0])
    resid = d - flux * psf - background
    chi2 = float(np.sum(w * resid * resid))
    return ForcedFit(
        flux=float(flux),
        flux_error=error,
        snr=float(flux) / error,
        background=float(background),
        chi2_dof=chi2 / max(n - 2, 1),
        n_pixels=n,
    )


class DecamMeasurement(BaseModel):
    """The signal at one position in one DECam InstCal image.

    status is "off_ccd" when no CCD holds the position (in a gap or off
    the field); nothing else is then filled. x and y are zero-based
    pixels on the CCD, from the archive's header WCS; they are None when
    the CCD came from the packaged layout (ccd_from "layout") and the
    header answer was never fetched. layout_note says why the layout was
    not used, when it wasn't. pixels_from says
    whether the pixels came from a Data Lab cut-out or the archive's whole
    CCD; cutout_error why a cut-out was not used. core_masked_fraction counts masked pixels within
    one FWHM of the position; neighbour_masked_fraction the stamp's pixels
    left out because they belong to other sources. Fluxes are in image counts; scale converts
    them to the magnitude-25 scale (see the module docstring).
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    stem: str
    status: Literal["measured", "off_ccd"]
    band: str
    mjd_obs: float | None = None
    exptime_s: float | None = None
    ccd: str | None = None
    hdu: int | None = None
    x: float | None = None
    y: float | None = None
    pixels_from: Literal["cutout", "archive"] | None = None
    cutout_error: str | None = None
    ccd_from: Literal["headers", "layout"] | None = None
    layout_note: str | None = None
    fwhm_px: float | None = None
    magzero: float | None = None
    scale: float | None = None
    stamp_half_px: int | None = None
    at_edge: bool | None = None
    core_masked_fraction: float | None = None
    neighbour_masked_fraction: float | None = None
    forced: ForcedFit | None = None
    free: ForcedFit | None = None
    free_offset_arcsec: float | None = None
    shape: SourceShape | None = None


def _mask_neighbours(
    data: np.ndarray, weight: np.ndarray, sx: float, sy: float, fwhm: float
) -> tuple[np.ndarray, float]:
    """Leave out other sources in the stamp, so they do not bias the fit.

    Pixels beyond NEIGHBOUR_RADIUS_FWHM (plus the search radius) from the
    position that are more than NEIGHBOUR_SIGMA above the background,
    estimated with clipping from the pixels beyond 2 FWHM, are masked,
    with a margin of half a FWHM. Returns the new weights and the fraction
    of usable pixels masked this way.
    """
    usable = weight > 0
    yy, xx = np.mgrid[0 : data.shape[0], 0 : data.shape[1]]
    r = np.hypot(xx - sx, yy - sy)
    ring = usable & (r > 2.0 * fwhm)
    if np.count_nonzero(ring) < 20:
        return weight, 0.0
    _, background, _ = sigma_clipped_stats(data[ring], sigma=3.0, maxiters=5)
    sigma = np.sqrt(np.where(usable, weight, 0.0))
    far = r > NEIGHBOUR_RADIUS_FWHM * fwhm + SEARCH_RADIUS_ARCSEC / PIXEL_SCALE_ARCSEC
    bright = usable & far & ((data - background) * sigma > NEIGHBOUR_SIGMA)
    grow = max(1, math.ceil(0.5 * fwhm))
    mask = bright.copy()
    for dy in range(-grow, grow + 1):
        for dx in range(-grow, grow + 1):
            if dx * dx + dy * dy <= grow * grow:
                mask |= np.roll(np.roll(bright, dy, axis=0), dx, axis=1)
    # np.roll wraps around the stamp's edges; a wrapped pixel is never far
    # from the position's own source, so keep the core unmasked.
    mask &= far
    fraction = float(np.count_nonzero(mask & usable)) / max(
        int(np.count_nonzero(usable)), 1
    )
    return np.where(mask, 0.0, weight), fraction


def _optional_number(header: fits.Header, key: str) -> float | None:
    """A finite number, or None if the header lacks one."""
    value = header.get(key)
    if isinstance(value, (int, float)) and math.isfinite(value):
        return float(value)
    return None


def _number(header: fits.Header, *keys: str) -> float:
    for key in keys:
        value = header.get(key)
        if isinstance(value, (int, float)) and math.isfinite(value):
            return float(value)
    raise ArchiveAPIError(f"header lacks a number for {' or '.join(keys)}")


def measure_instcal(
    products: InstcalProducts,
    ra_deg: float,
    dec_deg: float,
    *,
    headers: list[dict[str, Any]] | None = None,
    http: HttpClient | None = None,
    cutout_http: HttpClient | None = None,
    use_cutouts: bool = True,
) -> DecamMeasurement:
    """Measure the signal at (ra, dec) in one DECam exposure's InstCal image.

    The pixels come from Astro Data Lab's cut-out service when it answers
    (about 0.1 MB a product), and otherwise from the archive's whole CCD
    (about 8 MB); pixels_from says which. headers, from
    read_headers(products.image), may be passed to avoid fetching them
    again. This diagnostic never changes a verdict.
    """
    _check_position(ra_deg, dec_deg)
    client = _client(http)
    ccd_from: Literal["headers", "layout"] = "headers"
    layout_note = None
    fast = None
    if headers is None and use_cutouts:
        try:
            fast, layout_note = _layout_cutouts(
                _cutout_client(cutout_http), products, ra_deg, dec_deg
            )
        except (AdapterError, OSError, ValueError) as exc:
            fast, layout_note = None, f"{type(exc).__name__}: {exc}"[:300]
        if fast is not None:
            fwhm = _number(fast[0].header, "FWHM") if "FWHM" in fast[0].header else 0.0
            missing = [k for k in _EXPOSURE_KEYS if k not in fast[0].header]
            if missing:
                fast, layout_note = None, f"a cut-out lacks {missing}"
            elif (
                max(MIN_STAMP_HALF_PX, math.ceil(STAMP_HALF_FWHM * fwhm)) > FAST_HALF_PX
            ):
                fast, layout_note = None, f"FWHM {fwhm:.1f} px needs a larger cut-out"
    pixels_from: Literal["cutout", "archive"] = "archive"
    cutout_error = None
    if fast is not None:
        image, wtmap, dqmask, index = fast
        ccd_header = primary = image.header
        ccd_x = ccd_y = None
        ccd_from = "layout"
        pixels_from = "cutout"
    else:
        cards = (
            headers
            if headers is not None
            else read_headers(products.image, http=client)
        )
        primary = _header(cards[0])
        where = locate(cards, ra_deg, dec_deg)
        if where is None:
            return DecamMeasurement(
                stem=products.stem,
                status="off_ccd",
                band=products.band,
                ccd_from="headers",
                layout_note=layout_note,
            )
        index, ccd_x, ccd_y = where
        ccd_header = _header(cards[index])
    fwhm = _number(ccd_header, "FWHM")
    if not 1.0 < fwhm < 30.0:
        raise ArchiveAPIError(f"{products.stem}: implausible FWHM {fwhm}")
    half = max(MIN_STAMP_HALF_PX, math.ceil(STAMP_HALF_FWHM * fwhm))
    if use_cutouts and fast is None:
        try:
            image, wtmap, dqmask = _cutouts(
                _cutout_client(cutout_http),
                products,
                index,
                ra_deg,
                dec_deg,
                half,
                str(ccd_header.get("EXTNAME")),
            )
            pixels_from = "cutout"
        except (AdapterError, OSError, ValueError) as exc:
            cutout_error = f"{type(exc).__name__}: {exc}"[:300]
    if pixels_from == "archive":
        image = _extension(client, products.image, index)
        wtmap = _extension(client, products.wtmap, index)
        dqmask = _extension(client, products.dqmask, index)
    names = {h.header.get("EXTNAME") for h in (image, wtmap, dqmask)}
    names.add(ccd_header.get("EXTNAME"))
    if len(names) != 1 or None in names:
        raise ArchiveAPIError(
            f"{products.stem}: products disagree on extension {index}"
        )
    if not (image.data.shape == wtmap.data.shape == dqmask.data.shape):
        raise ArchiveAPIError(f"{products.stem}: products differ in shape")
    hdr = image.header
    # The image's own WCS decides, not the header answer's.
    x, y = (float(v) for v in _wcs(hdr).world_to_pixel_values(ra_deg, dec_deg))
    ny, nx = image.data.shape
    if not (-0.5 <= x < nx - 0.5 and -0.5 <= y < ny - 0.5):
        raise ArchiveAPIError(f"{products.stem}: header and image WCS disagree")
    if abs(_number(hdr, "FWHM") - fwhm) > 1e-6:
        raise ArchiveAPIError(f"{products.stem}: the products disagree on FWHM")
    magzero = _optional_number(hdr, "MAGZERO")
    if magzero is None:
        magzero = _optional_number(primary, "MAGZERO")
    ix, iy = round(x), round(y)
    x0, x1 = max(0, ix - half), min(nx, ix + half + 1)
    y0, y1 = max(0, iy - half), min(ny, iy + half + 1)
    data = np.asarray(image.data[y0:y1, x0:x1], dtype=np.float64)
    good = np.asarray(dqmask.data[y0:y1, x0:x1]) == 0
    weight = np.where(good, np.asarray(wtmap.data[y0:y1, x0:x1], dtype=np.float64), 0.0)
    sx, sy = x - x0, y - y0
    yy, xx = np.mgrid[0 : data.shape[0], 0 : data.shape[1]]
    core = (xx - sx) ** 2 + (yy - sy) ** 2 <= (CORE_RADIUS_FWHM * fwhm) ** 2
    core_masked = (
        float(np.mean(~good[core] | (weight[core] <= 0))) if core.any() else 1.0
    )
    weight, neighbours = _mask_neighbours(data, weight, sx, sy, fwhm)
    forced = fit_fixed(data, weight, gaussian_psf(data.shape, sx, sy, fwhm))
    free, offset = None, None
    radius = SEARCH_RADIUS_ARCSEC / PIXEL_SCALE_ARCSEC
    steps = np.arange(-radius, radius + 1e-9, SEARCH_STEP_PX)
    for dy in steps:
        for dx in steps:
            if dx * dx + dy * dy > radius * radius:
                continue
            fit = fit_fixed(
                data, weight, gaussian_psf(data.shape, sx + dx, sy + dy, fwhm)
            )
            if fit is not None and (free is None or fit.snr > free.snr):
                free, offset = fit, math.hypot(dx, dy) * PIXEL_SCALE_ARCSEC
    shape = None
    if forced is not None:
        error = np.where(
            weight > 0, 1.0 / np.sqrt(np.where(weight > 0, weight, 1.0)), 1.0
        )
        shape = measure_shape(
            data, error, weight > 0, x=sx, y=sy, background=forced.background
        )
    return DecamMeasurement(
        stem=products.stem,
        status="measured",
        band=products.band,
        mjd_obs=_number(hdr, "MJD-OBS")
        if "MJD-OBS" in hdr
        else _number(primary, "MJD-OBS"),
        exptime_s=_number(hdr, "EXPTIME")
        if "EXPTIME" in hdr
        else _number(primary, "EXPTIME"),
        ccd=str(hdr.get("EXTNAME")),
        hdu=index,
        x=ccd_x,
        y=ccd_y,
        pixels_from=pixels_from,
        cutout_error=cutout_error,
        ccd_from=ccd_from,
        layout_note=layout_note,
        fwhm_px=fwhm,
        magzero=magzero,
        scale=None if magzero is None else 10 ** (-0.4 * (magzero - 25.0)),
        stamp_half_px=half,
        at_edge=(x0, y0, x1, y1)
        != (ix - half, iy - half, ix + half + 1, iy + half + 1),
        core_masked_fraction=core_masked,
        neighbour_masked_fraction=neighbours,
        forced=forced,
        free=free,
        free_offset_arcsec=offset,
        shape=shape,
    )


class DecamDifference(BaseModel):
    """The forced flux at one position in two DECam exposures, on one scale.

    flux is target minus reference on the magnitude-25 scale, with both
    errors combined. Sources fixed on the sky cancel if both images are
    in the same filter; same_band says whether they are.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    target: DecamMeasurement
    reference: DecamMeasurement
    days: float
    same_band: bool
    flux: float
    flux_error: float
    snr: float


def difference_instcal(
    target: DecamMeasurement, reference: DecamMeasurement
) -> DecamDifference | None:
    """Target minus reference forced flux. None unless both were measured."""
    a, b = target, reference
    if a.stem == b.stem:
        raise ValueError("the reference must be another exposure")
    if a.forced is None or b.forced is None or a.scale is None or b.scale is None:
        return None
    assert a.mjd_obs is not None and b.mjd_obs is not None
    flux = a.forced.flux * a.scale - b.forced.flux * b.scale
    error = math.hypot(a.forced.flux_error * a.scale, b.forced.flux_error * b.scale)
    return DecamDifference(
        target=a,
        reference=b,
        days=b.mjd_obs - a.mjd_obs,
        same_band=a.band == b.band,
        flux=flux,
        flux_error=error,
        snr=flux / error,
    )


class Reference(BaseModel):
    """A candidate reference exposure: another InstCal image of the field."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    stem: str
    version: str
    md5: str
    band: str
    mid_mjd: float


def _find_in_time(
    http: HttpClient, search: list[Any], fields: list[str], lo: float, hi: float
) -> list[dict[str, Any]]:
    """Search dateobs_center from lo to hi (MJD), splitting in half when cut off."""
    try:
        return _find(http, [*search, ["dateobs_center", _iso(lo), _iso(hi)]], fields)
    except SearchTruncated:
        if hi - lo <= MIN_SPLIT_DAYS:
            raise
    middle = (lo + hi) / 2
    # The two halves share their edge; a row on it is kept once below.
    first = _find_in_time(http, search, fields, lo, middle)
    seen = {r.get("archive_filename") for r in first}
    second = _find_in_time(http, search, fields, middle, hi)
    return first + [r for r in second if r.get("archive_filename") not in seen]


def find_references(
    ra_deg: float,
    dec_deg: float,
    mid_mjd: float,
    *,
    band: str,
    min_gap_days: float,
    max_gap_days: float,
    http: HttpClient | None = None,
) -> list[Reference]:
    """InstCal images in band whose field may hold (ra, dec), nearest gap first.

    Only images whose mid-time is between min_gap_days and max_gap_days
    from mid_mjd, on either side, are kept. Whether the position is on a
    CCD is decided later, from each image's headers.
    """
    if not 0 < min_gap_days < max_gap_days:
        raise ValueError("need 0 < min_gap_days < max_gap_days")
    _check_position(ra_deg, dec_deg)
    cos_dec = max(math.cos(math.radians(dec_deg)), 1e-6)
    dra = min(FIELD_RADIUS_DEG / cos_dec, 180.0)
    found: list[Reference] = []
    sky = [
        ["instrument", "decam"],
        ["proc_type", "instcal"],
        ["prod_type", "image"],
        ["obs_type", "object"],
        [
            "dec_center",
            max(-90.0, dec_deg - FIELD_RADIUS_DEG),
            min(90.0, dec_deg + FIELD_RADIUS_DEG),
        ],
    ]
    if ra_deg - dra >= 0 and ra_deg + dra < 360:
        sky.append(["ra_center", ra_deg - dra, ra_deg + dra])
    fields = ["archive_filename", "md5sum", "dateobs_center", "ra_center", "dec_center"]
    rows: list[dict[str, Any]] = []
    for lo, hi in (
        (mid_mjd - max_gap_days, mid_mjd - min_gap_days),
        (mid_mjd + min_gap_days, mid_mjd + max_gap_days),
    ):
        rows += _find_in_time(_client(http), sky, fields, lo, hi)
    for row in rows:
        name = str(row.get("archive_filename", "")).rsplit("/", 1)[-1]
        m = _PRODUCT.fullmatch(name)
        if not m or m[2] != "i" or m[3] != band:
            continue
        try:
            ra_c, dec_c = float(row["ra_center"]), float(row["dec_center"])
            mid = Time(str(row["dateobs_center"]).removesuffix("Z"), scale="utc").mjd
        except (KeyError, TypeError, ValueError) as exc:
            raise ArchiveAPIError(f"bad row for {name}") from exc
        cos_sep = math.sin(math.radians(dec_deg)) * math.sin(math.radians(dec_c)) + (
            math.cos(math.radians(dec_deg))
            * math.cos(math.radians(dec_c))
            * math.cos(math.radians(ra_deg - ra_c))
        )
        if math.degrees(math.acos(max(-1.0, min(1.0, cos_sep)))) > FIELD_RADIUS_DEG:
            continue
        found.append(
            Reference(
                stem=m[1],
                version=m[4],
                md5=str(row["md5sum"]),
                band=m[3],
                mid_mjd=mid,
            )
        )
    # Keep the preferred processing of each exposure.
    newest: dict[str, Reference] = {}
    for ref in found:
        best = newest.get(ref.stem)
        if best is None or version_rank(ref.version) < version_rank(best.version):
            newest[ref.stem] = ref
    return sorted(newest.values(), key=lambda r: abs(r.mid_mjd - mid_mjd))

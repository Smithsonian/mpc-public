"""DECam (W84) image-check validation, step B1: known TNOs and Centaurs.

Fixed before the run (28 December 2026), before any sampled image was
measured:

- Question: in archival DECam exposures, does the image check
  (`archcheck.imaging.decam`) find the signal of known numbered TNOs and
  Centaurs at their JPL Horizons positions, and does it separate them from
  blank positions? Does the difference with another exposure of the
  field separate them better? Scope: detections bright enough for a
  single exposure; nothing here stacks images.
- Population: the numbered objects in the MPC's lists of TNOs and of
  Centaurs (downloaded 28 December 2026). A random 400 of them (seed
  SEED) are probed for published W84 observations (MPC get-obs, stn W84).
- Sample: for each probed object with W84 observations, up to 2 of them
  from different nights, chosen at random; at most PER_OBJECT_MAX per
  object and SAMPLE_MAX in all, objects taken in random order.
- For each observation:
  * Part A: the raw DECam exposure, from `NoirlabArchiveAdapter`, whose
    UTC mid-time is nearest the reported time (W84 reports the
    mid-time), within MATCH_S seconds. Without one, the observation is
    reported as unmatched and not measured.
  * Truth: Horizons' astrometric position at that mid-time from site
    W84, with its rates, V magnitude and 3-sigma uncertainty.
  * A: `measure_instcal` at the Horizons position. D: the same at a blank
    position DISPLACE_ARCSEC east (west if that is off every CCD).
  * Reference: `find_references` in the same filter, MIN_GAP_DAYS to
    MAX_GAP_DAYS away, nearest first; the first of at most
    MAX_REFERENCES on whose CCDs the Horizons position lies is used. T and
    DT: the forced measurement there at A's and D's positions. The
    object's motion over the gap is recorded, in FWHM.
- Reported: forced S/N of A and D; difference S/N A - T and D - DT; free
  fit offset; reduced chi-squared; SEP shape; the masked fractions; by
  Horizons V magnitude, filter and object class. No thresholds. Every
  observation is reported, including those that could not be measured.
- Smoke test, outside the sample: Eris (136199), not drawn (it is
  excluded from the draw).

Usage, from the archcheck directory:

    uv run python -I docs/validation/decam-b1/decam_b1.py probe OUT_DIR LISTS_DIR
    uv run python -I docs/validation/decam-b1/decam_b1.py run OUT_DIR
    uv run python -I docs/validation/decam-b1/decam_b1.py analyse OUT_DIR

LISTS_DIR holds the MPC pages t_tnos.html and t_centaurs.html.
"""

from __future__ import annotations

import json
import math
import random
import re
import sys
import time
import traceback
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import requests
from astropy.time import Time

from archcheck.adapters.base import AdapterError
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter
from archcheck.imaging import decam
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import exposure_times_many

API = "https://data.minorplanetcenter.net/api/get-obs"
HORIZONS = "https://ssd.jpl.nasa.gov/api/horizons.api"
SEED = 20261228
PROBE = 400
PER_OBJECT_MAX = 2
SAMPLE_MAX = 60
MATCH_S = 2.0
DISPLACE_ARCSEC = 20.0
MIN_GAP_DAYS = 2.0 / 24
MAX_GAP_DAYS = 30.0
MAX_REFERENCES = 3
EXCLUDED = {"136199"}  # the smoke test's object
WORKERS = 3
TIMEOUT = 300


def get(url: str, method: str = "GET", **kw: Any) -> requests.Response:
    """A request, tried three times on a timeout or a dropped connection."""
    for attempt in range(3):
        try:
            r = requests.request(method, url, timeout=TIMEOUT, **kw)
            r.raise_for_status()
            return r
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 2:
                raise
            time.sleep(30 * (attempt + 1))
    raise AssertionError("unreachable")


def numbered(lists: Path) -> dict[str, str]:
    """Numbered objects in the MPC's lists: number -> class."""
    found: dict[str, str] = {}
    for cls, name in (("TNO", "t_tnos.html"), ("Centaur", "t_centaurs.html")):
        text = re.sub(r"<[^>]+>", "", (lists / name).read_text())
        for n in re.findall(r"\}\((\d+)\)", text):
            found.setdefault(n, cls)
    return found


def probe(out: Path, lists: Path) -> None:
    """Probe a random set of numbered objects and draw the fixed sample."""
    out.mkdir(parents=True, exist_ok=True)
    objects = numbered(lists)
    rng = random.Random(SEED)
    pool = sorted(n for n in objects if n not in EXCLUDED)
    probed = rng.sample(pool, min(PROBE, len(pool)))
    found: dict[str, list[dict[str, Any]]] = {}
    for n in probed:
        query = {"desigs": [n], "output_format": ["ADES_DF"]}  # codespell:ignore desigs
        rows = get(API, json=query).json()[0]["ADES_DF"]
        w84 = [o for o in rows if o.get("stn") == "W84"]
        if w84:
            found[n] = w84
        print(n, objects[n], len(w84), flush=True)
        time.sleep(0.5)
    (out / "population.json").write_text(
        json.dumps({"probed": probed, "classes": objects, "w84": found})
    )
    sample = []
    for n in rng.sample(sorted(found), len(found)):
        nights = defaultdict(list)
        for o in found[n]:
            nights[o["obstime"][:10]].append(o)
        keys = rng.sample(sorted(nights), min(PER_OBJECT_MAX, len(nights)))
        for k in keys:
            o = rng.choice(sorted(nights[k], key=lambda r: r["obsid"]))
            sample.append(
                {
                    "number": n,
                    "class": objects[n],
                    **{
                        f: o.get(f)
                        for f in ("obsid", "obstime", "ra", "dec", "mag", "band")
                    },
                }
            )
        if len(sample) >= SAMPLE_MAX:
            break
    sample = sample[:SAMPLE_MAX]
    (out / "sample.json").write_text(json.dumps(sample, indent=1))
    print(len(sample), "observations of", len({s["number"] for s in sample}), "objects")


def horizons(number: str, mjd_utc: float) -> dict[str, float]:
    """Astrometric RA/Dec, rates, V and 3-sigma uncertainty from site W84."""
    r = get(
        HORIZONS,
        params={
            "format": "json",
            "COMMAND": f"'{number};'",
            "OBJ_DATA": "NO",
            "MAKE_EPHEM": "YES",
            "EPHEM_TYPE": "OBSERVER",
            "CENTER": "'W84@399'",
            "TLIST": f"'{mjd_utc + 2400000.5:.9f}'",
            "TLIST_TYPE": "JD",
            "TIME_TYPE": "UT",
            "QUANTITIES": "'1,3,9,36'",
            "ANG_FORMAT": "DEG",
            "EXTRA_PREC": "YES",
            "CSV_FORMAT": "YES",
            "CAL_FORMAT": "JD",
        },
    )
    text = r.json()["result"]
    if "$$SOE" not in text:
        raise RuntimeError(f"Horizons: no ephemeris for {number}: {text[-400:]}")
    head = text.split("$$SOE")[0].strip().splitlines()
    names = [c.strip() for c in head[-2].split(",")]
    line = text.split("$$SOE")[1].split("$$EOE")[0].strip().splitlines()[0]
    v = dict(zip(names, (x.strip() for x in line.split(",")), strict=False))

    def num(key: str) -> float:
        x = v.get(key, "")
        return float(x) if x not in ("", "n.a.") else math.nan

    out = {
        "ra_deg": num("R.A.___(ICRF)"),
        "dec_deg": num("DEC____(ICRF)"),
        "dra_cosd_arcsec_per_hr": num("dRA*cosD"),
        "ddec_arcsec_per_hr": num("d(DEC)/dt"),
        "v_mag": num("APmag"),
        "ra_3sigma_arcsec": num("RA_3sigma"),
        "dec_3sigma_arcsec": num("DEC_3sigma"),
    }
    if not (math.isfinite(out["ra_deg"]) and math.isfinite(out["dec_deg"])):
        raise RuntimeError(f"Horizons: no position in {names}")
    return out


def east(ra: float, dec: float, arcsec: float) -> tuple[float, float]:
    """A position arcsec east (negative: west) of (ra, dec), small offsets."""
    return (ra + arcsec / 3600 / math.cos(math.radians(dec))) % 360, dec


def match(o: dict[str, Any]) -> tuple[Any, str, float] | None:
    """Part A's raw exposure nearest the reported mid-time, within MATCH_S."""
    t = Time(o["obstime"].removesuffix("Z"), scale="utc").mjd
    window = TimeWindow(start_mjd=t - 0.02, end_mjd=t + 0.002)
    region = SkyRegion(ra_deg=float(o["ra"]), dec_deg=float(o["dec"]), radius_deg=0.0)
    found = NoirlabArchiveAdapter().find_exposures("W84", window, region)
    if not found:
        return None
    times = exposure_times_many(found)
    mids = [Time(x.mid_utc, scale="utc").mjd for x in times]
    i = min(range(len(found)), key=lambda k: abs(mids[k] - t))
    offset = (mids[i] - t) * 86400
    if abs(offset) > MATCH_S:
        return None
    return found[i], times[i].mid_utc, offset


def dump(m: Any) -> dict[str, Any] | None:
    """A model as plain JSON, or None."""
    return None if m is None else json.loads(m.model_dump_json())


def run_one(o: dict[str, Any]) -> dict[str, Any]:
    """Match, measure and difference one sampled observation."""
    rec: dict[str, Any] = {"obs": o}
    try:
        m = match(o)
        if m is None:
            rec["status"] = "unmatched"
            return rec
        exp, mid_utc, offset = m
        rec["exposure"] = exp.exposure_id
        rec["mid_utc"] = mid_utc
        rec["match_offset_s"] = offset
        mid = Time(mid_utc, scale="utc").mjd
        truth = horizons(o["number"], mid)
        rec["truth"] = truth
        ra, dec = truth["ra_deg"], truth["dec_deg"]
        products = decam.find_products(exp.exposure_id, mid_utc)
        rec["products"] = dump(products)
        headers = decam.read_headers(products.image)
        a = decam.measure_instcal(products, ra, dec, headers=headers)
        rec["A"] = dump(a)
        dra, ddec = east(ra, dec, DISPLACE_ARCSEC)
        if decam.locate(headers, dra, ddec) is None:
            dra, ddec = east(ra, dec, -DISPLACE_ARCSEC)
        rec["D_position"] = [dra, ddec]
        d = decam.measure_instcal(products, dra, ddec, headers=headers)
        rec["D"] = dump(d)
        refs = decam.find_references(
            ra,
            dec,
            mid,
            band=products.band,
            min_gap_days=MIN_GAP_DAYS,
            max_gap_days=MAX_GAP_DAYS,
        )
        rec["n_references"] = len(refs)
        rec["references_tried"] = []
        for ref in refs[:MAX_REFERENCES]:
            ref_headers = decam.read_headers(ref.md5)
            if decam.locate(ref_headers, ra, dec) is None:
                rec["references_tried"].append({"stem": ref.stem, "status": "off_ccd"})
                continue
            ref_mid = Time(ref.mid_mjd, format="mjd", scale="utc").isot
            ref_products = decam.find_products(ref.stem + "_ori", ref_mid)
            t = decam.measure_instcal(ref_products, ra, dec, headers=ref_headers)
            dt = decam.measure_instcal(ref_products, dra, ddec, headers=ref_headers)
            rec["references_tried"].append({"stem": ref.stem, "status": t.status})
            rec["T"], rec["DT"] = dump(t), dump(dt)
            gap_h = abs(ref.mid_mjd - mid) * 24
            rate = math.hypot(
                truth["dra_cosd_arcsec_per_hr"], truth["ddec_arcsec_per_hr"]
            )
            fwhm = (a.fwhm_px or math.nan) * decam.PIXEL_SCALE_ARCSEC
            rec["gap_hours"] = gap_h
            rec["motion_fwhm"] = rate * gap_h / fwhm
            diff_a = decam.difference_instcal(a, t)
            diff_d = decam.difference_instcal(d, dt)
            rec["A_minus_T"] = dump(diff_a)
            rec["D_minus_DT"] = dump(diff_d)
            break
        rec["status"] = "measured"
    # Every failure an archive, Horizons or a measurement can raise is
    # recorded; a programming error (TypeError, AttributeError ...) is not.
    except (AdapterError, OSError, RuntimeError, ValueError, KeyError) as exc:
        rec["status"] = "error"
        rec["error"] = f"{type(exc).__name__}: {exc}"[:500]
        rec["traceback"] = traceback.format_exc()[-2000:]
    return rec


def run(out: Path) -> None:
    """Measure every sampled observation not yet in results.jsonl."""
    sample = json.loads((out / "sample.json").read_text())
    path = out / "results.jsonl"
    done = set()
    if path.exists():
        done = {json.loads(x)["obs"]["obsid"] for x in path.read_text().splitlines()}
    todo = [o for o in sample if o["obsid"] not in done]
    print(len(todo), "to measure", flush=True)
    failures_in_a_row = 0
    with ThreadPoolExecutor(WORKERS) as pool, path.open("a") as f:
        for rec in pool.map(run_one, todo):
            f.write(json.dumps(rec) + "\n")
            f.flush()
            print(
                rec["obs"]["obsid"],
                rec["status"],
                rec.get("error", "")[:120],
                flush=True,
            )
            failures_in_a_row = failures_in_a_row + 1 if rec["status"] == "error" else 0
            if failures_in_a_row >= 5:
                print("5 failures in a row: stopping", flush=True)
                pool.shutdown(cancel_futures=True)
                break


def q(xs: list[float]) -> str:
    """The 10th, 50th and 90th percentiles of the finite values."""
    xs = [x for x in xs if x is not None and math.isfinite(x)]
    if not xs:
        return "      -"
    p = np.percentile(xs, [10, 50, 90])
    return f"{p[0]:8.2f} / {p[1]:8.2f} / {p[2]:8.2f}"


def spread(xs: list[float]) -> float:
    """The robust standard deviation (1.4826 MAD) of the finite values."""
    xs = np.array([x for x in xs if x is not None and math.isfinite(x)])
    if len(xs) < 3:
        return math.nan
    return float(1.4826 * np.median(np.abs(xs - np.median(xs))))


def frac(xs: list[float], cut: float) -> str:
    """The percentage of finite values at or above cut."""
    xs = [x for x in xs if x is not None and math.isfinite(x)]
    if not xs:
        return "   -"
    return f"{100 * np.mean(np.array(xs) >= cut):3.0f}%"


def analyse(out: Path) -> None:
    """Print the summary tables of the record."""
    recs = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
    print("observations", len(recs), Counter(r["status"] for r in recs))
    ok = [r for r in recs if r["status"] == "measured"]
    on = [r for r in ok if r["A"]["status"] == "measured"]
    print("A on a CCD", len(on), "of", len(ok))

    def snr(r: dict[str, Any], key: str) -> float | None:
        m = r.get(key)
        if not m or m.get("status") != "measured" or not m.get("forced"):
            return None
        return float(m["forced"]["snr"])

    def dsnr(r: dict[str, Any], key: str) -> float | None:
        d = r.get(key)
        return None if not d else float(d["snr"])

    rows = {
        "A (asteroid)": [snr(r, "A") for r in on],
        "D (blank)": [snr(r, "D") for r in on],
        "A - T": [dsnr(r, "A_minus_T") for r in on],
        "D - DT": [dsnr(r, "D_minus_DT") for r in on],
    }
    print("\nquantity (10th / 50th / 90th), robust spread, fraction >= 3 / 5 / 10")
    for k, xs in rows.items():
        n = len([x for x in xs if x is not None])
        print(
            f"  {k:13s} {q(xs)}  spread {spread(xs):6.2f}  "
            f"{frac(xs, 3)} {frac(xs, 5)} {frac(xs, 10)}  (n={n})"
        )
    with_ref = [r for r in on if r.get("A_minus_T")]
    print("\nwith a reference:", len(with_ref), "of", len(on))
    print("  gap hours", q([r["gap_hours"] for r in with_ref]))
    print("  motion over the gap, FWHM", q([r["motion_fwhm"] for r in with_ref]))
    print("  same filter", Counter(r["A_minus_T"]["same_band"] for r in with_ref))
    print("\nA free-fit offset (arcsec)", q([r["A"]["free_offset_arcsec"] for r in on]))
    print(
        "A reduced chi2",
        q([r["A"]["forced"]["chi2_dof"] for r in on if r["A"]["forced"]]),
    )
    print(
        "D reduced chi2",
        q([r["D"]["forced"]["chi2_dof"] for r in on if r["D"]["forced"]]),
    )
    print(
        "A core masked > 0:", sum(1 for r in on if r["A"]["core_masked_fraction"] > 0)
    )
    print(
        "Horizons 3-sigma (arcsec, larger axis)",
        q(
            [
                max(r["truth"]["ra_3sigma_arcsec"], r["truth"]["dec_3sigma_arcsec"])
                for r in on
            ]
        ),
    )
    print("\nby Horizons V: n, median A, median A - T, A >= 5, A - T >= 5")
    for lo, hi in ((0, 20), (20, 21), (21, 22), (22, 23), (23, 30)):
        g = [r for r in on if lo <= r["truth"]["v_mag"] < hi]
        if not g:
            continue
        a = [snr(r, "A") for r in g]
        at = [dsnr(r, "A_minus_T") for r in g]
        print(
            f"  V {lo:2d}-{hi:2d} n={len(g):3d}  {q(a)} | {q(at)} | {frac(a, 5)} {frac(at, 5)}"
        )
    print("\nby filter:", Counter(r["products"]["band"] for r in on))
    print("by class:", Counter(r["obs"]["class"] for r in on))
    print("\nnot measured:")
    for r in recs:
        if r["status"] != "measured" or r["A"]["status"] != "measured":
            why = (
                r.get("error") or r["status"]
                if r["status"] != "measured"
                else "A off_ccd"
            )
            print("  ", r["obs"]["number"], r["obs"]["obstime"], why[:160])


if __name__ == "__main__":
    command, out = sys.argv[1], Path(sys.argv[2])
    if command == "probe":
        probe(out, Path(sys.argv[3]))
    elif command == "run":
        run(out)
    elif command == "analyse":
        analyse(out)
    else:
        raise SystemExit(f"unknown command {command}")

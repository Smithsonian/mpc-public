"""TESS plan, Part B validation step B1: known asteroids, and controls.

Fixed before the run (24 December 2026), before any sampled image was
measured:

- Question: at the position JPL Horizons predicts for a known asteroid,
  does the Part B point-source fit (`archcheck.imaging.tess.measure_ffi`)
  find signal, and how often does it find "signal" where the asteroid is
  not?
- Population: published C57 observations (MPC observations API) dated
  2019-12-24 or later, of the numbered asteroids in three groups chosen to
  spread brightness: 3001-3040, 10001-10040 and 20001-20040. None of them
  was used in step A1 or in the test suite.
- Sample: within each group, strata are (object, year-month), one
  observation drawn from each with random.Random(SEED); then 50 strata per
  group (all of them if fewer), drawn with the same generator. The C57
  report only picks the image: nothing in it is used as truth.
- Image: the one Part A matches to the report (C57 enabled for the trial),
  whatever its decision. A report with no matched image is reported as
  such and not measured.
- Truth: JPL Horizons, as seen from TESS (`500@-95`), astrometric RA and
  Dec at the image's mid-time.
- Measurements, each with `measure_ffi` and its defaults:
  - A: at the Horizons position.
  - R: at the reported position (the C57 report itself).
  - D: displaced: 5 pixels (105 arcsec) from the Horizons position,
    perpendicular to the motion, on a side drawn with
    random.Random(SEED + object number); the other side if off the image.
  - T: the same sky position as A, in the image of the same camera and
    CCD whose mid-time is closest to 1 day later, among those starting in
    the hour after that (or, failing that, the hour before 1 day earlier).
    By then the asteroid has moved away, so T measures what is fixed on
    the sky there: stars, galaxies, and detector faults.
- Added after the first results: `controls` measures position D in the
  image used for T ("DT"), so that D - DT gives the blank-sky spread of
  the difference A - T. It was not part of the design fixed above.
- Smoke test, outside the sample: (1001) in step A1's first image.
- Reported without thresholds. Every sampled observation is reported,
  including failures. Results are summarised by the report's magnitude.

Only published positions and Horizons positions are sent (to MAST and
JPL). Usage, from the archcheck directory:

    uv run python -I docs/validation/tess-b1/tess_b1.py probe OUT_DIR
    uv run python -I docs/validation/tess-b1/tess_b1.py run OUT_DIR
    uv run python -I docs/validation/tess-b1/tess_b1.py controls OUT_DIR
    uv run python -I docs/validation/tess-b1/tess_b1.py analyse OUT_DIR
"""

import json
import math
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import requests
from astropy.time import Time

from archcheck import Checker
from archcheck.adapters.mast_tess import MastTessAdapter
from archcheck.imaging.tess import measure_ffi
from archcheck.models import Exposure, SkyRegion, TimeWindow
from archcheck.registry import Registry, load_registry
from archcheck.timing import exposure_times_many

GROUPS = {
    "3001-3040": range(3001, 3041),
    "10001-10040": range(10001, 10041),
    "20001-20040": range(20001, 20041),
}
API = "https://data.minorplanetcenter.net/api/get-obs"
HORIZONS = "https://ssd.jpl.nasa.gov/api/horizons.api"
SEED = 20261224
PER_GROUP = 50
DISPLACE_ARCSEC = 5 * 21.0
TIMEOUT = 300
WORKERS = 6


def get(url: str, **kw: Any) -> requests.Response:
    """A request, tried three times on a timeout or a dropped connection."""
    for attempt in range(3):
        try:
            r = requests.request(kw.pop("method", "GET"), url, timeout=TIMEOUT, **kw)
            r.raise_for_status()
            return r
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 2:
                raise
            time.sleep(30 * (attempt + 1))
    raise AssertionError("unreachable")


def probe(out: Path) -> None:
    """Save the population and draw the fixed sample."""
    out.mkdir(parents=True, exist_ok=True)
    found: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for group, numbers in GROUPS.items():
        found[group] = {}
        for n in map(str, numbers):
            rows = get(API, json={"desigs": [n], "output_format": ["ADES_DF"]}).json()[
                0
            ]["ADES_DF"]
            late = [
                o
                for o in rows
                if o.get("stn") == "C57" and o["obstime"] >= "2019-12-24"
            ]
            if late:
                found[group][n] = late
            print(group, n, len(late), flush=True)
            time.sleep(0.5)
    (out / "population.json").write_text(json.dumps(found))
    rng = random.Random(SEED)
    chosen = []
    for group in GROUPS:
        strata = defaultdict(list)
        for desig, rows in found[group].items():
            for o in rows:
                strata[(desig, o["obstime"][:7])].append(o)
        picks = []
        for key in sorted(strata):
            rows = sorted(strata[key], key=lambda o: o["obsid"])
            picks.append({**rng.choice(rows), "permid": key[0], "group": group})
        chosen += rng.sample(picks, min(PER_GROUP, len(picks)))
    keep = ("group", "permid", "obsid", "obstime", "ra", "dec", "mag", "band")
    sample = [{k: o.get(k) for k in keep} for o in chosen]
    (out / "sample.json").write_text(json.dumps(sample, indent=1))
    print(len(sample), Counter(o["group"] for o in sample))


def horizons(number: str, mjd_utc: float) -> dict[str, float]:
    """Astrometric RA/Dec, rates and 3-sigma uncertainty as seen from TESS."""
    r = get(
        HORIZONS,
        params={
            "format": "json",
            "COMMAND": f"'{number};'",
            "OBJ_DATA": "NO",
            "MAKE_EPHEM": "YES",
            "EPHEM_TYPE": "OBSERVER",
            "CENTER": "'500@-95'",
            "TLIST": f"'{mjd_utc + 2400000.5:.9f}'",
            "TLIST_TYPE": "JD",
            "TIME_TYPE": "UT",
            "QUANTITIES": "'1,3,36'",
            "ANG_FORMAT": "DEG",
            "EXTRA_PREC": "YES",
            "CSV_FORMAT": "YES",
            "CAL_FORMAT": "JD",
        },
    )
    text = r.json()["result"]
    if "$$SOE" not in text:
        raise RuntimeError(f"Horizons: no ephemeris for {number}: {text[-400:]}")
    line = text.split("$$SOE")[1].split("$$EOE")[0].strip().splitlines()[0]
    v = [x.strip() for x in line.split(",")]
    # JD, solar presence, lunar presence, RA, Dec, dRA*cosD, dDec, RA 3sig, Dec 3sig
    return {
        "ra_deg": float(v[3]),
        "dec_deg": float(v[4]),
        "dra_cosd_arcsec_per_hr": float(v[5]),
        "ddec_arcsec_per_hr": float(v[6]),
        "ra_3sigma_arcsec": float(v[7]) if v[7] not in ("n.a.", "") else math.nan,
        "dec_3sigma_arcsec": float(v[8]) if v[8] not in ("n.a.", "") else math.nan,
    }


def offset_position(
    ra: float, dec: float, pa_deg: float, dist_arcsec: float
) -> tuple[float, float]:
    """The position dist_arcsec from (ra, dec) at position angle pa_deg."""
    d, p = math.radians(dist_arcsec / 3600), math.radians(pa_deg)
    d0, r0 = math.radians(dec), math.radians(ra)
    d1 = math.asin(
        math.sin(d0) * math.cos(d) + math.cos(d0) * math.sin(d) * math.cos(p)
    )
    r1 = r0 + math.atan2(
        math.sin(p) * math.sin(d) * math.cos(d0),
        math.cos(d) - math.sin(d0) * math.sin(d1),
    )
    return math.degrees(r1) % 360, math.degrees(d1)


def measure(product: Exposure | str, ra: float, dec: float) -> dict[str, Any]:
    """One measure_ffi call, with its failure recorded rather than raised."""
    try:
        m = measure_ffi(product, ra, dec)
    except ValueError as exc:
        return {"status": "off_image", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - every failure is reported
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
    f = m.fit
    return {
        "status": "measured",
        "exposure": m.exposure_id,
        "dquality": m.dquality,
        "snr": f.snr,
        "flux": f.flux,
        "flux_error": f.flux_error,
        "forced_flux": f.forced_flux,
        "forced_flux_error": f.forced_flux_error,
        "offset_px": f.offset_px,
        "offset_arcsec": m.offset_arcsec,
        "fitted_ra_deg": m.fitted_ra_deg,
        "fitted_dec_deg": m.fitted_dec_deg,
        "background": f.background,
        "reduced_chi2": f.reduced_chi2,
        "flags": list(f.flags),
    }


def later_image(exp: Exposure, ra: float, dec: float, mid_mjd: float) -> Any:
    """Measure (ra, dec) in an image of the same CCD about a day away."""
    adapter = MastTessAdapter()
    region = SkyRegion(ra_deg=ra, dec_deg=dec, radius_deg=0.0)
    for sign in (1, -1):
        start = mid_mjd + sign * 1.0
        window = TimeWindow(
            start_mjd=min(start, start + sign / 24),
            end_mjd=max(start, start + sign / 24),
        )
        try:
            found = adapter.find_exposures("C57", window, region)
        except Exception as exc:  # noqa: BLE001 - every failure is reported
            return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
        same = [
            e for e in found if e.ccd == exp.ccd and e.exposure_id != exp.exposure_id
        ]
        if same:
            mids = [Time(t.mid_utc, scale="utc").mjd for t in exposure_times_many(same)]
            i = min(range(len(same)), key=lambda j: abs(mids[j] - start))
            m = measure(same[i], ra, dec)
            m["days_from_a"] = mids[i] - mid_mjd
            return m
    return {"status": "no_image"}


def run_one(o: dict[str, Any]) -> dict[str, Any]:
    """Every measurement of one sampled observation."""
    t0 = time.time()
    (entry,) = (s for s in load_registry().source if s.adapter == "mast_tess")
    trial = entry.model_copy(update={"status": "active"})
    checker = Checker(registry=Registry(registry_version="trial", source=(trial,)))
    rec: dict[str, Any] = {"id": o["obsid"], **o}
    try:
        r = checker.check_observation(
            "C57", o["obstime"], float(o["ra"]), float(o["dec"])
        )
    except Exception as exc:  # noqa: BLE001 - every failure is reported
        rec.update(status="error", error=f"{type(exc).__name__}: {exc}")
        return rec
    rec.update(decision=str(r.decision), reason=str(r.reason))
    if r.match is None:
        rec["status"] = "no_image"
        return rec
    exp = r.match.exposure
    mid_mjd = Time(r.match.mid_utc, scale="utc").mjd
    rec.update(
        status="matched",
        exposure=exp.exposure_id,
        ccd=exp.ccd,
        exptime=exp.exptime_s,
        mid_utc=r.match.mid_utc,
        time_offset_s=r.match.offset_from_mid_s,
    )
    try:
        h = horizons(o["permid"], mid_mjd)
    except Exception as exc:  # noqa: BLE001 - every failure is reported
        rec.update(status="error", error=f"Horizons: {exc}")
        return rec
    rec["horizons"] = h
    ra, dec = h["ra_deg"], h["dec_deg"]
    motion_pa = math.degrees(
        math.atan2(h["dra_cosd_arcsec_per_hr"], h["ddec_arcsec_per_hr"])
    )
    rec["A"] = measure(exp, ra, dec)
    rec["R"] = measure(exp, float(o["ra"]), float(o["dec"]))
    side = random.Random(SEED + int(o["permid"])).choice((90.0, -90.0))
    for s in (side, -side):
        d = offset_position(ra, dec, motion_pa + s, DISPLACE_ARCSEC)
        rec["D"] = measure(exp, *d)
        if rec["D"]["status"] != "off_image":
            break
    rec["T"] = later_image(exp, ra, dec, mid_mjd)
    rec["seconds"] = round(time.time() - t0, 1)
    return rec


def displaced(r: dict[str, Any]) -> tuple[float, float]:
    """The position D that run_one measured for this record."""
    h = r["horizons"]
    motion_pa = math.degrees(
        math.atan2(h["dra_cosd_arcsec_per_hr"], h["ddec_arcsec_per_hr"])
    )
    side = random.Random(SEED + int(r["permid"])).choice((90.0, -90.0))
    first = offset_position(
        h["ra_deg"], h["dec_deg"], motion_pa + side, DISPLACE_ARCSEC
    )
    if r["D"]["status"] != "off_image":
        return first
    return offset_position(h["ra_deg"], h["dec_deg"], motion_pa - side, DISPLACE_ARCSEC)


def control_one(r: dict[str, Any]) -> dict[str, Any]:
    """Measure position D in the image used for T."""
    name = r["T"]["exposure"].rsplit("/", 1)[-1]
    return {"id": r["id"], "DT": measure(name, *displaced(r))}


def controls(out: Path) -> None:
    """The post-hoc control: D in the T image (see the module docstring)."""
    rows = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
    todo = [
        r
        for r in rows
        if r.get("D", {}).get("status") == "measured"
        and r.get("T", {}).get("status") == "measured"
    ]
    with ProcessPoolExecutor(WORKERS) as pool, (out / "controls.jsonl").open("w") as f:
        for rec in pool.map(control_one, todo):
            f.write(json.dumps(rec) + "\n")
            print(rec["id"], rec["DT"]["status"], rec["DT"].get("snr"), flush=True)


def run(out: Path) -> None:
    """Measure every sampled observation, keeping those already done."""
    sample = json.loads((out / "sample.json").read_text())
    path = out / "results.jsonl"
    done = set()
    if path.exists():
        done = {json.loads(x)["id"] for x in path.read_text().splitlines()}
    todo = [o for o in sample if o["obsid"] not in done]
    with ProcessPoolExecutor(WORKERS) as pool, path.open("a") as f:
        futures = [pool.submit(run_one, o) for o in todo]
        for fut in as_completed(futures):
            rec = fut.result()
            f.write(json.dumps(rec) + "\n")
            f.flush()
            a = rec.get("A", {})
            print(rec["id"], rec["status"], a.get("status"), a.get("snr"), flush=True)


def q(xs: list[float]) -> str:
    """10th, 50th and 90th percentiles."""
    if len(xs) < 2:
        return f"n={len(xs)}"
    p = statistics.quantiles(xs, n=10)
    return f"n={len(xs):3d}  {p[0]:8.2f} {statistics.median(xs):8.2f} {p[-1]:8.2f}"


def fsnr(m: dict[str, Any]) -> float:
    """Forced-flux S/N."""
    return m["forced_flux"] / m["forced_flux_error"]


def analyse(out: Path) -> None:
    """Print the summary tables used in docs/tess-validation.md."""
    rows = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
    print("observations", len(rows), Counter(r["status"] for r in rows))
    print("Part A", Counter((r.get("decision"), r.get("reason")) for r in rows))
    for k in "ARDT":
        print(k, Counter(r[k]["status"] for r in rows if k in r))
    ok = [r for r in rows if r.get("A", {}).get("status") == "measured"]

    def m(r: dict[str, Any], k: str) -> dict[str, Any] | None:
        x = r.get(k)
        return x if x and x["status"] == "measured" else None

    print("\nquantity (10th, 50th, 90th percentile)")
    for k in "ARDT":
        ms = [x for r in ok if (x := m(r, k))]
        print(f"{k} S/N        ", q([x["snr"] for x in ms]))
        print(f"{k} forced S/N ", q([fsnr(x) for x in ms]))
        print(f"{k} offset px  ", q([x["offset_px"] for x in ms]))
        print(f"{k} red. chi2  ", q([x["reduced_chi2"] for x in ms]))
    diffs = []
    for r in ok:
        a, t = m(r, "A"), m(r, "T")
        if t and a:
            e = math.hypot(a["forced_flux_error"], t["forced_flux_error"])
            diffs.append((r, (a["forced_flux"] - t["forced_flux"]) / e))
    print("A - T forced S/N", q([d for _, d in diffs]))
    sep = [
        3600
        * math.hypot(
            (float(r["ra"]) - r["horizons"]["ra_deg"])
            * math.cos(math.radians(r["horizons"]["dec_deg"])),
            float(r["dec"]) - r["horizons"]["dec_deg"],
        )
        for r in ok
    ]
    print("reported - Horizons arcsec", q(sep))
    print("A fitted - Horizons arcsec", q([r["A"]["offset_arcsec"] for r in ok]))

    print("\nfraction with S/N >= 5, by reported magnitude")
    bins = [(0, 15), (15, 16), (16, 17), (17, 18), (18, 30)]
    dmap = {r["id"]: d for r, d in diffs}
    for lo, hi in bins:
        rs = [r for r in ok if r.get("mag") and lo <= float(r["mag"]) < hi]
        if not rs:
            continue
        line = f"mag {lo:2d}-{hi:2d} n={len(rs):3d}"
        for k in "ARDT":
            ms = [x for r in rs if (x := m(r, k))]
            if ms:
                frac = sum(x["snr"] >= 5 for x in ms) / len(ms)
                line += f"  {k} {frac:4.0%} ({len(ms)})"
        ds = [dmap[r["id"]] for r in rs if r["id"] in dmap]
        if ds:
            line += f"  A-T forced {sum(d >= 5 for d in ds) / len(ds):4.0%} ({len(ds)})"
        print(line)
    cpath = out / "controls.jsonl"
    if cpath.exists():
        dt = {
            c["id"]: c["DT"]
            for c in map(json.loads, cpath.read_text().splitlines())
            if c["DT"]["status"] == "measured"
        }

        def diff(a: dict[str, Any], b: dict[str, Any]) -> float:
            e = math.hypot(a["forced_flux_error"], b["forced_flux_error"])
            return (a["forced_flux"] - b["forced_flux"]) / e

        pairs = [
            (r, diff(r["A"], r["T"]), diff(r["D"], dt[r["id"]]))
            for r in ok
            if r["id"] in dt and m(r, "T") and m(r, "D")
        ]
        print("\nadded after the first results: differences with the image a day away")
        print("A - T  forced S/N", q([p[1] for p in pairs]))
        print("D - DT forced S/N", q([p[2] for p in pairs]))
        absd = sorted(abs(p[2]) for p in pairs)
        print("|D - DT| largest", [round(x, 1) for x in absd[-5:]])
        for cut in (3, 5, 10):
            fa = sum(p[1] >= cut for p in pairs) / len(pairs)
            fd = sum(p[2] >= cut for p in pairs) / len(pairs)
            print(f"  >= {cut:2d}: A-T {fa:4.0%}  D-DT {fd:4.0%}  (n={len(pairs)})")
        for lo, hi in bins:
            ps = [p for p in pairs if p[0].get("mag") and lo <= float(p[0]["mag"]) < hi]
            if ps:
                fa = sum(p[1] >= 5 for p in ps) / len(ps)
                fd = sum(p[2] >= 5 for p in ps) / len(ps)
                print(
                    f"  mag {lo:2d}-{hi:2d} n={len(ps):3d}  A-T>=5 {fa:4.0%}  D-DT>=5 {fd:4.0%}"
                )
        by_cam = defaultdict(list)
        for p in pairs:
            by_cam[p[0]["ccd"][0]].append(p)
        for cam, ps in sorted(by_cam.items()):
            print(
                f"  camera {cam} n={len(ps):3d}  A red. chi2 median "
                f"{statistics.median(p[0]['A']['reduced_chi2'] for p in ps):8.1f}"
                f"  A-T median {statistics.median(p[1] for p in ps):6.1f}"
                f"  D-DT median {statistics.median(p[2] for p in ps):6.1f}"
            )
    print("\nA at the search boundary, by magnitude")
    for lo, hi in bins:
        rs = [r for r in ok if r.get("mag") and lo <= float(r["mag"]) < hi]
        if rs:
            frac = sum("search_boundary" in r["A"]["flags"] for r in rs) / len(rs)
            print(f"  mag {lo:2d}-{hi:2d} n={len(rs):3d} {frac:4.0%}")
    print(
        "\nflags",
        Counter(f for r in ok for k in "ARDT" if (x := m(r, k)) for f in x["flags"]),
    )
    print("dquality nonzero (A)", sum(r["A"]["dquality"] != 0 for r in ok))
    for r in rows:
        for k in ("status", *"ARDT"):
            v = r.get(k)
            if isinstance(v, dict) and v.get("status") in ("error",):
                print("error", r["id"], k, v["error"][:150])
        if r["status"] in ("error", "no_image"):
            print(r["status"], r["id"], r.get("reason"), r.get("error", "")[:150])


if __name__ == "__main__":
    step, where = sys.argv[1], Path(sys.argv[2])
    {"probe": probe, "run": run, "controls": controls, "analyse": analyse}[step](where)

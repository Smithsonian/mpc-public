"""Hubble plan, validation step B3: trails injected at blank positions.

B1 and B2 measured bright known asteroids (median S/N about 150), so they
do not show how faint a trail can be found. B3 adds straight trails of
known flux to real _flc stamps at blank positions, and measures them.

Fixed before the live run (24 December 2026), before any exposure in it
was measured:

- Population: B2's blank positions where both B2 measurements (in A and
  in T) succeeded. Sample: 50 of them (all if fewer), drawn with
  random.Random(SEED), from the list sorted by trail ID.
- Injected trail, one per position: length drawn from 1, 2, 4 and 8
  arcsec and position angle uniform in [0, 180) degrees, with
  random.Random(SEED + trail number); centred on the blank position;
  a straight segment blurred by a circular Gaussian of the nominal width
  (0.85 pixel), that is, exactly the template shape. The flux is set by
  the injected S/N: S/N times the error of the forced fit of that
  template in A before injection, for S/N 0 (the null), 3, 5, 10 and 20.
  The pixel errors are not increased for the added light.
- Injection: in the study script only, the stamp that
  archcheck.imaging.hst reads from exposure A gets the trail added
  (the module's _stamp is wrapped). Nothing in the package changes.
- Measured, at each injected S/N:
  - measure_flc at the blank position with its defaults (max length 8
    arcsec, search 1 arcsec): the B1 measurement of a report;
  - forced_flc in A (with the injection) minus forced_flc in T (B2's
    other exposure, no injection), with the injected length and
    direction: the B2 difference.
- Reported without thresholds: by injected S/N and length, the
  distributions of measure_flc's S/N, width, length and offset from the
  injected centre; the fraction passing B1's width test (width >= 0.85
  pixel and S/N >= 10) with the centre within 0.3 arcsec; and the
  difference S/N with the fraction at least 5. S/N 0 gives the rate of
  each at the same positions with nothing added. Every position is
  reported, with its outcome.

Smoke test, outside the sample: trail AH10017 (exposure ib5t11e3q, its
blank position, and ib5t11e5q as T), before this design was committed.

Only public data are read: MAST. Usage, from the archcheck directory,
after B2's run, with its output in docs/validation/hst-b2:

    uv run python -I docs/validation/hst-b3/hst_b3.py run OUT_DIR
    uv run python -I docs/validation/hst-b3/hst_b3.py analyse OUT_DIR
"""

from __future__ import annotations

import json
import math
import random
import statistics
import sys
import time
import traceback
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
B1 = HERE.parent / "hst-b1"
B2 = HERE.parent / "hst-b2"
sys.path.insert(0, str(B1))

import hst_b1

from archcheck.imaging import hst
from archcheck.imaging.trail import NOMINAL_WIDTH_PX, trail_template

SEED = 20261226
N_SAMPLE = 50
LENGTHS = (1.0, 2.0, 4.0, 8.0)
LEVELS = (0.0, 3.0, 5.0, 10.0, 20.0)
WORKERS = 6
_ORIGINAL_STAMP = hst._stamp
_INJECT: dict[str, Any] = {}


def _injecting_stamp(op: Any, half: int) -> Any:
    """hst._stamp, with the current injection added to exposure A's stamp."""
    data, error, dq, off = _ORIGINAL_STAMP(op, half)
    inj = _INJECT.get(op.obs_id)
    if inj and inj["flux"] != 0:
        ends = [
            hst._sky_offset(inj["ra"], inj["dec"], inj["pa"], s * inj["length"] / 2)
            for s in (-1, 1)
        ]
        p1, p2 = (hst._pixel(op.wcs, ra, dec) for ra, dec in ends)
        c = hst._pixel(op.wcs, inj["ra"], inj["dec"])
        if p1 is None or p2 is None or c is None:
            raise RuntimeError("unusable WCS for the injection")
        length = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        angle = math.degrees(math.atan2(p2[1] - p1[1], p2[0] - p1[0])) % 180
        cx, cy = round(op.x), round(op.y)
        # The injection centre on the stamp, which is centred on (cx, cy).
        ux, uy = c[0] - cx + half, c[1] - cy + half
        ix, iy = round(ux), round(uy)
        k = trail_template(length, angle, NOMINAL_WIDTH_PX, dx=ux - ix, dy=uy - iy)
        h = k.shape[0] // 2
        n = data.shape[0]
        y0, y1, x0, x1 = iy - h, iy + h + 1, ix - h, ix + h + 1
        ky0, kx0 = max(0, -y0), max(0, -x0)
        ky1, kx1 = k.shape[0] - max(0, y1 - n), k.shape[1] - max(0, x1 - n)
        data = data.copy()
        data[max(0, y0) : min(n, y1), max(0, x0) : min(n, x1)] += (
            inj["flux"] * k[ky0:ky1, kx0:kx1]
        )
    return data, error, dq, off


def population() -> list[dict[str, Any]]:
    """B3's sample of B2's blank positions, with the injected trails."""
    rows = [json.loads(x) for x in (B2 / "results.jsonl").read_text().splitlines()]
    blanks = {
        r["id"]: r["blank_position"]
        for r in (
            json.loads(x) for x in (B1 / "results.jsonl").read_text().splitlines()
        )
    }
    ok = [
        r
        for r in rows
        if r.get("status") == "measured"
        and r.get("DA", {}).get("status") == "measured"
        and r.get("DT", {}).get("status") == "measured"
    ]
    ok.sort(key=lambda r: r["id"])
    chosen = random.Random(SEED).sample(ok, min(N_SAMPLE, len(ok)))
    out = []
    for r in sorted(chosen, key=lambda r: r["id"]):
        rng = random.Random(SEED + int(r["id"][2:]))
        out.append(
            {
                "id": r["id"],
                "A": r["A_exposure"],
                "T": r["T"]["obs_id"],
                "ra": blanks[r["id"]][0],
                "dec": blanks[r["id"]][1],
                "length": rng.choice(LENGTHS),
                "pa": rng.uniform(0.0, 180.0),
            }
        )
    return out


def run_one(item: dict[str, Any]) -> dict[str, Any]:
    """Every B3 measurement at one blank position."""
    t0 = time.time()
    hst._stamp = _injecting_stamp
    rec: dict[str, Any] = {**item, "levels": []}
    kw = {"length_arcsec": item["length"], "position_angle_deg": item["pa"]}
    try:
        _INJECT.clear()
        base = hst.forced_flc(item["A"], item["ra"], item["dec"], **kw)
        other = hst.forced_flc(item["T"], item["ra"], item["dec"], **kw)
        rec["base"] = base.model_dump()
        rec["other"] = other.model_dump()
        for level in LEVELS:
            flux = level * base.fit.flux_error
            _INJECT.clear()
            _INJECT[item["A"]] = {**item, "flux": flux}
            out: dict[str, Any] = {"level": level, "flux_e": flux}
            try:
                m = hst.measure_flc(item["A"], item["ra"], item["dec"])
                out["measure"] = {
                    "snr": m.fit.snr,
                    "width_px": m.fit.width_px,
                    "length_arcsec": m.length_arcsec,
                    "pa_deg": m.position_angle_deg,
                    "offset_arcsec": m.offset_arcsec,
                    "flags": list(m.fit.flags),
                }
            except Exception as exc:  # noqa: BLE001 - every failure is reported
                out["measure"] = {"error": f"{type(exc).__name__}: {exc}"}
            fa = hst.forced_flc(item["A"], item["ra"], item["dec"], **kw)
            out["forced_snr"] = fa.fit.snr
            out["difference_snr"] = hst.rate_difference_snr(fa, other)
            rec["levels"].append(out)
        rec["status"] = "measured"
    except Exception:  # noqa: BLE001 - every failure is reported
        rec["status"] = "error"
        rec["error"] = traceback.format_exc()[-600:]
    finally:
        _INJECT.clear()
    rec["seconds"] = round(time.time() - t0, 1)
    return rec


def run(out: Path) -> None:
    """Measure every sampled position, keeping those already done."""
    out.mkdir(parents=True, exist_ok=True)
    pop = population()
    (out / "sample.json").write_text(json.dumps(pop, indent=1))
    path = out / "results.jsonl"
    done = set()
    if path.exists():
        done = {json.loads(x)["id"] for x in path.read_text().splitlines()}
    todo = [p for p in pop if p["id"] not in done]
    with ProcessPoolExecutor(WORKERS) as pool, path.open("a") as f:
        for fut in as_completed([pool.submit(run_one, p) for p in todo]):
            rec = fut.result()
            f.write(json.dumps(rec) + "\n")
            f.flush()
            print(rec["id"], rec["status"], rec["seconds"], flush=True)


def recovered(m: dict[str, Any]) -> bool:
    """B1's width test, with the centre within 0.3 arcsec of the injection."""
    return (
        "error" not in m
        and m["width_px"] >= 0.85
        and m["snr"] >= 10
        and m["offset_arcsec"] <= 0.3
    )


def analyse(out: Path) -> None:
    """Print the summary tables used in docs/hst-validation.md."""
    rows = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
    print("positions", len(rows), Counter(r["status"] for r in rows))
    ok = [r for r in rows if r["status"] == "measured"]
    print("lengths", Counter(r["length"] for r in ok))
    print(
        "\nby injected S/N: measure_flc S/N and width (median), recovered,"
        " difference S/N (10th/50th/90th) and >= 5"
    )
    for level in LEVELS:
        ls = [lv for r in ok for lv in r["levels"] if lv["level"] == level]
        ms = [lv["measure"] for lv in ls if "error" not in lv["measure"]]
        ds = [lv["difference_snr"] for lv in ls]
        rec = sum(recovered(lv["measure"]) for lv in ls)
        print(
            f"  S/N {level:4.0f}: n={len(ls):3d}"
            f"  measure S/N {statistics.median(m['snr'] for m in ms):7.1f}"
            f"  width {statistics.median(m['width_px'] for m in ms):4.2f}"
            f"  recovered {rec / len(ls):4.0%}"
            f"  diff {hst_b1.quantiles(ds)}"
            f"  >=5 {sum(d >= 5 for d in ds) / len(ds):4.0%}"
            f"  errors {len(ls) - len(ms)}"
        )
    print("\nby length and injected S/N: recovered | difference >= 5")
    for length in LENGTHS:
        line = f"  {length:3.0f} arcsec"
        for level in LEVELS:
            ls = [
                lv
                for r in ok
                if r["length"] == length
                for lv in r["levels"]
                if lv["level"] == level
            ]
            if ls:
                a = sum(recovered(lv["measure"]) for lv in ls) / len(ls)
                b = sum(lv["difference_snr"] >= 5 for lv in ls) / len(ls)
                line += f"  {level:2.0f}: {a:4.0%}|{b:4.0%} (n={len(ls)})"
        print(line)
    print("\nforced S/N in A against injected S/N (median ratio, S/N >= 5)")
    ratios = [
        lv["forced_snr"] / lv["level"]
        for r in ok
        for lv in r["levels"]
        if lv["level"] >= 5
    ]
    print("  ", round(statistics.median(ratios), 3), hst_b1.quantiles(ratios))
    base = [r["base"]["fit"]["snr"] for r in ok]
    print("forced S/N in A with nothing added", hst_b1.quantiles(base))
    print(
        "measured length / injected length (S/N 20)",
        hst_b1.quantiles(
            [
                lv["measure"]["length_arcsec"] / r["length"]
                for r in ok
                for lv in r["levels"]
                if lv["level"] == 20 and "error" not in lv["measure"]
            ]
        ),
    )
    for r in rows:
        if r["status"] == "error":
            print("error", r["id"], r["error"][-200:].replace("\n", " "))
        for lv in r.get("levels", []):
            if "error" in lv["measure"]:
                print(
                    "measure error", r["id"], lv["level"], lv["measure"]["error"][:150]
                )


if __name__ == "__main__":
    step, where = sys.argv[1], Path(sys.argv[2])
    {"run": run, "analyse": analyse}[step](where)

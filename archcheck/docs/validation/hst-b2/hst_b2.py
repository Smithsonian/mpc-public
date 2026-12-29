"""Hubble plan, validation step B2: the same sky in another exposure.

B1 found that, in one exposure, S/N does not separate asteroids from blank
sky, and that requiring a fitted width of at least 0.85 pixel (with S/N at
least 10) keeps 88% of asteroids and 13% of blank positions. Those blank
positions are probably stars and galaxies. Does the difference with
another exposure of the same sky, after the asteroid has moved on, remove
them while keeping the asteroids?

Fixed before the live run (24 December 2026), before any exposure in it
was measured:

- Population: every trail B1 measured (146), with B1's exposure (A), its
  blank position and, from B1's geometry step, the Horizons chord: the
  straight line from the asteroid's position at the start of the
  exposure to its position at the end.
- Template: a straight trail along the Horizons chord (centre, length and
  position angle), of the nominal width (0.85 pixel), with no search
  (archcheck.imaging.hst.forced_flc). Not B1's fitted trail, which a
  cosmic ray took over in 12% of cases. The blank position gets the same
  length and direction, centred on it.
- Second exposure (T): from the exposures of the same visit (the same
  first 6 characters of the exposure name) in MAST's ObsCore, at
  calib_level 2, of the same instrument and the same em_min and em_max as
  A (the filter), other than A: the one nearest in time to A whose
  Horizons chord (start and end of that exposure) stays more than 1 arcsec
  from every point of A's chord. If the position is off its CCDs, or its
  header filter differs from A's, the next one in time order. If none,
  the trail has no T, and is reported as such.
- Measured: forced_flc in A and in T, at the asteroid's chord and at the
  blank position. Reported as rates (electrons per second) and as the
  difference S/N, (A - T) / combined error (rate_difference_snr).
- Reported without thresholds: the distributions of A - T for asteroids
  and D - DT for blank positions, by chord length (as B1: under 4, 4-8,
  8-15, 15 and over arcsec), and for the asteroids and blank positions
  that pass B1's width test. Also whether the asteroid's chord in T
  passes within 1 arcsec of the blank position. Every trail is reported,
  with its outcome.

Smoke test, outside the sample: trail AH10017 (exposure ib5t11e3q, its
blank position, and ib5t11e5q as T), before this design was committed.

Only public data are read: MAST and JPL Horizons. Usage, from the
archcheck directory, with B1's data in docs/validation/hst-b1:

    uv run python -I docs/validation/hst-b2/hst_b2.py probe OUT_DIR
    uv run python -I docs/validation/hst-b2/hst_b2.py run OUT_DIR
    uv run python -I docs/validation/hst-b2/hst_b2.py analyse OUT_DIR
"""

from __future__ import annotations

import json
import math
import sys
import time
import traceback
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
B1 = HERE.parent / "hst-b1"
sys.path.insert(0, str(B1))

import hst_b1

from archcheck.imaging.hst import forced_flc, rate_difference_snr

CLEAR_ARCSEC = 1.0
WORKERS = 6
BINS = [(0, 4), (4, 8), (8, 15), (15, 1e9)]


def b1_data() -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    """B1's sample, results and geometry."""
    sample = {
        p["kruk"]["ObjectID"]: p for p in json.loads((B1 / "sample.json").read_text())
    }
    results = [json.loads(x) for x in (B1 / "results.jsonl").read_text().splitlines()]
    geometry = json.loads((B1 / "geometry.json").read_text())
    return sample, results, geometry


def tangent(ra: float, dec: float, ra0: float, dec0: float) -> tuple[float, float]:
    """Offsets east and north of (ra0, dec0), in arcsec (small angles)."""
    east = ((ra - ra0 + 180) % 360 - 180) * math.cos(math.radians(dec0)) * 3600
    return east, (dec - dec0) * 3600


def segment_distance(
    a: tuple[tuple[float, float], tuple[float, float]],
    b: tuple[tuple[float, float], tuple[float, float]],
) -> float:
    """Shortest distance between two plane segments (no crossing assumed)."""

    def point_seg(p: tuple[float, float], s: tuple[tuple[float, float], ...]) -> float:
        (x0, y0), (x1, y1) = s
        dx, dy = x1 - x0, y1 - y0
        n = dx * dx + dy * dy
        t = (
            0.0
            if n == 0
            else max(0.0, min(1.0, ((p[0] - x0) * dx + (p[1] - y0) * dy) / n))
        )
        return math.hypot(p[0] - x0 - t * dx, p[1] - y0 - t * dy)

    def cross(
        o: tuple[float, float], p: tuple[float, float], q: tuple[float, float]
    ) -> float:
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    (p1, p2), (q1, q2) = a, b
    d1, d2 = cross(q1, q2, p1), cross(q1, q2, p2)
    d3, d4 = cross(p1, p2, q1), cross(p1, p2, q2)
    if d1 * d2 < 0 and d3 * d4 < 0:
        return 0.0
    return min(point_seg(p1, b), point_seg(p2, b), point_seg(q1, a), point_seg(q2, a))


def chord_ends(g: dict[str, Any]) -> tuple[tuple[float, float], tuple[float, float]]:
    """Ends of a chord, as sky positions."""
    ra, dec = g["chord_centre_deg"]
    half = g["chord_arcsec"] / 2
    return (
        hst_b1.offset_position(ra, dec, g["chord_pa_deg"], half),
        hst_b1.offset_position(ra, dec, g["chord_pa_deg"] + 180, half),
    )


def visit(obs_id: str) -> list[dict[str, str]]:
    """Every exposure of a visit in ObsCore, one row each."""
    rows = hst_b1.tap(
        "SELECT obs_id, instrument_name, t_min, t_exptime, em_min, em_max"
        " FROM ivoa.obscore WHERE obs_collection = 'HST' AND calib_level = 2"
        f" AND obs_id LIKE '{obs_id[:6]}%'"
    )
    unique = {r["obs_id"]: r for r in rows if len(r["obs_id"]) == 9}
    return [unique[k] for k in sorted(unique)]


def plan_one(item: dict[str, Any]) -> dict[str, Any]:
    """The candidates for T, in time order, with the asteroid's chord in each."""
    p, g = item["sample"], item["geometry"]
    a_id = p["exposure"]
    rows = visit(a_id)
    (a_row,) = [r for r in rows if r["obs_id"] == a_id]
    ra0, dec0 = g["chord_centre_deg"]
    a_seg = tuple(tangent(ra, dec, ra0, dec0) for ra, dec in chord_ends(g))
    blank = tangent(*item["blank"], ra0, dec0)
    a_mid = p["t_min"] + p["exptime_s"] / 2 / 86400
    cands = []
    for r in rows:
        if (
            r["obs_id"] == a_id
            or r["instrument_name"] != a_row["instrument_name"]
            or (r["em_min"], r["em_max"]) != (a_row["em_min"], a_row["em_max"])
            or not float(r["t_exptime"]) > 0
        ):
            continue
        t0 = float(r["t_min"])
        t1 = t0 + float(r["t_exptime"]) / 86400
        cands.append((abs((t0 + t1) / 2 - a_mid), r["obs_id"], t0, t1))
    out = []
    for _, obs_id, t0, t1 in sorted(cands):
        ends = [hst_b1.horizons(p["kruk"]["IdentObj"], t) for t in (t0, t1)]
        seg = tuple(tangent(e["ra_deg"], e["dec_deg"], ra0, dec0) for e in ends)
        d = segment_distance(a_seg, seg)  # type: ignore[arg-type]
        out.append(
            {
                "obs_id": obs_id,
                "t_min": t0,
                "dt_days": (t0 + t1) / 2 - a_mid,
                "chord_distance_arcsec": d,
                "blank_distance_arcsec": segment_distance((blank, blank), seg),  # type: ignore[arg-type]
                "clear": d > CLEAR_ARCSEC,
            }
        )
        time.sleep(0.2)
        # Keep up to 3 clear candidates, in case one is off the CCD.
        if sum(c["clear"] for c in out) >= 3:
            break
    return {"id": item["id"], "visit_size": len(rows), "candidates": out}


def items() -> list[dict[str, Any]]:
    """Every trail B1 measured, with its sample, geometry and blank."""
    sample, results, geometry = b1_data()
    out = []
    for r in results:
        if r.get("A", {}).get("status") != "measured":
            continue
        out.append(
            {
                "id": r["id"],
                "sample": sample[r["id"]],
                "geometry": geometry[r["id"]],
                "blank": r["blank_position"],
                "b1": r,
            }
        )
    return out


def probe(out: Path) -> None:
    """Choose the candidates for T for every trail B1 measured."""
    out.mkdir(parents=True, exist_ok=True)
    plans = []
    for item in items():
        try:
            plans.append(plan_one(item))
        except Exception as exc:  # noqa: BLE001 - every failure is reported
            plans.append({"id": item["id"], "error": f"{type(exc).__name__}: {exc}"})
        c = plans[-1].get("candidates", [])
        print(item["id"], len(c), sum(x["clear"] for x in c), flush=True)
    (out / "plan.json").write_text(json.dumps(plans, indent=1))


def forced(obs_id: str, ra: float, dec: float, g: dict[str, Any]) -> dict[str, Any]:
    """forced_flc along the chord at one position, with failures recorded."""
    try:
        f = forced_flc(
            obs_id,
            ra,
            dec,
            length_arcsec=g["chord_arcsec"],
            position_angle_deg=g["chord_pa_deg"],
        )
    except ValueError as exc:
        return {"status": "off_ccd", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - every failure is reported
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
    return {"status": "measured", **f.model_dump()}


def snr_of(a: dict[str, Any], b: dict[str, Any]) -> float:
    """The difference S/N of two recorded forced measurements."""
    from archcheck.imaging.hst import HstForced

    keep = HstForced.model_fields
    fa = HstForced(**{k: v for k, v in a.items() if k in keep})
    fb = HstForced(**{k: v for k, v in b.items() if k in keep})
    return rate_difference_snr(fa, fb)


def run_one(job: tuple[dict[str, Any], dict[str, Any]]) -> dict[str, Any]:
    """Every B2 measurement of one trail."""
    item, plan = job
    t0 = time.time()
    g = item["geometry"]
    a_id = item["sample"]["exposure"]
    ra, dec = g["chord_centre_deg"]
    rec: dict[str, Any] = {"id": item["id"], "A_exposure": a_id}
    try:
        rec["AA"] = forced(a_id, ra, dec, g)
        rec["DA"] = forced(a_id, *item["blank"], g)
        rec["T_tried"] = []
        for c in (c for c in plan.get("candidates", []) if c["clear"]):
            at = forced(c["obs_id"], ra, dec, g)
            rec["T_tried"].append({"obs_id": c["obs_id"], "status": at["status"]})
            if at["status"] != "measured":
                continue
            if (
                rec["AA"]["status"] == "measured"
                and at["filters"] != rec["AA"]["filters"]
            ):
                rec["T_tried"][-1]["status"] = "other_filter"
                continue
            rec["T"] = c
            rec["AT"] = at
            rec["DT"] = forced(c["obs_id"], *item["blank"], g)
            break
        rec["status"] = "measured" if "T" in rec else "no_T"
    except Exception:  # noqa: BLE001 - every failure is reported
        rec["status"] = "error"
        rec["error"] = traceback.format_exc()[-600:]
    rec["seconds"] = round(time.time() - t0, 1)
    return rec


def run(out: Path) -> None:
    """Measure every trail, keeping those already done."""
    plans = {p["id"]: p for p in json.loads((out / "plan.json").read_text())}
    path = out / "results.jsonl"
    done = set()
    if path.exists():
        done = {json.loads(x)["id"] for x in path.read_text().splitlines()}
    jobs = [(i, plans[i["id"]]) for i in items() if i["id"] not in done]
    with ProcessPoolExecutor(WORKERS) as pool, path.open("a") as f:
        for fut in as_completed([pool.submit(run_one, j) for j in jobs]):
            rec = fut.result()
            f.write(json.dumps(rec) + "\n")
            f.flush()
            print(rec["id"], rec["status"], rec.get("T", {}).get("obs_id"), flush=True)


def width_pass(m: dict[str, Any]) -> bool:
    """B1's width test: fitted width >= 0.85 pixel and S/N >= 10."""
    return (
        m.get("status") == "measured"
        and m["fit"]["width_px"] >= 0.85
        and m["fit"]["snr"] >= 10
    )


def analyse(out: Path) -> None:
    """Print the summary tables used in docs/hst-validation.md."""
    rows = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
    plans = {p["id"]: p for p in json.loads((out / "plan.json").read_text())}
    by_item = {i["id"]: i for i in items()}
    print("trails", len(rows), Counter(r["status"] for r in rows))
    print(
        "no clear candidate in the visit",
        sum(
            not any(c["clear"] for c in plans[r["id"]].get("candidates", []))
            for r in rows
        ),
    )
    print(
        "T tried statuses",
        Counter(t["status"] for r in rows for t in r.get("T_tried", [])),
    )
    ast, blk = [], []
    for r in rows:
        if r["status"] != "measured":
            continue
        g = by_item[r["id"]]["geometry"]
        b1 = by_item[r["id"]]["b1"]
        if r["AA"]["status"] == "measured" and r["AT"]["status"] == "measured":
            ast.append((r, g, b1, snr_of(r["AA"], r["AT"])))
        if (
            r["DA"]["status"] == "measured"
            and r.get("DT", {}).get("status") == "measured"
        ):
            blk.append((r, g, b1, snr_of(r["DA"], r["DT"])))
    print("pairs: asteroid", len(ast), "blank", len(blk))
    print("\nquantity (10th, 50th, 90th percentile)")
    print(
        "A forced S/N in A    ",
        hst_b1.quantiles([x[0]["AA"]["fit"]["snr"] for x in ast]),
    )
    print(
        "A forced S/N in T    ",
        hst_b1.quantiles([x[0]["AT"]["fit"]["snr"] for x in ast]),
    )
    print("A - T                ", hst_b1.quantiles([x[3] for x in ast]))
    print(
        "D forced S/N in A    ",
        hst_b1.quantiles([x[0]["DA"]["fit"]["snr"] for x in blk]),
    )
    print("D - DT               ", hst_b1.quantiles([x[3] for x in blk]))
    print(
        "|D - DT| largest     ",
        [round(v, 1) for v in sorted(abs(x[3]) for x in blk)[-6:]],
    )
    print(
        "T minus A (days)     ",
        hst_b1.quantiles([x[0]["T"]["dt_days"] * 24 * 60 for x in ast]),
        "(minutes)",
    )

    def frac(xs: list[float], cut: float) -> str:
        return (
            f"{sum(v >= cut for v in xs) / len(xs):4.0%} ({len(xs)})"
            if xs
            else "  -  (0)"
        )

    print("\nfraction >= 3, 5, 10")
    for name, xs in (("A - T", [x[3] for x in ast]), ("D - DT", [x[3] for x in blk])):
        print(f"  {name:7}", "  ".join(frac(xs, c) for c in (3, 5, 10)))
    print("\nby chord length (A - T >= 5 | D - DT >= 5)")
    for lo, hi in BINS:
        a = [x[3] for x in ast if lo <= x[1]["chord_arcsec"] < hi]
        d = [x[3] for x in blk if lo <= x[1]["chord_arcsec"] < hi]
        print(
            f"  {lo:>2}-{hi if hi < 1e9 else 'up':>3} arcsec  {frac(a, 5)}  |  {frac(d, 5)}"
        )
    print("\nB1's width test, in A (fitted width >= 0.85 px and S/N >= 10)")
    wa = [x for x in ast if width_pass(x[2]["A"])]
    wb = [x for x in blk if width_pass(x[2]["blank_A"])]
    print(
        f"  asteroids passing: {len(wa)} of {len(ast)};  A - T >= 5 among them {frac([x[3] for x in wa], 5)}"
    )
    print(
        f"  blank passing:     {len(wb)} of {len(blk)};  D - DT >= 5 among them {frac([x[3] for x in wb], 5)}"
    )
    for x in wb:
        print(
            f"    {x[0]['id']} D-DT {x[3]:7.1f}  DA {x[0]['DA']['fit']['snr']:7.1f}  DT {x[0]['DT']['fit']['snr']:7.1f}"
        )
    both_a = sum(width_pass(x[2]["A"]) and x[3] >= 5 for x in ast)
    both_b = sum(width_pass(x[2]["blank_A"]) and x[3] >= 5 for x in blk)
    print(
        f"  width test and difference >= 5: asteroids {both_a}/{len(ast)}, blank {both_b}/{len(blk)}"
    )
    near = [x for x in blk if x[0]["T"]["blank_distance_arcsec"] <= 1.0]
    print("\nasteroid passes within 1 arcsec of the blank position in T:", len(near))
    for r in rows:
        if r["status"] == "error":
            print("error", r["id"], r["error"][-200:].replace("\n", " "))
        for k in ("AA", "AT", "DA", "DT"):
            if r.get(k, {}).get("status") == "error":
                print("error", r["id"], k, r[k]["error"][:150])


if __name__ == "__main__":
    step, where = sys.argv[1], Path(sys.argv[2])
    {"probe": probe, "run": run, "analyse": analyse}[step](where)

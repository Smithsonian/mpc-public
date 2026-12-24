"""Hubble plan, validation step B1: known asteroids, and blank sky.

Does the diagnostic trail measurement (archcheck.imaging.hst.measure_flc)
find known asteroids at the positions an ephemeris predicts, and how often
does it find a "trail" at positions with no asteroid?

Fixed before the live run (24 December 2026):

- Population: every trail in Kruk et al. (2022, A&A 661, A85, VizieR
  J/A+A/661/A85, table A1) identified with a numbered asteroid, on ACS/WFC
  or WFC3/UVIS: 452 trails of 294 asteroids, 2002-2021. Kruk et al. found
  and identified the trails; nothing in this study chose them.
- Sample: 150 trails drawn with random.Random(SEED).sample from those
  rows, sorted by Kruk et al.'s trail ID (ObjectID, AHnnnnn). In each, one
  exposure is drawn, with random.Random(SEED + nnnnn), from the exposures of the
  composite image that started within the trail's interval
  (MJDsTrail to MJDeTrail), from MAST's ObsCore (calib_level 2).
- Truth: JPL Horizons, observer 500@-48 (Hubble), astrometric ICRF RA and
  Dec at the exposure's mid-time t_min + t_exptime / 2 (UTC), with the
  rates on the sky and the 3-sigma ephemeris uncertainty. The predicted
  trail length is the rate times t_exptime, and its position angle is the
  direction of motion, east of north. No position or time from Kruk et
  al. is used as truth.
- Measurement A: measure_flc at the Horizons position, with its defaults
  (max_length_arcsec 8, search_arcsec 1). This is what the prototype does
  with a report that gives only a position and a time.
- Measurement B: only where the predicted length is over 6 arcsec,
  measure_flc with max_length_arcsec = min(30, 1.5 * predicted length).
  This stands in for a length budget taken from the submitter's own
  tracklet rate, which archcheck may use; it is not available from one
  position alone.
- Blank sky: for each exposure, one position 20 arcsec from the Horizons
  position, perpendicular to the predicted motion, on a side drawn with
  the same generator; if that is off both CCDs, the other side. Measured
  as A, and as B with the same length budget where B was run.
- Reported, without thresholds: for asteroids and blank positions, the
  distributions of S/N, offset from the given position, length, position
  angle, flags and SEP shape; for asteroids, the fitted length and angle
  against the prediction. By predicted length, instrument, magnitude
  (Obsmag from Kruk et al.) and decade.
- Every sampled trail is reported, with its outcome. Errors, missing
  exposures and positions off the CCDs are counted, not dropped.

The blank positions are not checked for stars or galaxies: they measure
the rate of significant signal at a position with no known asteroid,
which is what a false report would meet. Thresholds are for later, and
for the MPC to decide (plan, section 5).

Only public data are read: VizieR (CfA mirror), MAST and JPL Horizons.
Usage, from the archcheck directory:

    uv run python -I docs/validation/hst-b1/hst_b1.py probe OUT_DIR
    uv run python -I docs/validation/hst-b1/hst_b1.py run OUT_DIR [WORKERS]
    uv run python -I docs/validation/hst-b1/hst_b1.py geometry OUT_DIR
    uv run python -I docs/validation/hst-b1/hst_b1.py analyse OUT_DIR

probe saves the catalogue, the sample, the exposures and the Horizons
predictions (a few MB). run appends one line per trail to results.jsonl
and skips trails already done, so it can be restarted.

Added after the first results (24 December 2026), not part of the design
fixed above: geometry asks Horizons for the position at the start and end
of each measured exposure. The straight line between them (the chord) is
the trail a straight template can match, and the distance from the
mid-time position to the chord's centre measures how curved the trail is.
Hubble's orbital motion curves the trails of nearby objects. analyse then
also compares the fits with the chord, and reports the fitted width.
"""

from __future__ import annotations

import csv
import io
import json
import math
import random
import sys
import time
import traceback
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import requests

SEED = 20261224
N_SAMPLE = 150
VIZIER = "https://vizier.cfa.harvard.edu/viz-bin/asu-tsv"
CATALOGUE = "J/A+A/661/A85/tablea1"
TAP = "https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync"
HORIZONS = "https://ssd.jpl.nasa.gov/api/horizons.api"
INSTRUMENTS = {"ACS/WFC", "WFC3/UVIS"}
BLANK_ARCSEC = 20.0
B_MIN_ARCSEC = 6.0
B_MAX_ARCSEC = 30.0
TIMEOUT = 300


# --- probe ---------------------------------------------------------------


def get(url: str, params: dict[str, str]) -> requests.Response:
    """A GET, tried three times on a timeout or a dropped connection."""
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT)
            r.raise_for_status()
            return r
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 2:
                raise
            time.sleep(30 * (attempt + 1))
    raise AssertionError("unreachable")


def catalogue() -> list[dict[str, str]]:
    """Every row of Kruk et al. (2022) table A1, as strings."""
    r = get(VIZIER, {"-source": CATALOGUE, "-out.max": "unlimited", "-out.all": ""})
    lines = [x for x in r.text.splitlines() if x.strip() and not x.startswith("#")]
    header = lines[0].split("\t")
    # lines[1] holds units and lines[2] dashes.
    return [
        dict(zip(header, (v.strip() for v in line.split("\t")), strict=True))
        for line in lines[3:]
    ]


def population(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """The rows with a numbered asteroid, on ACS/WFC or WFC3/UVIS."""
    return sorted(
        (r for r in rows if r["IdentObj"].isdigit() and r["Inst"] in INSTRUMENTS),
        key=lambda r: r["ObjectID"],
    )


def tap(query: str) -> list[dict[str, str]]:
    """Rows from a synchronous ADQL query to MAST's ObsCore."""
    r = get(
        TAP, {"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv", "QUERY": query}
    )
    return list(csv.DictReader(io.StringIO(r.text)))


def members(row: dict[str, str]) -> list[dict[str, str]]:
    """The composite's exposures that started within the trail's interval."""
    prefix = row["HSTobsID"][:6].lower()
    if not prefix.isalnum():
        raise ValueError(f"unexpected HSTobsID {row['HSTobsID']!r}")
    start = float(row["MJDsTrail"]) - 2e-5
    end = float(row["MJDeTrail"])
    found = tap(
        "SELECT obs_id, instrument_name, t_min, t_max, t_exptime FROM ivoa.obscore"
        " WHERE obs_collection = 'HST' AND calib_level = 2"
        f" AND obs_id LIKE '{prefix}%' AND t_min >= {start} AND t_min <= {end}"
    )
    # ObsCore holds one row per product of an exposure: keep one each.
    unique = {m["obs_id"]: m for m in found if m["instrument_name"] == row["Inst"]}
    return [unique[k] for k in sorted(unique)]


def horizons(number: str, mjd_utc: float) -> dict[str, float]:
    """Astrometric RA/Dec, rates and 3-sigma uncertainty as seen from Hubble."""
    r = get(
        HORIZONS,
        {
            "format": "json",
            "COMMAND": f"'{number};'",
            "OBJ_DATA": "NO",
            "MAKE_EPHEM": "YES",
            "EPHEM_TYPE": "OBSERVER",
            "CENTER": "'500@-48'",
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
        "jd_utc": float(v[0]),
        "ra_deg": float(v[3]),
        "dec_deg": float(v[4]),
        "dra_cosd_arcsec_per_hr": float(v[5]),
        "ddec_arcsec_per_hr": float(v[6]),
        "ra_3sigma_arcsec": float(v[7]) if v[7] not in ("n.a.", "") else math.nan,
        "dec_3sigma_arcsec": float(v[8]) if v[8] not in ("n.a.", "") else math.nan,
    }


def probe(out: Path) -> None:
    """Save the catalogue, and the sample with exposures and predictions."""
    out.mkdir(parents=True, exist_ok=True)
    rows = catalogue()
    (out / "catalogue.json").write_text(json.dumps(rows))
    pop = population(rows)
    print(len(rows), "catalogue rows;", len(pop), "numbered, ACS/WFC or WFC3/UVIS")
    sample = sorted(
        random.Random(SEED).sample(pop, N_SAMPLE), key=lambda r: r["ObjectID"]
    )
    planned = []
    for row in sample:
        item: dict = {"kruk": row}
        try:
            found = members(row)
            item["members"] = [m["obs_id"] for m in found]
            if not found:
                item["outcome"] = "no_exposure"
            else:
                rng = random.Random(SEED + int(row["ObjectID"][2:]))
                m = rng.choice(found)
                exptime = float(m["t_exptime"])
                mid = float(m["t_min"]) + exptime / 2 / 86400
                eph = horizons(row["IdentObj"], mid)
                rate = math.hypot(
                    eph["dra_cosd_arcsec_per_hr"], eph["ddec_arcsec_per_hr"]
                )
                item.update(
                    exposure=m["obs_id"],
                    t_min=float(m["t_min"]),
                    exptime_s=exptime,
                    mid_mjd_utc=mid,
                    horizons=eph,
                    predicted_length_arcsec=rate * exptime / 3600,
                    predicted_pa_deg=math.degrees(
                        math.atan2(
                            eph["dra_cosd_arcsec_per_hr"], eph["ddec_arcsec_per_hr"]
                        )
                    )
                    % 180,
                    blank_side=rng.choice((1, -1)),
                )
        except Exception as exc:  # noqa: BLE001 - recorded, never dropped
            item["outcome"] = "probe_error"
            item["error"] = f"{type(exc).__name__}: {exc}"
        planned.append(item)
        print(
            row["ObjectID"],
            row["IdentObj"],
            item.get("exposure"),
            item.get("outcome", ""),
        )
        time.sleep(0.2)
    (out / "sample.json").write_text(json.dumps(planned, indent=1))


# --- run -----------------------------------------------------------------


def offset_position(
    ra: float, dec: float, pa_deg: float, arcsec: float
) -> tuple[float, float]:
    """The position arcsec away at position angle pa_deg (east of north)."""
    d = math.radians(arcsec / 3600)
    pa = math.radians(pa_deg)
    ra0, dec0 = math.radians(ra), math.radians(dec)
    dec1 = math.asin(
        math.sin(dec0) * math.cos(d) + math.cos(dec0) * math.sin(d) * math.cos(pa)
    )
    ra1 = ra0 + math.atan2(
        math.sin(pa) * math.sin(d) * math.cos(dec0),
        math.cos(d) - math.sin(dec0) * math.sin(dec1),
    )
    return math.degrees(ra1) % 360, math.degrees(dec1)


def measure(obs_id: str, ra: float, dec: float, max_length: float) -> dict:
    """One measure_flc call, with any failure recorded as data."""
    from archcheck.imaging.hst import measure_flc

    t = time.time()
    try:
        m = measure_flc(obs_id, ra, dec, max_length_arcsec=max_length)
    except ValueError as exc:
        if "not on either CCD" in str(exc):
            return {"status": "off_ccd", "seconds": time.time() - t}
        return {"status": "error", "error": f"ValueError: {exc}"}
    except Exception as exc:  # noqa: BLE001 - recorded, never dropped
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
    d = m.model_dump(mode="json")
    d["status"] = "measured"
    d["seconds"] = round(time.time() - t, 1)
    d["max_length_arcsec"] = max_length
    return d


def run_one(item: dict) -> dict:
    """Measurements A, B and blank sky for one sampled trail."""
    out = {"id": item["kruk"]["ObjectID"], "number": item["kruk"]["IdentObj"]}
    if "exposure" not in item:
        out["outcome"] = item.get("outcome", "probe_error")
        return out
    try:
        obs = item["exposure"]
        ra, dec = item["horizons"]["ra_deg"], item["horizons"]["dec_deg"]
        length = item["predicted_length_arcsec"]
        out["A"] = measure(obs, ra, dec, 8.0)
        b_len = None
        if length > B_MIN_ARCSEC:
            b_len = min(B_MAX_ARCSEC, 1.5 * length)
            out["B"] = measure(obs, ra, dec, b_len)
        side = item["blank_side"]
        for s in (side, -side):
            bra, bdec = offset_position(
                ra, dec, item["predicted_pa_deg"] + 90 * s, BLANK_ARCSEC
            )
            blank = measure(obs, bra, bdec, 8.0)
            if blank["status"] != "off_ccd":
                break
        out["blank_position"] = [bra, bdec]
        out["blank_A"] = blank
        if b_len is not None and blank["status"] == "measured":
            out["blank_B"] = measure(obs, bra, bdec, b_len)
        out["outcome"] = "run"
    except Exception:  # noqa: BLE001 - recorded, never dropped
        out["outcome"] = "run_error"
        out["error"] = traceback.format_exc(limit=3)
    return out


def run(out: Path, workers: int) -> None:
    """Measure every sampled trail not yet in results.jsonl."""
    planned = json.loads((out / "sample.json").read_text())
    path = out / "results.jsonl"
    done = set()
    if path.exists():
        done = {json.loads(x)["id"] for x in path.read_text().splitlines()}
    todo = [p for p in planned if p["kruk"]["ObjectID"] not in done]
    print(len(todo), "to run with", workers, "workers")
    with ProcessPoolExecutor(workers) as pool, path.open("a") as f:
        futures = [pool.submit(run_one, p) for p in todo]
        for fut in as_completed(futures):
            res = fut.result()
            f.write(json.dumps(res) + "\n")
            f.flush()
            a = res.get("A", {})
            print(
                res["id"],
                res["number"],
                res["outcome"],
                a.get("status"),
                a.get("fit", {}).get("snr"),
                a.get("offset_arcsec"),
            )


# --- geometry (added after the first results) ---------------------------


def geometry(out: Path) -> None:
    """Save each measured exposure's chord and curvature, from Horizons."""
    planned = {
        p["kruk"]["ObjectID"]: p for p in json.loads((out / "sample.json").read_text())
    }
    results = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
    found = {}
    for res in results:
        if res.get("A", {}).get("status") != "measured":
            continue
        p = planned[res["id"]]
        mid = p["horizons"]
        cosd = math.cos(math.radians(mid["dec_deg"]))
        ends = []
        for t in (p["t_min"], p["t_min"] + p["exptime_s"] / 86400):
            e = horizons(p["kruk"]["IdentObj"], t)
            ends.append(
                (
                    (e["ra_deg"] - mid["ra_deg"]) * cosd * 3600,
                    (e["dec_deg"] - mid["dec_deg"]) * 3600,
                )
            )
        (x0, y0), (x1, y1) = ends
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        found[res["id"]] = {
            "chord_arcsec": math.dist(ends[0], ends[1]),
            "chord_pa_deg": math.degrees(math.atan2(x1 - x0, y1 - y0)) % 180,
            "mid_to_chord_centre_arcsec": math.hypot(cx, cy),
            "chord_centre_deg": [
                mid["ra_deg"] + cx / 3600 / cosd,
                mid["dec_deg"] + cy / 3600,
            ],
        }
        time.sleep(0.2)
    (out / "geometry.json").write_text(json.dumps(found, indent=1))
    print(len(found), "exposures")


def separation_arcsec(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    """Small-angle separation of two nearby positions, in arcsec."""
    return math.hypot((ra1 - ra2) * math.cos(math.radians(dec1)), dec1 - dec2) * 3600


def analyse_geometry(out: Path, planned: dict, results: list[dict]) -> None:
    """Compare the fits with the chord, and the widths with blank sky."""
    path = out / "geometry.json"
    if path.exists():
        geo = json.loads(path.read_text())
        by_id = {r["id"]: r for r in results}
        print("\nAgainst the chord (added after the first results), by chord length")
        print(
            "| chord | set | n | mid-time to chord centre | fitted / chord "
            "| offset from mid-time | offset from chord centre |"
        )
        for lo, hi, name in (
            (0, 4, "< 4"),
            (4, 8, "4-8"),
            (8, 15, "8-15"),
            (15, 1e9, ">= 15"),
        ):
            ids = [i for i in geo if lo <= geo[i]["chord_arcsec"] < hi]
            for key in ("A", "B"):
                m = [
                    i for i in ids if by_id[i].get(key, {}).get("status") == "measured"
                ]
                if not m:
                    continue
                fits = [by_id[i][key] for i in m]
                g = [geo[i] for i in m]
                print(
                    f"| {name} | {key} | {len(m)} | "
                    + quantiles([x["mid_to_chord_centre_arcsec"] for x in g])
                    + " | "
                    + quantiles(
                        [
                            f["length_arcsec"] / x["chord_arcsec"]
                            for f, x in zip(fits, g, strict=True)
                        ]
                    )
                    + " | "
                    + quantiles([f["offset_arcsec"] for f in fits])
                    + " | "
                    + quantiles(
                        [
                            separation_arcsec(
                                f["fitted_ra_deg"],
                                f["fitted_dec_deg"],
                                *x["chord_centre_deg"],
                            )
                            for f, x in zip(fits, g, strict=True)
                        ]
                    )
                    + " |"
                )
    print("\nFitted width (pixels), measurement A")
    for key in ("A", "blank_A"):
        m = [r[key] for r in results if r.get(key, {}).get("status") == "measured"]
        print(
            key, len(m), dict(sorted(Counter(f["fit"]["width_px"] for f in m).items()))
        )
    print("| width >= | S/N >= | asteroids | blank |")
    a = [r["A"] for r in results if r.get("A", {}).get("status") == "measured"]
    b = [
        r["blank_A"]
        for r in results
        if r.get("blank_A", {}).get("status") == "measured"
    ]
    for w in (0.6, 0.85, 1.2):
        for t in (5, 10):
            fa = sum(f["fit"]["width_px"] >= w and f["fit"]["snr"] >= t for f in a)
            fb = sum(f["fit"]["width_px"] >= w and f["fit"]["snr"] >= t for f in b)
            print(f"| {w} | {t} | {fa / len(a):.2f} | {fb / len(b):.2f} |")


# --- analyse -------------------------------------------------------------


def quantiles(xs: list[float]) -> str:
    """The 10th, 50th and 90th percentiles, as text."""
    if not xs:
        return "-"
    xs = sorted(xs)
    q = [xs[min(len(xs) - 1, int(p * len(xs)))] for p in (0.1, 0.5, 0.9)]
    return f"{q[0]:.3g} / {q[1]:.3g} / {q[2]:.3g}"


def length_bin(x: float) -> str:
    """The predicted-length bin, in arcsec."""
    for edge, name in ((2, "< 2"), (4, "2-4"), (8, "4-8"), (15, "8-15")):
        if x < edge:
            return name
    return ">= 15"


def angle_diff(a: float, b: float) -> float:
    """The difference between two position angles, modulo 180 degrees."""
    d = abs(a - b) % 180
    return min(d, 180 - d)


def analyse(out: Path) -> None:
    """Print the summary tables for the validation record."""
    planned = {
        p["kruk"]["ObjectID"]: p for p in json.loads((out / "sample.json").read_text())
    }
    results = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
    print(f"{len(planned)} sampled, {len(results)} with results")
    print("Outcomes:", dict(Counter(r["outcome"] for r in results)))
    for key in ("A", "B", "blank_A", "blank_B"):
        print(key, dict(Counter(r[key]["status"] for r in results if key in r)))

    print("\nS/N thresholds: fraction of measured positions at or above")
    print("| set | n | S/N >= 3 | >= 5 | >= 7 | >= 10 | S/N 10/50/90% |")
    for key in ("A", "blank_A", "B", "blank_B"):
        snr = [
            r[key]["fit"]["snr"]
            for r in results
            if r.get(key, {}).get("status") == "measured"
        ]
        if snr:
            frac = [sum(s >= t for s in snr) / len(snr) for t in (3, 5, 7, 10)]
            print(
                f"| {key} | {len(snr)} | "
                + " | ".join(f"{f:.2f}" for f in frac)
                + f" | {quantiles(snr)} |"
            )

    print("\nAsteroids, measurement A, by predicted length (arcsec)")
    print(
        "| length | n | S/N 10/50/90% | offset arcsec 10/50/90% "
        "| fitted/predicted length | angle error deg |"
    )
    groups = defaultdict(list)
    for r in results:
        if r.get("A", {}).get("status") == "measured":
            groups[length_bin(planned[r["id"]]["predicted_length_arcsec"])].append(r)
    for name in ("< 2", "2-4", "4-8", "8-15", ">= 15"):
        g = groups.get(name, [])
        p = [planned[r["id"]] for r in g]
        print(
            f"| {name} | {len(g)} | {quantiles([r['A']['fit']['snr'] for r in g])} | "
            f"{quantiles([r['A']['offset_arcsec'] for r in g])} | "
            + quantiles(
                [
                    r["A"]["length_arcsec"] / max(q["predicted_length_arcsec"], 1e-3)
                    for r, q in zip(g, p, strict=True)
                ]
            )
            + " | "
            + quantiles(
                [
                    angle_diff(r["A"]["position_angle_deg"], q["predicted_pa_deg"])
                    for r, q in zip(g, p, strict=True)
                ]
            )
            + " |"
        )

    print("\nAsteroids, measurement B (where run), by predicted length")
    for name in ("4-8", "8-15", ">= 15"):
        g = [
            r
            for r in results
            if r.get("B", {}).get("status") == "measured"
            and length_bin(planned[r["id"]]["predicted_length_arcsec"]) == name
        ]
        p = [planned[r["id"]] for r in g]
        if g:
            print(
                f"| {name} | {len(g)} | {quantiles([r['B']['fit']['snr'] for r in g])} | "
                f"{quantiles([r['B']['offset_arcsec'] for r in g])} | "
                + quantiles(
                    [
                        r["B"]["length_arcsec"] / q["predicted_length_arcsec"]
                        for r, q in zip(g, p, strict=True)
                    ]
                )
                + " | "
                + quantiles(
                    [
                        angle_diff(r["B"]["position_angle_deg"], q["predicted_pa_deg"])
                        for r, q in zip(g, p, strict=True)
                    ]
                )
                + " |"
            )

    print("\nBy instrument, magnitude and decade (A, asteroids): n, S/N 10/50/90%")
    for label, keyf in (
        ("instrument", lambda q: q["kruk"]["Inst"]),
        (
            "Obsmag",
            lambda q: (
                "?"
                if not q["kruk"]["Obsmag"]
                else f"{int(float(q['kruk']['Obsmag']))}-{int(float(q['kruk']['Obsmag'])) + 1}"
            ),
        ),
        ("decade", lambda q: str(int(1858.87 + q["t_min"] / 365.25))[:3] + "0s"),
    ):
        g2 = defaultdict(list)
        for r in results:
            if r.get("A", {}).get("status") == "measured":
                g2[keyf(planned[r["id"]])].append(r["A"]["fit"]["snr"])
        print(
            label
            + ": "
            + "; ".join(f"{k} {len(v)} [{quantiles(v)}]" for k, v in sorted(g2.items()))
        )

    print(
        "\nFlags (A, asteroids):",
        dict(
            Counter(
                f
                for r in results
                if r.get("A", {}).get("status") == "measured"
                for f in r["A"]["fit"]["flags"]
            )
        ),
    )
    print(
        "Flags (A, blank):",
        dict(
            Counter(
                f
                for r in results
                if r.get("blank_A", {}).get("status") == "measured"
                for f in r["blank_A"]["fit"]["flags"]
            )
        ),
    )
    errs = Counter(
        r[k].get("error", "")[:90]
        for r in results
        for k in ("A", "B", "blank_A", "blank_B")
        if r.get(k, {}).get("status") == "error"
    )
    if errs:
        print("Errors:", dict(errs))
    unc = [
        max(
            planned[r]["horizons"]["ra_3sigma_arcsec"],
            planned[r]["horizons"]["dec_3sigma_arcsec"],
        )
        for r in planned
        if "horizons" in planned[r]
    ]
    print("Horizons 3-sigma (max of RA, Dec) arcsec 10/50/90%:", quantiles(unc))
    analyse_geometry(out, planned, results)


if __name__ == "__main__":
    command, where = sys.argv[1], Path(sys.argv[2])
    if command == "probe":
        probe(where)
    elif command == "run":
        run(where, int(sys.argv[3]) if len(sys.argv) > 3 else 4)
    elif command == "geometry":
        geometry(where)
    elif command == "analyse":
        analyse(where)
    else:
        raise SystemExit(__doc__)

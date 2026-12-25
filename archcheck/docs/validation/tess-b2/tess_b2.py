"""TESS plan, Part B validation step B2: injected point sources.

Fixed before the run (24 December 2026), before any injection was
measured:

- Question: how bright must a point source be for the forced difference
  with the same sky a day away (`archcheck.imaging.difference_ffi`, as in
  step B1) to find it, by exposure time? And does the difference measure
  its flux without bias?
- Positions and images: step B1's 89 blank positions D, in B1's image A
  (target) and B1's image T a day away (reference). Nothing is injected
  into the reference.
- Injection: the PRF `measure_ffi` loads for that position, interpolated
  by photutils exactly as the fit does, scaled to a flux F and added to
  the 7 by 7 target stamp at D. Each pixel gets Gaussian noise with the
  variance of the source's own Poisson counts (F times the PRF times the
  exposure time, in electrons), drawn with random.Random(SEED + i) for
  injection i, and its error grows to match.
- Fluxes: TESS magnitudes 14, 15, 16, 17, 17.5, 18, 18.5, 19, 19.5 and 20,
  with F = 15,000 e/s at magnitude 10, and F = 0 (the null).
- Measurements: the difference's forced S/N and flux, and the target's
  single-image free-fit and forced S/N. The fit is `fit_point_source`
  on the stamps `measure_ffi` reads (read once per image and kept).
- Reported without thresholds: the fraction reaching S/N 3, 5 and 10, the
  median measured over injected flux, by magnitude and exposure time.
- Smoke test, outside the sample: (1001) in step A1's first image.

Limits known before the run: the injected source has exactly the model
PRF (real images of moving sources are blurred by motion and pointing
jitter), and it is not trailed.

Usage, from the archcheck directory, with step B1's data in
docs/validation/tess-b1:

    uv run python -I docs/validation/tess-b2/tess_b2.py stamps OUT_DIR
    uv run python -I docs/validation/tess-b2/tess_b2.py inject OUT_DIR
    uv run python -I docs/validation/tess-b2/tess_b2.py analyse OUT_DIR

`stamps` reads 2 images for each of the 89 positions (about 16 requests
each) and keeps the stamps in OUT_DIR/stamps.npz.
"""

import json
import math
import random
import statistics
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from photutils.psf import ImagePSF

from archcheck.imaging import fit as fitmod
from archcheck.imaging import measure_ffi, tess
from archcheck.imaging.prf import PrfModel

HERE = Path(__file__).parent
B1 = HERE.parent / "tess-b1"
SEED = 20261225
MAGS = (14.0, 15.0, 16.0, 17.0, 17.5, 18.0, 18.5, 19.0, 19.5, 20.0)
ZERO_FLUX = 15000.0  # e/s at TESS magnitude 10
WORKERS = 6


def flux_of(mag: float) -> float:
    """TESS magnitude to electrons per second."""
    return ZERO_FLUX * 10 ** (-0.4 * (mag - 10.0))


def displaced(r: dict[str, Any]) -> tuple[float, float]:
    """Step B1's position D for this record."""
    sys.path.insert(0, str(B1))
    import tess_b1  # noqa: PLC0415 - step B1's own rule

    return tess_b1.displaced(r)


def capture(name: str, ra: float, dec: float) -> dict[str, Any]:
    """The stamps, offsets and PRF that measure_ffi passes to the fit."""
    seen: dict[str, Any] = {}
    real = fitmod.fit_point_source

    def spy(flux: Any, error: Any, *, x_offset: float, y_offset: float, prf: Any):
        seen.update(
            flux=np.asarray(flux, float),
            error=np.asarray(error, float),
            x=x_offset,
            y=y_offset,
            prf=prf.samples,
            files=prf.files,
        )
        return real(flux, error, x_offset=x_offset, y_offset=y_offset, prf=prf)

    tess.fit_point_source = spy  # type: ignore[assignment]
    try:
        m = measure_ffi(name, ra, dec)
    finally:
        tess.fit_point_source = real
    seen["forced_flux"] = m.fit.forced_flux
    return seen


def stamps_one(r: dict[str, Any]) -> dict[str, Any]:
    """Both stamps at D for one B1 record."""
    ra, dec = displaced(r)
    a = capture(r["exposure"].rsplit("/", 1)[-1], ra, dec)
    t = capture(r["T"]["exposure"].rsplit("/", 1)[-1], ra, dec)
    return {"id": r["id"], "a": a, "t": t}


def stamps(out: Path) -> None:
    """Read and keep the stamps for every B1 position D."""
    out.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(x) for x in (B1 / "results.jsonl").read_text().splitlines()]
    arrays: dict[str, Any] = {}
    meta = {}
    with ProcessPoolExecutor(WORKERS) as pool:
        results = pool.map(stamps_one, rows) if WORKERS > 1 else map(stamps_one, rows)
        for rec in results:
            i = rec["id"]
            for k in ("a", "t"):
                for f in ("flux", "error", "prf"):
                    arrays[f"{i}_{k}_{f}"] = rec[k][f]
            meta[i] = {
                k: {f: rec[k][f] for f in ("x", "y", "forced_flux")} for k in "at"
            }
            print(i, flush=True)
    np.savez_compressed(out / "stamps.npz", **arrays)
    (out / "stamps.json").write_text(json.dumps(meta))


def fit(flux: Any, error: Any, x: float, y: float, prf: Any) -> Any:
    """The package's fit on one stamp."""
    return fitmod.fit_point_source(
        flux, error, x_offset=x, y_offset=y, prf=PrfModel(prf, ())
    )


def inject(out: Path) -> None:
    """Every injection at every position, into OUT_DIR/results.jsonl."""
    rows = {
        r["id"]: r
        for r in map(json.loads, (B1 / "results.jsonl").read_text().splitlines())
    }
    data = np.load(out / "stamps.npz")
    meta = json.loads((out / "stamps.json").read_text())
    y, x = (np.indices((7, 7)) - 3).reshape(2, 49)
    i = 0
    with (out / "results.jsonl").open("w") as f:
        for oid in sorted(meta):
            r = rows[oid]
            ma, mt = meta[oid]["a"], meta[oid]["t"]
            prf = data[f"{oid}_a_prf"]
            ref = fit(
                data[f"{oid}_t_flux"],
                data[f"{oid}_t_error"],
                mt["x"],
                mt["y"],
                data[f"{oid}_t_prf"],
            )
            psf = ImagePSF(prf, oversampling=9)
            shape = np.asarray(psf.evaluate(x, y, 1.0, ma["x"], ma["y"]), float)
            shape = shape.reshape(7, 7)
            for mag in (None, *MAGS):
                flux_in = 0.0 if mag is None else flux_of(mag)
                model = flux_in * shape
                rng = random.Random(SEED + i)
                var = np.clip(model, 0, None) / r["exptime"]
                noise = np.array([rng.gauss(0, 1) for _ in range(49)]).reshape(7, 7)
                target = data[f"{oid}_a_flux"] + model + noise * np.sqrt(var)
                error = np.sqrt(data[f"{oid}_a_error"] ** 2 + var)
                a = fit(target, error, ma["x"], ma["y"], prf)
                e = math.hypot(a.forced_flux_error, ref.forced_flux_error)
                d = a.forced_flux - ref.forced_flux
                rec = {
                    "id": oid,
                    "mag": mag,
                    "flux_in": flux_in,
                    "exptime": round(r["exptime"]),
                    "camera": r["ccd"][0],
                    "diff_flux": d,
                    "diff_snr": d / e,
                    "single_snr": a.snr,
                    "forced_snr": a.forced_flux / a.forced_flux_error,
                    "flags": list(a.flags),
                }
                f.write(json.dumps(rec) + "\n")
                i += 1
    print("injections", i)


def analyse(out: Path) -> None:
    """Print the tables used in docs/tess-validation.md."""
    rows = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
    null = [r for r in rows if r["mag"] is None]
    s = [r["diff_snr"] for r in null]
    print(
        f"null n={len(s)} median {statistics.median(s):.2f}"
        f" stdev {statistics.stdev(s):.2f}"
        f" >=3 {sum(x >= 3 for x in s)} >=5 {sum(x >= 5 for x in s)}"
    )
    print("\nfraction with difference S/N >= 3 / 5 / 10, and median flux ratio")
    by = defaultdict(list)
    for r in rows:
        if r["mag"] is not None:
            by[(r["mag"], "all")].append(r)
            by[(r["mag"], r["exptime"])].append(r)
    groups = ["all", 1800, 600, 200]
    print("mag   " + "".join(f"{str(g):>28}" for g in groups))
    for mag in MAGS:
        line = f"{mag:5.1f} "
        for g in groups:
            rs = by.get((mag, g), [])
            if not rs:
                line += f"{'':>28}"
                continue
            fr = [sum(r["diff_snr"] >= c for r in rs) / len(rs) for c in (3, 5, 10)]
            ratio = statistics.median(r["diff_flux"] / r["flux_in"] for r in rs)
            line += (
                f"  {fr[0]:4.0%} {fr[1]:4.0%} {fr[2]:4.0%} x{ratio:5.2f} n={len(rs):2d}"
            )
        print(line)
    print("\nsingle image, free fit S/N >= 5 (for comparison)")
    for mag in (None, *MAGS):
        rs = [r for r in rows if r["mag"] == mag]
        frac = sum(r["single_snr"] >= 5 for r in rs) / len(rs)
        print(f"  mag {mag}: {frac:4.0%}")


if __name__ == "__main__":
    step, where = sys.argv[1], Path(sys.argv[2])
    {"stamps": stamps, "inject": inject, "analyse": analyse}[step](where)

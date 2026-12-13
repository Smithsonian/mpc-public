"""TESS plan, Part A validation item 4: completeness of the search.

Fixed before the live run (13 December 2026).

Ground truth: MAST's per-sector download scripts
(archive.stsci.edu/missions/tess/download_scripts/sector/
tesscurl_sector_N_ffic.sh), which list every calibrated FFI in MAST's
product database. They are independent of the three services the adapter
uses (TESScut for sector and CCD, the MIT schedule for days, and the
stpubdata bucket listing for file names).

Sectors: 1, 7, 13, 19 (1800 s, first released with wrong times), 20, 23,
26 (1800 s), 27, 35, 45, 47, 55 (600 s), 56, 63, 70, 74, 80, 87, 90, 100,
105, 110, 111 (200 s; 111 ended on 2026-12-09). 47, 74, 87 and 100 hold a
new year.

Test 1, listings (no positions sent anywhere): for each sector, 3
(camera-CCD, day) cells drawn at random; the bucket listing of the whole
day must equal the truth list for that cell.

Test 2, injection (synthetic positions only): for each sector, cases drawn
with random.Random(SEED) from the truth list:
  a. a random image, a random pixel at least 100 px from every edge;
  b. an image next to a data gap (the first or last image of a run, where
     the next start is more than 1.5 cadences away), a pixel 2-5 px
     inside a random edge (or corner);
  c. an image that contains 00:00 UTC, a random interior pixel;
  d. if the sector has one, the image that contains 00:00 UTC on 1
     January, a random interior pixel.
For each case the image header gives the mid-time (UTC) and the WCS gives
RA and Dec of the pixel. The full checker (C57 enabled for the trial) must
return PASS / MID_MATCH with that image. A PASS with another image (for
example an overlapping CCD) is recorded as such. Every other result is a
completeness failure and is investigated; none is dropped.

Test 3, where TESScut's footprint ends (added after test 2 found misses
3.7-5.6 px inside the row-1 edge; fixed before its run): for one image of
each of the 16 camera-CCDs in Sector 105, and of camera-CCDs 1-4, 2-1, 3-2
and 4-3 in Sector 13 (the first image of the sector that has a WCS), take
points along each edge at 10, 50 and 90 per cent of its length, and on the
diagonal at each corner. Move each point inwards by 0.5, 1, 2, 4, 8, 16, 32
and 64 px, convert it with the image WCS, and ask TESScut exactly as the
adapter does (radius 0.01 degree). Record the smallest distance at which
TESScut lists this sector and camera-CCD. Synthetic positions only.

Usage, from the archcheck directory:

    uv run python -I docs/validation/tess-a2/tess_a2.py lists OUT_DIR
    uv run python -I docs/validation/tess-a2/tess_a2.py listings OUT_DIR
    uv run python -I docs/validation/tess-a2/tess_a2.py inject OUT_DIR
    uv run python -I docs/validation/tess-a2/tess_a2.py edges OUT_DIR
"""

import io
import json
import random
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta
from itertools import pairwise
from pathlib import Path

import requests
from astropy.io import fits
from astropy.wcs import WCS

from archcheck import Checker
from archcheck.adapters.mast_tess import MastTessAdapter, ffi_path
from archcheck.registry import Registry, load_registry
from archcheck.timing import exposure_times_many

SEED = 20261214
SECTORS = [1, 7, 13, 19, 20, 23, 26, 27, 35, 45, 47, 55, 56, 63, 70, 74, 80, 87, 90]
SECTORS += [100, 105, 110, 111]
SCRIPTS = "https://archive.stsci.edu/missions/tess/download_scripts/sector/"
BUCKET = "https://stpubdata.s3.amazonaws.com/"
ARCHIVE = "https://archive.stsci.edu/missions/tess/ffi/"
NAME = re.compile(r"tess(\d{13})-s(\d{4})-(\d)-(\d)-\d{4}-s_ffic\.fits")
COLS, ROWS = (45, 2092), (1, 2048)  # one-based science pixels


def start(name: str) -> datetime:
    """Return the UTC start in a file name (to the second)."""
    return datetime.strptime(name[4:17], "%Y%j%H%M%S")


def lists(out: Path) -> None:
    """Save the file names of every sector's download script."""
    for s in SECTORS:
        path = out / f"truth_{s}.json"
        if path.exists():
            continue
        r = requests.get(f"{SCRIPTS}tesscurl_sector_{s}_ffic.sh", timeout=600)
        r.raise_for_status()
        names = sorted({m.group(0) for m in NAME.finditer(r.text)})
        path.write_text(json.dumps(names))
        print(s, len(names), flush=True)


def truth(out: Path, sector: int) -> dict[str, list[str]]:
    """Return the truth file names of one sector, by camera-CCD."""
    by = defaultdict(list)
    for n in json.loads((out / f"truth_{sector}.json").read_text()):
        by[n[24:27]].append(n)
    return {k: sorted(v) for k, v in by.items()}


def listings(out: Path) -> None:
    """Test 1: compare bucket listings of whole days with the truth."""
    rng = random.Random(SEED)
    results = []
    for s in SECTORS:
        cells = sorted(
            {(det, n[4:11]) for det, ns in truth(out, s).items() for n in ns}
        )
        for det, day in rng.sample(cells, 3):
            want = {n for n in truth(out, s)[det] if n[4:11] == day}
            prefix = f"tess/public/ffi/s{s:04}/{day[:4]}/{day[4:]}/{det}/"
            r = requests.get(
                BUCKET,
                params={"list-type": "2", "prefix": prefix, "max-keys": "1000"},
                timeout=120,
            )
            r.raise_for_status()
            got = {
                k.rsplit("/", 1)[1]
                for k in re.findall(r"<Key>([^<]+)</Key>", r.text)
                if k.endswith("_ffic.fits")
            }
            truncated = "<IsTruncated>true</IsTruncated>" in r.text
            rec = {
                "sector": s,
                "detector": det,
                "day": day,
                "truth": len(want),
                "bucket": len(got),
                "missing": sorted(want - got),
                "extra": sorted(got - want),
                "truncated": truncated,
            }
            results.append(rec)
            print(
                s,
                det,
                day,
                len(want),
                len(got),
                len(rec["missing"]),
                len(rec["extra"]),
                flush=True,
            )
            time.sleep(0.5)
    (out / "listings.json").write_text(json.dumps(results, indent=1))


def cases(out: Path) -> list[dict]:
    """Draw the injection cases (see the docstring)."""
    rng = random.Random(SEED)
    chosen = []
    for s in SECTORS:
        by = truth(out, s)
        names = sorted(n for ns in by.values() for n in ns)
        cadence = min(
            (start(b) - start(a)).total_seconds()
            for ns in by.values()
            for a, b in pairwise(ns)
            if start(b) > start(a)
        )
        step = timedelta(seconds=cadence)
        edges = []
        for ns in by.values():
            for a, b in pairwise(ns):
                if (start(b) - start(a)).total_seconds() > 1.5 * cadence:
                    edges += [a, b]
        midnight = [n for n in names if (start(n) + step).date() > start(n).date()]
        new_year = [n for n in midnight if (start(n) + step).strftime("%m%d") == "0101"]
        picks = [("a random image", rng.choice(names), "interior")]
        if edges:
            picks.append(("next to a gap", rng.choice(sorted(edges)), "edge"))
        if midnight:
            picks.append(("contains 00:00 UTC", rng.choice(midnight), "interior"))
        if new_year:
            picks.append(("contains 1 January", rng.choice(new_year), "interior"))
        for kind, name, where in picks:
            if where == "interior":
                x = rng.uniform(COLS[0] + 100, COLS[1] - 100)
                y = rng.uniform(ROWS[0] + 100, ROWS[1] - 100)
            else:
                x = rng.uniform(COLS[0] + 100, COLS[1] - 100)
                y = rng.uniform(ROWS[0] + 100, ROWS[1] - 100)
                side = rng.choice(["left", "right", "bottom", "top", "corner"])
                d = rng.uniform(2, 5)
                if side in ("left", "corner"):
                    x = COLS[0] + d
                if side == "right":
                    x = COLS[1] - d
                if side in ("bottom", "corner"):
                    y = ROWS[0] + d
                if side == "top":
                    y = ROWS[1] - d
            chosen.append(
                {
                    "sector": s,
                    "kind": kind,
                    "name": name,
                    "where": where,
                    "x": x,
                    "y": y,
                }
            )
    return chosen


def inject(out: Path) -> None:
    """Test 2: synthetic reports at real image mid-times and pixels."""
    (entry,) = (s for s in load_registry().source if s.adapter == "mast_tess")
    trial = entry.model_copy(update={"status": "active"})
    checker = Checker(registry=Registry(registry_version="trial", source=(trial,)))
    adapter = MastTessAdapter()
    with (out / "inject.jsonl").open("w") as f:
        for c in cases(out):
            t0 = time.time()
            rec = dict(c)
            try:
                exp = adapter.read_ffi(c["name"])
                mid = exposure_times_many([exp])[0].mid_utc
                r = requests.get(
                    ARCHIVE + ffi_path(c["name"]),
                    headers={"Range": "bytes=0-23039"},
                    timeout=120,
                )
                buf = io.BytesIO(r.content)
                fits.Header.fromfile(buf)
                image = fits.Header.fromfile(buf)
                ra, dec = WCS(image).all_pix2world(c["x"], c["y"], 1)
                res = checker.check_observation("C57", mid, float(ra), float(dec))
                rec.update(
                    mid=mid,
                    ra=float(ra),
                    dec=float(dec),
                    decision=str(res.decision),
                    reason=str(res.reason),
                    hint=res.hint,
                    found=res.match.exposure.exposure_id if res.match else None,
                    same=bool(res.match)
                    and res.match.exposure.exposure_id == ffi_path(c["name"]),
                    attempts=[a.model_dump() for a in res.attempts],
                )
            except Exception as exc:  # noqa: BLE001 - recorded, investigated by hand
                rec["error"] = repr(exc)
            rec["seconds"] = round(time.time() - t0, 1)
            f.write(json.dumps(rec) + "\n")
            f.flush()
            print(
                c["sector"],
                c["kind"],
                c["where"],
                rec.get("reason"),
                rec.get("same"),
                rec.get("error", ""),
                flush=True,
            )


def header(name: str) -> fits.Header:
    """Read the image header of one current-release FFI (3 tries on 503)."""
    for wait in (30, 120, 0):
        r = requests.get(
            ARCHIVE + ffi_path(name), headers={"Range": "bytes=0-23039"}, timeout=120
        )
        if r.status_code != 503 or not wait:
            break
        time.sleep(wait)
    r.raise_for_status()
    buf = io.BytesIO(r.content)
    fits.Header.fromfile(buf)
    return fits.Header.fromfile(buf)


def edge_points() -> list[tuple[str, float, float, float, float]]:
    """Return (label, x, y, inward dx, inward dy) at the edge of the pixels."""
    (x0, x1), (y0, y1) = (COLS[0] - 0.5, COLS[1] + 0.5), (ROWS[0] - 0.5, ROWS[1] + 0.5)
    pts = []
    for f in (0.1, 0.5, 0.9):
        x, y = x0 + f * (x1 - x0), y0 + f * (y1 - y0)
        pts += [
            (f"row1 {f}", x, y0, 0, 1),
            (f"row2048 {f}", x, y1, 0, -1),
            (f"col45 {f}", x0, y, 1, 0),
            (f"col2092 {f}", x1, y, -1, 0),
        ]
    r = 2**-0.5
    pts += [
        ("corner col45 row1", x0, y0, r, r),
        ("corner col2092 row1", x1, y0, -r, r),
        ("corner col45 row2048", x0, y1, r, -r),
        ("corner col2092 row2048", x1, y1, -r, -r),
    ]
    return pts


def edges(out: Path) -> None:
    """Test 3: the smallest inward distance at which TESScut lists the CCD."""
    from archcheck.models import SkyRegion
    from archcheck.tess_index import _detectors

    http = MastTessAdapter().http
    targets = [(105, d) for d in sorted(truth(out, 105))]
    targets += [(13, d) for d in ("1-4", "2-1", "3-2", "4-3")]
    path = out / "edges.jsonl"
    done = set()
    if path.exists():  # resume after an outage
        with path.open() as f:
            done = {(r["sector"], r["detector"]) for r in map(json.loads, f)}
    with path.open("a") as f:
        for sector, det in targets:
            if (sector, det) in done:
                continue
            for name in truth(out, sector)[det]:
                image = header(name)
                if "CTYPE1" in image:
                    break
            wcs = WCS(image)
            for label, x, y, dx, dy in edge_points():
                first = None
                for d in (0.5, 1, 2, 4, 8, 16, 32, 64):
                    ra, dec = wcs.all_pix2world(x + d * dx, y + d * dy, 1)
                    region = SkyRegion(
                        ra_deg=float(ra) % 360, dec_deg=float(dec), radius_deg=0.0
                    )
                    if (f"{sector:04}", det) in _detectors(http, region):
                        first = d
                        break
                rec = {"sector": sector, "detector": det, "image": name}
                rec.update(point=label, first_listed_px=first)
                f.write(json.dumps(rec) + "\n")
                f.flush()
                print(sector, det, label, first, flush=True)


if __name__ == "__main__":
    step, where = sys.argv[1], Path(sys.argv[2])
    steps = {"lists": lists, "listings": listings, "inject": inject, "edges": edges}
    steps[step](where)

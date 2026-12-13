"""TESS plan, Part A validation item 1: independent positives (Sector 20 on).

Fixed before the live run (13 December 2026):

- Population: published C57 observations (MPC observations API) dated
  2019-12-24 or later, of the numbered asteroids 1001-1030, 2001-2025 and
  7001-7015.
- Sample: strata are (object, year-month); 2 observations per stratum,
  drawn with random.Random(20261213). Nothing else is excluded.
- Pass criterion: PASS / MID_MATCH, |reported - image mid-time| <= 1 s, on
  an image whose footprint holds the position. Any other result is
  investigated one by one; none is dropped.

Only published positions are sent (to MAST TESScut). Usage, from the
archcheck directory:

    uv run python -I docs/validation/tess-a1/tess_a1.py probe OUT_DIR
    uv run python -I docs/validation/tess-a1/tess_a1.py run OUT_DIR
    uv run python -I docs/validation/tess-a1/tess_a1.py analyse OUT_DIR

`probe` downloads about 130 MB of public observations into OUT_DIR.
"""

import json
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import requests

from archcheck import Checker
from archcheck.registry import Registry, load_registry

OBJECTS = [*range(1001, 1031), *range(2001, 2026), *range(7001, 7016)]
API = "https://data.minorplanetcenter.net/api/get-obs"
SEED = 20261213


def probe(out: Path) -> None:
    """Save each object's published C57 observations from 2019-12-24 on."""
    found = {}
    for n in map(str, OBJECTS):
        r = requests.get(
            API, json={"desigs": [n], "output_format": ["ADES_DF"]}, timeout=120
        )
        r.raise_for_status()
        rows = r.json()[0]["ADES_DF"]
        late = [
            o for o in rows if o.get("stn") == "C57" and o["obstime"] >= "2019-12-24"
        ]
        if late:
            found[n] = late
        print(n, len(late), flush=True)
        time.sleep(0.5)
    (out / "population.json").write_text(json.dumps(found))


def sample(out: Path) -> list[dict]:
    """Draw the fixed stratified sample."""
    population = json.loads((out / "population.json").read_text())
    strata = defaultdict(list)
    for desig, rows in population.items():
        for o in rows:
            strata[(desig, o["obstime"][:7])].append(o)
    rng = random.Random(SEED)
    chosen = []
    for key in sorted(strata):
        rows = sorted(strata[key], key=lambda o: o["obsid"])
        chosen += rng.sample(rows, min(2, len(rows)))
    return chosen


def run(out: Path) -> None:
    """Check each sampled observation live, with C57 enabled for the trial."""
    (entry,) = (s for s in load_registry().source if s.adapter == "mast_tess")
    trial = entry.model_copy(update={"status": "active"})
    checker = Checker(registry=Registry(registry_version="trial", source=(trial,)))
    keep = ("permid", "obsid", "obstime", "ra", "dec", "trksub", "rmsra", "mag")
    with (out / "results.jsonl").open("w") as f:
        for o in sample(out):
            t0 = time.time()
            rec = {k: o[k] for k in keep}
            r = checker.check_observation(
                "C57", o["obstime"], float(o["ra"]), float(o["dec"])
            )
            rec.update(
                decision=str(r.decision),
                reason=str(r.reason),
                hint=r.hint,
                corrected=r.corrected_mid_utc,
            )
            if r.match:
                e = r.match.exposure
                rec.update(
                    exposure=e.exposure_id,
                    ccd=e.ccd,
                    exptime=e.exptime_s,
                    data_rel=e.extra.get("data_rel"),
                    dquality=e.extra.get("dquality"),
                    time_match=str(r.match.time_match),
                    offset=r.match.offset_from_mid_s,
                    mid=r.match.mid_utc,
                )
            rec["seconds"] = round(time.time() - t0, 1)
            f.write(json.dumps(rec) + "\n")
            f.flush()
            print(rec["obstime"], rec["reason"], rec.get("offset"), flush=True)


def analyse(out: Path) -> None:
    """Print the summary tables used in docs/tess-validation.md."""
    with (out / "results.jsonl").open() as f:
        rows = [json.loads(line) for line in f]
    print(len(rows), Counter((r["decision"], r["reason"]) for r in rows))
    by = defaultdict(list)
    for r in rows:
        sector = r["exposure"].split("/")[0]
        if r["reason"] == "MID_MATCH":
            kind = "pass"
        elif r["offset"] > 60:
            kind = "+69 s"
        else:
            kind = "start"
        by[(sector, kind)].append(r)
    for (sector, kind), rs in sorted(by.items()):
        ms = [1000 * r["offset"] for r in rs]
        ccds = sorted({r["ccd"] for r in rs})
        print(
            f"{sector} {kind:6} n={len(rs):3d} median={statistics.median(ms):9.1f} ms "
            f"range=[{min(ms):.1f}, {max(ms):.1f}] ccd={ccds}"
        )


if __name__ == "__main__":
    step, where = sys.argv[1], Path(sys.argv[2])
    {"probe": probe, "run": run, "analyse": analyse}[step](where)

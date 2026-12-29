"""For B1's unmatched observations: the nearest raw DECam exposures.

Added after the B1 results, not part of the fixed design. For each
unmatched row of results.jsonl, lists the raw DECam exposures within 10
minutes and 1.2 degrees of the reported time and position, nearest
mid-time first, with their start and mid-time offsets in seconds.

Usage, from the archcheck directory:

    uv run python -I docs/validation/decam-b1/unmatched_probe.py RESULTS_JSONL
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import requests
from astropy.time import Time

URL = "https://astroarchive.noirlab.edu/api/adv_search/find/"
WINDOW_S = 600.0
RADIUS_DEG = 1.2


def iso(mjd: float) -> str:
    """An MJD (UTC) as the archive's ISO time."""
    return str(Time(mjd, format="mjd", scale="utc").isot) + "Z"


def main(path: Path) -> None:
    """Print the nearest raw exposures for each unmatched observation."""
    for line in path.read_text().splitlines():
        r = json.loads(line)
        if r["status"] != "unmatched":
            continue
        o = r["obs"]
        t = Time(o["obstime"].removesuffix("Z"), scale="utc").mjd
        ra, dec = float(o["ra"]), float(o["dec"])
        dra = RADIUS_DEG / math.cos(math.radians(dec))
        body = {
            "outfields": [
                "archive_filename",
                "dateobs_center",
                "exposure",
                "release_date",
            ],
            "search": [
                ["instrument", "decam"],
                ["proc_type", "raw"],
                [
                    "dateobs_center",
                    iso(t - WINDOW_S / 86400),
                    iso(t + WINDOW_S / 86400),
                ],
                ["ra_center", ra - dra, ra + dra],
                ["dec_center", dec - RADIUS_DEG, dec + RADIUS_DEG],
            ],
        }
        try:
            answer = requests.post(
                URL, params={"rectype": "file", "limit": 200}, json=body, timeout=300
            )
            answer.raise_for_status()
            rows = answer.json()[1:]
        except (requests.RequestException, ValueError) as exc:
            print(o["number"], o["obstime"], "FAILED", exc)
            continue
        near = []
        for z in rows:
            mid = Time(z["dateobs_center"].removesuffix("Z"), scale="utc").mjd
            start = mid - z["exposure"] / 2 / 86400
            name = z["archive_filename"].rsplit("/", 1)[-1][:22]
            near.append(
                (
                    (mid - t) * 86400,
                    (start - t) * 86400,
                    z["exposure"],
                    name,
                    str(z.get("release_date", ""))[:10],
                )
            )
        near.sort(key=lambda v: abs(v[0]))
        shown = "; ".join(
            f"mid {a:+.1f}s start {b:+.1f}s exp {e:.0f}s {n} rel {d}"
            for a, b, e, n, d in near[:2]
        )
        print(
            o["number"],
            o["obstime"],
            f"{len(rows)} raw exposures within 10 min;",
            shown,
            flush=True,
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))

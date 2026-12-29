"""Build the packaged DECam layout (median of the studied exposures) and test it.

Leave-one-out: each exposure's CCD for a position is predicted from the
median layout of the other exposures, and compared with locate() on its
own headers. Positions: B1's A and D positions, and 3000 random positions
within 1.2 deg of the exposure's ra/dec_center.
"""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from archcheck.imaging import decam

W = Path(sys.argv[1])
OUT = Path(sys.argv[2])
recs = {
    p.stem: json.loads(p.read_text()) for p in sorted((W / "layout").glob("c4d_*.json"))
}
heads = {
    s: json.loads((W / "layout" / f"headers_{s}.json").read_text())
    for s in recs
    if (W / "layout" / f"headers_{s}.json").exists()
}
heads["c4d_140428_080931"] = json.loads((W / "data/headers_307212.json").read_text())


def median_layout(stems: list[str]) -> dict[str, dict[str, object]]:
    """Each CCD's median outline over the given exposures."""
    names = sorted({n for s in stems for n in recs[s]["layout"]})
    out = {}
    for n in names:
        have = [
            np.array(recs[s]["layout"][n]["outline_deg"])
            for s in stems
            if n in recs[s]["layout"]
        ]
        nums = {recs[s]["layout"][n]["ccdnum"] for s in stems if n in recs[s]["layout"]}
        assert len(nums) == 1, (n, nums)
        out[n] = {
            "ccdnum": nums.pop(),
            "n_exposures": len(have),
            "outline_deg": np.median(np.stack(have), axis=0).round(7).tolist(),
        }
    return out


b1 = [json.loads(x) for x in (W / "b1/results.jsonl").read_text().splitlines()]
rng = np.random.default_rng(20261228)
tally = Counter()
wrong = []
for s in recs:
    if s not in heads:
        continue
    lay = {"ccds": median_layout([t for t in recs if t != s])}
    ra0, dec0 = recs[s]["ra_center"], recs[s]["dec_center"]
    pts = []
    for r in b1:
        if r.get("exposure", "").removesuffix("_ori") == s:
            pts.append(("A", r["truth"]["ra_deg"], r["truth"]["dec_deg"]))
            if r.get("D_position"):
                pts.append(("D", *r["D_position"]))
    xi = rng.uniform(-1.2, 1.2, 3000)
    eta = rng.uniform(-1.2, 1.2, 3000)
    keep = np.hypot(xi, eta) < 1.2
    for x, e in zip(xi[keep], eta[keep], strict=True):
        d = np.radians(dec0)
        dd = np.cos(d) - np.radians(e) * np.sin(d)
        ra = (ra0 + np.degrees(np.arctan2(np.radians(x), dd))) % 360
        dec = np.degrees(
            np.arctan2(
                np.sin(d) + np.radians(e) * np.cos(d), np.hypot(np.radians(x), dd)
            )
        )
        pts.append(("random", float(ra), float(dec)))
    # Each CCD's WCS once; all positions at once (locate() per position is
    # far too slow for this many).
    ras = np.array([p[1] for p in pts])
    decs = np.array([p[2] for p in pts])
    names = np.full(len(pts), None, dtype=object)
    for card in heads[s][1:]:
        h = decam._header(card)
        if "EXTNAME" not in h:
            continue
        x, y = decam._wcs(h).world_to_pixel_values(ras, decs)
        on = (
            (x >= -0.5)
            & (x < h["NAXIS1"] - 0.5)
            & (y >= -0.5)
            & (y < h["NAXIS2"] - 0.5)
        )
        names[on] = h["EXTNAME"]
    for (kind, ra, dec), name in zip(pts, names, strict=True):
        pred = decam.predict_ccd(ra0, dec0, ra, dec, layout=lay)
        if pred is None:
            tally[(kind, "no prediction", "on a CCD" if name else "off")] += 1
        elif pred[0] == name:
            tally[(kind, "right")] += 1
        else:
            tally[(kind, "WRONG")] += 1
            wrong.append((s, kind, ra, dec, pred, name))
for k in sorted(tally):
    print(k, tally[k])
print("wrong:", Counter((w[4][0], w[5], w[0][4:10] < "170201") for w in wrong))
full = median_layout(list(recs))
absent = {
    s: sorted(set(range(1, 63)) - {v["ccdnum"] for v in recs[s]["layout"].values()})
    for s in recs
}
print("absent by stem:", sorted((s[4:10], tuple(a)) for s, a in absent.items()))
data = {
    "source": (
        f"Median CCD outlines of {len(recs)} DECam InstCal exposures (2014-2026), as offsets in degrees "
        "(gnomonic xi, eta) from each image's ra_center and dec_center at the NOIRLab Astro Data "
        "Archive; outlines from each CCD's own TPV WCS, 4 points a side. Built 28 December 2026 "
        "by docs/validation/decam-layout/ (archcheck)."
    ),
    "exposures": sorted(f"{r['file']}" for r in recs.values()),
    "absent_ccdnums_from": [["000000", [2, 61]], ["170201", [61]]],
    "ccds": full,
}
OUT.write_text(json.dumps(data, indent=0) + "\n")
print("wrote", OUT, len(full), "CCDs", OUT.stat().st_size, "bytes")

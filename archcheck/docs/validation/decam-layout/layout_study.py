"""How fixed is DECam's CCD layout relative to the archive's ra/dec_center?

For 307212 and each exposure B1 has matched: the archive's ra_center and
dec_center of the InstCal image, and its header answer (saved). Then each
exposure's layout is compared with 307212's, CCD by CCD.
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
from astropy.time import Time

from archcheck.imaging import decam

W = Path(sys.argv[1])
OUT = W / "layout"
http = decam._client(None)


def centre(stem: str, mid_utc: str) -> tuple[str, float, float, str]:
    """The InstCal image's md5, ra_center, dec_center and file name."""
    mid = Time(mid_utc, scale="utc").mjd
    rows = decam._find(
        http,
        [
            ["instrument", "decam"],
            ["proc_type", "instcal"],
            ["prod_type", "image"],
            [
                "dateobs_center",
                decam._iso(mid - 2 / 86400),
                decam._iso(mid + 2 / 86400),
            ],
        ],
        ["archive_filename", "md5sum", "ra_center", "dec_center", "dateobs_center"],
    )
    rows = [r for r in rows if stem in r["archive_filename"]]
    rows.sort(key=lambda r: r["archive_filename"])
    r = rows[-1]
    return (
        r["md5sum"],
        float(r["ra_center"]),
        float(r["dec_center"]),
        r["archive_filename"].rsplit("/", 1)[-1],
    )


todo = [("c4d_140428_080931", "2014-04-28T08:08:12.434684")]
for x in (W / "b1/results.jsonl").read_text().splitlines():
    r = json.loads(x)
    if r.get("exposure") and r.get("mid_utc"):
        todo.append((r["exposure"].removesuffix("_ori"), r["mid_utc"]))
seen = {}
for stem, mid in todo:
    if stem in seen:
        continue
    path = OUT / f"{stem}.json"
    if path.exists():
        seen[stem] = json.loads(path.read_text())
        continue
    try:
        t = time.time()
        md5, ra0, dec0, name = centre(stem, mid)
        headers = decam.read_headers(md5, http=http)
        rec = {
            "stem": stem,
            "file": name,
            "md5": md5,
            "ra_center": ra0,
            "dec_center": dec0,
            "layout": decam.build_layout(headers, ra0, dec0),
            "pointing": {
                k: headers[0].get(k)
                for k in (
                    "TELRA",
                    "TELDEC",
                    "RA",
                    "DEC",
                    "HA",
                    "ZD",
                    "AIRMASS",
                    "DATE-OBS",
                    "FILTER",
                )
            },
        }
        (OUT / f"headers_{stem}.json").write_text(json.dumps(headers))
        path.write_text(json.dumps(rec))
        seen[stem] = rec
        print(
            stem,
            name,
            f"{time.time() - t:.0f}s",
            len(rec["layout"]),
            "CCDs",
            flush=True,
        )
    except (decam.AdapterError, OSError, ValueError, KeyError, IndexError) as exc:
        print(stem, "failed", type(exc).__name__, str(exc)[:150], flush=True)

ref = seen["c4d_140428_080931"]["layout"]
print(
    "\nper exposure: CCDs, CCDs missing, max and median outline offset from 307212 (arcsec), mean shift (arcsec)"
)
for stem, rec in seen.items():
    lay = rec["layout"]
    common = sorted(set(lay) & set(ref))
    d = (
        np.concatenate(
            [
                np.hypot(
                    *(
                        np.array(lay[n]["outline_deg"])
                        - np.array(ref[n]["outline_deg"])
                    ).T
                )
                for n in common
            ]
        )
        * 3600
    )
    shift = (
        np.mean(
            np.concatenate(
                [
                    np.array(lay[n]["outline_deg"]) - np.array(ref[n]["outline_deg"])
                    for n in common
                ]
            ),
            axis=0,
        )
        * 3600
    )
    missing = sorted(set(ref) ^ set(lay))
    nums = sorted(v["ccdnum"] for v in lay.values())
    print(
        f"  {stem} {rec['file'][-14:-8]} {len(lay)} {missing} max {d.max():6.1f} median {np.median(d):5.1f} shift ({shift[0]:+.1f}, {shift[1]:+.1f}) ZD {rec['pointing']['ZD']} absent ccdnums {sorted(set(range(1, 63)) - set(nums))}"
    )

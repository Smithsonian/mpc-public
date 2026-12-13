# TESS public archive responses

Collected on 12 December 2026. The saved bodies are public data.
The tests replay the bodies and construct the HTTP status and range
headers. Tests of malformed or incomplete responses change copies in
memory. The overbroad detector list is a test of the request limit.

* `sector.json`, `paolicchi.json` and `sector46.json` are GET responses from
  https://mast.stsci.edu/tesscut/api/v0.1/sector with `radius=0.01d` and
  (ra, dec) in degrees of (162.597211171, 0.249182324), (325.34599, −42.50835)
  and (180, 0). The last position has no matching sector in the Juno
  window. The adapter now asks with the region's radius plus 0.1 degree
  (0.10d for a single position; validation A2). The replay does not depend on the
  radius, and `tests/unit/test_tess_index.py` checks the radius it sends. `bad_query.json` is the HTTP 400 response with `ra=325.34599`
  and `dec=bad`.
* `schedule.csv` comes from https://tess.mit.edu/public/files/TESS_FFI_observation_times.csv.
  The recorded end date in 1971 for orbit 60 is in the source. The index
  searches that interval through the first day of Sector 27.
* The XML files are GET responses from https://stpubdata.s3.amazonaws.com/
  with `list-type=2`, `max-keys=100` and the exact `Prefix` in each file.
  Juno covers 2023 day 329 hour 23 and day 330 hour 00. Paolicchi covers
  2018 day 223 hours 05 and 06. The suffix `_next` marks the later hour.
* `original_s0001_223_1-1.html` is the GET response (13 December 2026) from
  https://archive.stsci.edu/missions/tess/ffi/s0001_original/2018/223/1-1/,
  the directory listing of the original (superseded) Sector 1 release for
  camera 1, CCD 1, on 2018 day 223. Tests of a missing or extra file change
  a copy in memory. See README.md rule 17.
* Files ending in `.fits.header` contain bytes 0–23039 from
  https://archive.stsci.edu/missions/tess/ffi/ plus the following paths.
  The range includes the two headers and the beginning of the image.
  It is too short to open as a complete FITS file.

| File | Relative path |
| --- | --- |
| juno | `s0072/2023/329/4-2/tess2023329235828-s0072-4-2-0267-s_ffic.fits` |
| 3148 through 5508 | The same path with 5828 replaced by the four digits in the file name |
| metis | `s0071/2023/297/3-4/tess2023297115829-s0071-3-4-0266-s_ffic.fits` |
| dr42 | `s0001/2018/223/1-1/tess2018223055942-s0001-1-1-0120-s_ffic.fits` |
| dr1 | `s0001_original/2018/223/1-1/tess2018223055942-s0001-1-1-0120-s_ffic.fits` |
| nowcs | `s0047/2022/006/4-2/tess2022006200855-s0047-4-2-0218-s_ffic.fits` (13 December 2026; no sky WCS, DQUALITY 32) |

See [the research note](../../../../docs/tess-research.md) for the independent
Juno prediction and the published Paolicchi report.

# TESS point source test data

The samples in `data/` come from public MAST files, retrieved on 2026-12-12.
The tests run offline.

## Image

The [calibrated full-frame image](https://archive.stsci.edu/missions/tess/ffi/s0071/2023/297/3-4/tess2023297115829-s0071-3-4-0266-s_ffic.fits)
comes from sector 71, camera 3, CCD 4, data release 100. This is one cadence.
The image quality flag is zero.

`science.txt` and `error.txt` are the same 7 rows and 11 columns of the
science and uncertainty images. In zero-based NumPy order the slice is
`[1178:1185, 127:138]`. Each number has nine significant digits so it
round-trips to the original 32-bit float. The tests use 7 by 7 subsets.
Two controls move the centre by one and four columns. They exercise the
fit when the source is near the search limit or outside the stamp.

The [JPL Horizons](https://ssd.jpl.nasa.gov/horizons/) astrometric prediction
for (9) Metis from TESS (observer `@-95`) at 2023-10-24 12:00:08.127228 UTC
was RA 96.225615610°, Dec +23.528260973°. The image WCS puts it at
zero-based column 129.837867, row 1180.697188. The ephemeris supplied a test
location. The fitted flux and position come from the image.

The large residuals in this crowded field illustrate a limitation of fitting
a single point source. The formal fit errors exclude blending and errors
in the point source model. These tests establish no detection threshold.

## Calibration

Each `.fits` file contains bytes 0 through 115199 of the same named
[MAST PRF model](https://archive.stsci.edu/missions/tess/models/prf_fitsfiles/start_s0004/cam3_ccd4/).
This is the entire primary image and its header. The model uncertainty
extension is omitted. See the [calibration notes](https://archive.stsci.edu/missions/tess/models/prf_fitsfiles/start_s0004/00README.txt).
The four files bracket the test position in both detector axes.

Invalid-input tests change one value in memory or supply the wrong
calibration file. All saved data come from the archive.

## Exact ranges for the end-to-end test

The Metis science header comes from the Part A cassette. The remaining
ranges below come from the same calibrated image. The uncertainty rows
are a contiguous subset of a longer range downloaded from MAST.
Offsets are zero-based and include the last byte.

| File | Start | End |
| --- | ---: | ---: |
| `science.rows` | 10084992 | 10144799 |
| `uncertainty.header` | 17775360 | 17798399 |
| `uncertainty.rows` | 27857472 | 27917279 |

The stale release, invalid pixel values and invalid image type in the
negative tests are deliberate changes to in-memory copies.

## Hubble

`data/hst/jfcpaoatq.npz` comes from the public ACS/WFC exposure
`jfcpaoatq_flc.fits` (F814W, 91 s, 2025-06-22, 168,439,680 bytes), read
from MAST by HTTP range on 2026-12-21 with `measure_flc`. It holds:

- `h_<start>_<size>`: every header range that `measure_flc` read, byte for
  byte (the primary header and the SCI, ERR and DQ headers of both CCDs);
- `d_<start>_<size>_<bytes per pixel>`: the image rows that it read
  (SCI, ERR and DQ of CCD 1, that is extension version 2), but only
  columns `c0` to `c1`, which hold the whole stamp.

The full rows are 4096 pixels wide. Storing them would take about 9 MB, so
the replay in `test_hst_measurement.py` fills the other columns itself:
NaN for SCI and ERR, and 1 (a bad pixel) for DQ. `measure_flc` never uses
those columns, and a wrong use would show as an error. These filled
values are the only invented part.

The test position is the JPL Horizons astrometric position of
(79184) 1993 KO3 as seen from Hubble (observer `@-48`), at
EXPSTART + EXPTIME / 2 = 2025-06-22 00:11:17.987 UTC: RA 16.246249626°,
Dec +1.964545970°. At EXPSTART and EXPSTART + EXPTIME, Horizons gives a
trail 1.668 arcsec long at position angle 73.1°. The ephemeris only
chose the test position. The trail and its flux come from the image.
This case is one of HSTCheck's known-asteroid tests (Benn Johnson, MIT
licence); the position here was computed again from Horizons.

`test_trail.py` uses simulated noise, trails and hot pixels only.

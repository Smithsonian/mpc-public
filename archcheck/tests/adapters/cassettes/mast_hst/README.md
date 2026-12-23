# mast_hst cassettes

Recorded live from MAST's TAP service
(`https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync`) on 2026-12-22. The
adapter's own `build_query` made each query, so every `QUERY` line shows
`SELECT DISTINCT TOP 1000`, which is what the adapter sends now. (An earlier
set of recordings, made on 2026-12-20, used `TOP 2000`. They were replaced.)
Nothing in these files is invented.

- `tap_jf560_112.126_26.105.xml`: calibrated ACS/WFC exposures starting in a
  window round 2024-09-14 05:48 UTC at RA 112.125867059, Dec 26.104515196.
  This is the position of asteroid (327962) 2007 EJ151 in `jf560redq`, from
  JPL Horizons (observer: Hubble, `@-48`; astrometric) at EXPSTART + EXPTIME / 2
  = 2024-09-14 05:51:01.130 UTC. Two rows: `jf560redq` and `jf560reeq`, each
  337 s, target `J0728+2607`.
- `tap_empty.xml`: the same position 2 days earlier; no rows.
- `tap_without_top.xml`: the same query as the first file, but without
  `TOP`. It has the same two rows, and it ends with
  `QUERY_STATUS = OVERFLOW`.
- `tap_bad_column.xml`: the HTTP 400 body for a query naming a missing column.
- `tap_idj554_28.692_-0.153.xml` (recorded 2026-12-22): WFC3/UVIS exposures
  starting in a window round 2018-02-05 09:14 UTC at RA 28.6918, Dec -0.1530.
  Five rows (`idj554bzq`, `idj554c1q`, `idj554c3q`, `idj554c5q`,
  `idj554c7q`), each with ONE polygon in `s_region`.

What the live service showed (2026-12-20):

- MAST refuses `INTERSECTS` ("Unsupported ADQL feature"). So the adapter
  selects on the field centre (`s_ra`, `s_dec`) inside a larger box.
- Every answer to a query without `TOP` ends with a second `QUERY_STATUS`
  of `OVERFLOW`. This happens with any `MAXREC`, with no `MAXREC`, and with
  no rows at all. With `TOP` in the query there is no `OVERFLOW`, unless the
  service's own limit of 100,000 rows is reached. A cut at `TOP` is not
  reported, so the base class's row count must catch it.
- Each exposure comes back once for each of its files, so the query uses
  `SELECT DISTINCT`.
- Rows whose `obs_id` starts with `hst_` are Hubble Advanced Products. They
  repeat the same exposures, so the query leaves them out.

Checked against the headers of the `_flc` files (2026-12-22):

| Exposure | `t_min` | `EXPSTART` | `EXPEND` | `EXPTIME` (s) |
|---|---|---|---|---|
| jf560redq | 60567.24181284722 | 60567.24181286 | 60567.24572409 | 337.0 |
| jf560reeq | 60567.24754212963 | 60567.24754212 | 60567.25145462 | 337.0 |

`t_min` agrees with `EXPSTART` to 2 ms or better, and `t_exptime` equals
`EXPTIME`. Hubble header times are UTC. So the START, UTC and MJD
declaration is right.

An open question: `EXPEND - EXPSTART` is 337.93 s for `jf560redq` and
338.04 s for `jf560reeq`. That is 0.93 s and 1.04 s longer than `EXPTIME`. So
`(EXPSTART + EXPEND) / 2` is about 0.47 s (and 0.52 s) later than
`EXPSTART + EXPTIME / 2`. HSTCheck uses the first of these times. archcheck
uses the second. Both pass with the 1.0 s default tolerance, but a tighter
tolerance for 250 would need a decision on which mid-time is right.

Checked on 2026-12-22, for one footprint per CCD:

- ACS/WFC `jf560redq`: `s_region` has two polygons. Polygon 1 has the same
  centre as `SCI,2` of the `_flc` file (`CRVAL` 112.11618, 26.11800;
  `CCDCHIP = 1`), and polygon 2 as `SCI,1` (`CRVAL` 112.14799, 26.11370;
  `CCDCHIP = 2`). Only this exposure was checked, so the adapter uses the
  polygon's position as `ccd`, not a chip name. The asteroid is on polygon 1.
- WFC3/UVIS `idj554c5q`: a full frame, with `SCI,1` (`CCDCHIP = 2`) and
  `SCI,2` (`CCDCHIP = 1`) in the `_flc` file. `s_region` has one polygon,
  with the same centre as `SCI,1`. The other CCD has no polygon.
- In samples of the adapter's query without the position condition, every
  one of 400 ACS/WFC exposures had two polygons, and every one of 858
  WFC3/UVIS exposures (2016 to 2023) had one. Only the Hubble Advanced
  Products (`hst_` rows, which the query leaves out) had two polygons for
  WFC3/UVIS.

A finding from 2026-12-22: for ACS/WFC exposure `jfcpaoatq` (IC 1613, a
parallel exposure), MAST gives `s_ra`, `s_dec` = 16.0854, 2.0579. That is about
0.17 degrees from its CCDs (polygons near 16.25, 1.98). With the earlier
`FIELD_REACH_DEG` of 0.1, the search box did not return this exposure for a
position on its CCDs. `FIELD_REACH_DEG` is now 0.3 (see the module
docstring). This exposure is used in the tests only for its `s_ra`, `s_dec`
and outline, which were read from MAST on 2026-12-22.

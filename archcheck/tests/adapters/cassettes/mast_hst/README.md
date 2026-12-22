# mast_hst cassettes

Recorded live from MAST's TAP service
(`https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync`) on 2026-12-20. The
adapter's own `build_query` made each query. Nothing in these files is
invented.

- `tap_jffv42_162.413_10.931.xml`: calibrated ACS/WFC and WFC3/UVIS
  exposures starting in a window round 2025-02-25 11:54 UTC at RA 162.4132487,
  Dec 10.9310847. This is the first detection of the HSTCheck candidate
  CJHST10. Four rows: `jffv42k6q`, `jffv42k7q`, `jffv42kaq` and
  `jffv42kcq`, each 375 s, program 17797.
- `tap_empty.xml`: the same position 2 days earlier; no rows.
- `tap_without_top.xml`: the same query as the first file, but without
  `TOP`. It has the same four rows, and it ends with
  `QUERY_STATUS = OVERFLOW`.
- `tap_bad_column.xml`: the HTTP 400 body for a query naming a missing column.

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

Checked against the headers of the `_flc` files (2026-12-20):

| Exposure | `t_min` | `EXPSTART` | `EXPEND` | `EXPTIME` (s) |
|---|---|---|---|---|
| jffv42k6q | 60731.495788622684 | 60731.49578864 | 60731.50014114 | 375.0 |
| jffv42k7q | 60731.50236269676 | 60731.50236271 | 60731.50671521 | 375.0 |
| jffv42kaq | 60731.50862418982 | 60731.50862419 | 60731.51297669 | 375.0 |
| jffv42kcq | 60731.515198263885 | 60731.51519827 | 60731.51955077 | 375.0 |

`t_min` agrees with `EXPSTART` to 2 ms or better, and `t_exptime` equals
`EXPTIME`. Hubble header times are UTC. So the START, UTC and MJD
declaration is right.

An open question: `EXPEND - EXPSTART` is 376.06 s, about 1.06 s longer than
`EXPTIME`. So `(EXPSTART + EXPEND) / 2` is about 0.53 s later than
`EXPSTART + EXPTIME / 2`. HSTCheck submitted CJHST10 with the first of these
times. archcheck uses the second. Both pass with the 1.0 s default
tolerance, but a tighter tolerance for 250 would need a decision on which
mid-time is right.

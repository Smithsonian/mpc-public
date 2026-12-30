# mast_hst cassettes

Recorded live from MAST's TAP service
(`https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync`). The query files
(`tap_*` except `tap_bad_column.xml`) were recorded on 2026-12-29 with the
adapter's own `build_query`, so each `QUERY` line is what the adapter sends
now: `SELECT DISTINCT TOP 1000`, the calibration targets left out, and no sky
condition. Each answer therefore holds every exposure in its time window,
anywhere on the sky. (Earlier recordings, with `TOP 2000` or with a sky box,
were replaced.) Nothing in these files is invented. The file names give the
position used in the tests.

- `tap_jf560_112.126_26.105.xml`: every calibrated ACS/WFC and WFC3/UVIS
  exposure starting in a window round 2024-09-14 05:48 UTC. The tests use
  RA 112.125867059, Dec 26.104515196.
  This is the position of asteroid (327962) 2007 EJ151 in `jf560redq`, from
  JPL Horizons (observer: Hubble, `@-48`; astrometric) at EXPSTART + EXPTIME / 2
  = 2024-09-14 05:51:01.130 UTC. Two rows: `jf560redq` and `jf560reeq`, each
  337 s, target `J0728+2607`. No other exposure started in this window.
- `tap_id5905_level3.xml`: every exposure starting in a window round 2016-10-24
  06:21 UTC. Five WFC3/UVIS rows (`id5905brq` to `id5905byq`, 367 s each, target
  `2014MU69`). MAST gives all five calibration level 3, although each is a single
  exposure. The tests use a published observation of (486958) 2014 MU69.
- `tap_empty.xml`: a window on 2021-06-24, while Hubble was in safe mode
  (no science from 13 June to 16 July 2021); no rows.
- `tap_without_top.xml`: the same query as the first file, but without
  `TOP`. It has the same two rows, and it ends with
  `QUERY_STATUS = OVERFLOW`.
- `tap_bad_column.xml`: the HTTP 400 body for a query naming a missing column.
- `tap_idj554_28.692_-0.153.xml`: every exposure starting in a window round
  2018-02-05 09:14 UTC (the tests use RA 28.6918, Dec -0.1530). Five rows (`idj554bzq`, `idj554c1q`, `idj554c3q`, `idj554c5q`,
  `idj554c7q`), all WFC3/UVIS, each with ONE polygon in `s_region`.
- `tap_jfcpaoatq_16.291_1.962.xml`: every exposure starting in a window round
  2025-06-22 00:10 UTC. Eight rows: four WFC3/UVIS exposures of the prime
  program (`ifcpao...`) and four ACS/WFC parallels (`jfcpao...`). The tests
  use a position on CCD polygon 2 of `jfcpaoatq` (see below).

What the live service showed (2026-12-20):

- MAST refuses `INTERSECTS` ("Unsupported ADQL feature"). The adapter has no
  sky condition at all (see below).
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

## Why the query has no sky condition (2026-12-22)

`s_ra`, `s_dec` is not always the centre of the field. For the ACS/WFC
parallel exposure `jfcpaoatq` it is the prime target, IC 1613 (16.0854,
2.0579), 0.23 degrees from its farthest CCD corner. In samples of 3,000
exposures each from 2010, 2018 and 2024 (all WFC3/UVIS: see the query
below), 1 to 2% had a corner more
than 0.1 degrees from `s_ra`, `s_dec` (at most 0.13). A sky box on `s_ra`,
`s_dec` would need a margin that holds for every exposure. Leaving the sky
condition out avoids that, and it is cheap: the same query without a sky
condition, timed on 2026-12-22 at three dates (2010-07-27, 2018-07-15,
2024-09-14):

| Window | Exposures | Time |
|---|---|---|
| 1 hour | 1 to 8 | 0.3 to 0.9 s |
| 1 day (`max_window_days`) | 31 to 110 | about 1 s |
| 7 days | 169 to 336 | about 1 s |

All are far below the 1,000-row limit.

## Calibration frames (2026-12-22)

About 32,000 calibration exposures are in `ivoa.obscore` with the outline of
wherever Hubble pointed (for example `j8johchsq`, `DARK`). Rows whose `s_ra`,
`s_dec` is 0, 0 (about 30,000 more) are all calibration frames too. No row
in the adapter's selection has a NULL, empty or lower-case `target_name`.
In MAST's CAOM table `dbo.allpointing`, the exposures with `intenttype =
'calibration'` have exactly these target names: `DARK`, `TUNGSTEN`, `BIAS`,
`DEUTERIUM`, `DARK-NM`. `EARTH-CALIB` (Earth flats) was found in
`ivoa.obscore`. `ANY` is a pure-parallel exposure of the sky, not a
calibration frame.

## Calibration level 3 (2026-12-29)

Until this date the adapter asked for `calib_level = 2` only. It then matched none
of 15 published observations that were tried. A sample of one month in every two
years (three of the twelve months timed out; about 9,400 image rows) showed:

| Level | Name ends in | Image rows | What it is |
|---|---|---|---|
| 2 | a letter | 5,395 | a single exposure |
| 3 | a letter | 2,147 | a single exposure |
| 3 | `0` | 1,779 | an association (a group, with the summed exposure time) |

No name was found at both levels. In samples of 4 days, the time between start and
end of every level 3 single exposure agreed with its exposure time to about 1 s.

Published observations of five trans-Neptunian objects with the new query: 22 of
36 confirmed, all within 0.5 s of the mid-time. None had a START or END match.
The other 14 are: 4 whose WFC3/UVIS exposure matches in time but whose position is
outside MAST's single polygon (see the module docstring), and 10 from 2006 to
2008, when the cameras used were WFPC2 and ACS/HRC in every case that was looked
at. The adapter does not ask for those cameras.

The numbers below are from before this change, for level 2 only.

## Queries used for these numbers

Run on `https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync` with
`REQUEST=doQuery`, `LANG=ADQL`, `FORMAT=csv`. `SEL` stands for the adapter's
conditions: `obs_collection = 'HST' AND dataproduct_type = 'image' AND
calib_level = 2 AND instrument_name IN ('ACS/WFC', 'WFC3/UVIS') AND obs_id
NOT LIKE 'hst%'`.

```sql
-- samples for the distance from s_ra, s_dec to the CCD corners
-- (computed outside the database), for t0 = 55197, 58119, 60310.
-- This asked for both instruments, but with no ORDER BY the service
-- returned only WFC3/UVIS rows. So these are not random samples, and
-- the same query may return other rows another time; add
-- AND instrument_name = 'ACS/WFC' to sample ACS/WFC.
SELECT DISTINCT TOP 3000 obs_id, instrument_name, s_ra, s_dec, s_region
  FROM ivoa.obscore WHERE SEL AND t_min BETWEEN t0 AND t0 + 365
-- timing without a sky condition:
SELECT DISTINCT TOP 1000 obs_id, instrument_name, t_min, t_max, t_exptime,
       s_region, target_name
  FROM ivoa.obscore WHERE SEL AND target_name NOT IN (...) AND t_min BETWEEN a AND b
-- calibration frames, and missing names:
SELECT target_name, COUNT(DISTINCT obs_id) AS n FROM ivoa.obscore
  WHERE SEL AND s_ra = 0 AND s_dec = 0 GROUP BY target_name
SELECT COUNT(*) AS n FROM ivoa.obscore WHERE SEL AND target_name IS NULL
SELECT COUNT(*) AS n FROM ivoa.obscore WHERE SEL AND target_name = ''
SELECT COUNT(*) AS n FROM ivoa.obscore WHERE SEL AND target_name <> UPPER(target_name)
SELECT target_name, intenttype, COUNT(*) AS n FROM dbo.allpointing
  WHERE obs_collection = 'HST' AND instrument_name IN ('ACS/WFC', 'WFC3/UVIS')
    AND calib_level = 2 AND intenttype = 'calibration'
  GROUP BY target_name, intenttype
-- and the other way round (only ANY came back, as science):
SELECT target_name, intenttype, COUNT(*) AS n FROM dbo.allpointing
  WHERE obs_collection = 'HST' AND instrument_name IN ('ACS/WFC', 'WFC3/UVIS')
    AND calib_level = 2 AND intenttype = 'science'
    AND target_name IN ('BIAS', 'DARK', 'DARK-NM', 'DEUTERIUM', 'EARTH-CALIB',
                        'TUNGSTEN', 'ANY')
  GROUP BY target_name, intenttype
```

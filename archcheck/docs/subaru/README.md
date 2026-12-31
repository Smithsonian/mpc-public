# Subaru HSC (T09): what was searched, and what was found

Written 2026-12-30. The adapters are `smoka_hsc` (official archive) and
`cadc_subaru` (a copy of a part of it).

## Summary

- **SMOKA is the public archive of the Subaru Telescope.** It is run by the
  National Astronomical Observatory of Japan (NAOJ). For each year it publishes a
  text file with the public exposures of Hyper Suprime-Cam (HSC): start time,
  exposure time and pointing. So HSC observations can be checked.
- **99.95 % of the published T09 observations that we collected match an exposure in
  these lists:** 1,295,264 of 1,295,898, on 17,373 exposures of 364 nights. Almost all
  of them (99.4 %) are from one program code, 4. Of the 7,980 others, 93 % match.
- **With the default time tolerance of 1 s, 46 % of them would not match.** Observers use
  three different middles of the exposure. All three are reasonable, but only one agrees
  with what we measured on known asteroids. The proposed tolerance for T09 is 3.5 s. It
  has a cost: see "Known limits".
- **SMOKA should confirm, but not reject a missing exposure.** T09 is the whole
  telescope, and a few exposures are not listed.
- **NAOJ must be asked first.** SMOKA's `robots.txt` asks every robot to stay
  away. Both sources are "testing". See "How the data were collected".

## How the data were collected

- The 12 yearly lists: a person saved them in a web browser on 2026-12-30. No program
  loaded them.
- 14 pages of SMOKA's web site, 6 of them help pages: loaded one at a time with a
  command-line tool on 2026-12-30.
- Raw files: requested through SMOKA's data request service.

## The lists

`https://smoka.nao.ac.jp/status/obslog/HSC_<year>.txt`, 12 files from 2014 to
2025, 2 to 7 MB each. They are described at
`https://smoka.nao.ac.jp/help/help_afl.jsp` ("List of All Frames").

- One line for each exposure: 179,508 lines, of which 152,738 are exposures of
  the sky, on 990 nights from 2014-03-25 to 2025-05-07. All filters, exposure
  times and programmes are in the same file.
- The start time, the exposure time and the pointing equal the raw header's
  `UT-STR`, `EXPTIME`, `RA2000` and `DEC2000`, for 384 of 384 exposures of 18 nights.
- An exposure appears when it becomes public, 18 months or more after the night.
  On 2026-12-30 the help page said "2025. 5".
- A list does not say when it was made, up to which night it is complete, or how
  many exposures it should have. So the adapter knows how many exposures each list
  had on 2026-12-30. It refuses a list with fewer.

For many observations, reading one file for each year is less load for SMOKA than one
search for each night and field. It is also safer. SMOKA's news of 2025-11-07 says that its
position search did not work for nights from 2022-12-24 on, and that this was
repaired. The lists do not use that search.

Things that a reader of the lists has to know:

| What | Example | What the adapter does |
| --- | --- | --- |
| Seconds can be 60 (2 exposures) | `07:14:60.000`, HSCA173684XX | writes 07:15:00.000 |
| Tests have the type OBJECT too (1,484 exposures) | object name TEST | leaves them out |
| Real fields can have the mode LAUNCHER (184 exposures) | COSMOS | keeps them |
| The ecliptic coordinates are wrong from 2023-01-13 to 2024-04-16 | up to tens of degrees | does not use them |
| Two frames have an exposure time of 0 s | HSCA006026XX | leaves them out |
| No position angle and no end time | | uses a circle, and a larger time tolerance |

## Which middle is right

The shutter of HSC is a pair of moving screens. Each needs 1.2 s to cross the field
([Miyazaki et al. 2018](https://doi.org/10.1093/pasj/psx063), section 5). In 384 raw headers of 18 nights, `UT-END - UT-STR` is 1.85 s longer than `EXPTIME`
(median; 1.46 to 2.25 s). So there are three middles:

| Middle | Compared with `UT-STR + EXPTIME / 2` | Who reports it |
| --- | --- | --- |
| `UT-STR + EXPTIME / 2` (the lists give only this one) | 0; code 5 is about 0.5 s early | program codes 1 and 5 |
| the middle of `UT-STR` and `UT-END` | +0.9 s (0.7 to 1.1) | most observers, for example code 4 |
| `UT-END - EXPTIME / 2` | +1.8 to +2.3 s | code 3, and code 0 on some nights |

Known asteroids can show when the light was really collected. In 344 exposures from
2016 to 2019, the middle of the light was 0.9 s after the first middle. The places of
the asteroids came from orbits that use only Gaia data. The error is about 0.2 s,
because a constant shift of the measured positions by a few milliarcseconds would
look the same. So:

- The second middle agrees with the asteroids. It is the best one to report.
- The first one is too early, and the third one is about 0.9 s too late.
- The shutter moves across the field. So the middle also changes by up to 0.5 s between
  the centre and the edge.
- Single exposures can differ more. In 29 of the 344, the light was more than 2 s from
  the second middle. We do not know the reason.

archcheck compares only the times in the header. If all observers reported the second
middle, and the lists gave `UT-END`, the tolerance could be 1 s again.

## Published observations

All T09 positions that we could collect were compared with the lists: the
one-night file (ITF) of 2026-12-29, the unnumbered objects (UnnObs of
2026-06-03), and the numbered objects up to (42268) (a part of NumObs of
2026-06-03). They hold 1,297,871 different positions. 1,295,898 of them are from
the dates of the lists. An exposure counts if the position is within the field
circle and its edge margin.

| Reported time | Positions |
| --- | --- |
| a middle of an exposure, within 3.5 s | 1,295,264 |
| another instant of an exposure | 407 |
| the middle, but 34 to 39 s late: probably TAI, not UTC (81 from code 4) | 93 |
| the start of an exposure | 19 |
| the end of an exposure | 18 |
| no exposure in the lists | 97 |

In the next table, 100 % are the positions that lie in the field of an exposure and have a
time from one minute before its start to one minute after its end: 1,295,864, of which 7,955 are not from code 4. The other
34 of the 1,295,898 have no such exposure. They are a part of the 97 without an exposure;
63 of these have one in that range of time, but their time does not fit it.

| Tolerance | All that agree | Without code 4 |
| --- | --- | --- |
| 1 s (the default) | 53.6 % | 53.2 % |
| 1.5 s | 99.62 % | 56.9 % |
| 2 s | 99.90 % | 84.9 % |
| 3 s | 99.94 % | 91.7 % |
| **3.5 s (proposed)** | **99.95 %** | **93.5 %** |
| 4 s | 99.95 % | 93.7 % |

Most of the others that do not agree are from codes 5 and `%`. 231 of the 2,390
positions of code 5 are at another instant of the exposure.

Between 2 s and 3.5 s there are 683 more positions:

- 566 are from program codes 3 and 0. They look like real middles: many are
  `UT-END - EXPTIME / 2`, and on a few nights the end of the exposure seems to be
  written late.
- 116 are from program code `%`. They look like real middles too. Of the 831
  positions of this code, 589 are between +0.5 and +3.5 s, and only 5 are between -3.5
  and +0.5 s. This can be another middle, or a fixed error in the times. The lists cannot
  show which.
- 1 is from program code 1.

The usual wrong times are further away: a start is 15 s away for an exposure of 30 s,
and a middle in TAI is 35 to 37 s away (37 s since 2017).

The 97 positions without an exposure:

- 65 are from program code `%`, from 2024-07, 2024-08 and 2021-07. Perhaps their times
  are the middle of several exposures. We could not check this. This code has 831
  positions, and 147 of them are at another instant of an exposure.
- 5 are from Suprime-Cam, an older camera, in 2014 and 2015. CADC lists the
  exposures, and the times agree to 0.1 s.
- 4 are from two exposures of 2024-06-13 (numbers 326230 and 326236) that SMOKA
  does not list. The night has a fixed pattern of fields, and these two are
  missing in it.
- 9 are from one exposure of 2019-09-29, at 15:23:00.7. SMOKA lists HSCA184528XX
  before it and HSCA184532XX after it, but not HSCA184530XX. The same nine
  objects were also observed in other exposures of that night.
- The other 14 are single cases. Some have a time that is exactly 10 or 30 minutes
  wrong, or a position that belongs to another exposure. Not all are explained.

360 of the published positions were also run through archcheck itself, with T09 set to
active and the adapter reading the saved lists. They are published ones with a reference, chosen by
a rule: up to 18 of every kind of wrong time, then positions at a middle from each program
code and year in turn. All 292 at a middle PASS. The 68 others are UNVERIFIED. This checks the
adapter against the comparison above. It does not prove which time is right. The list of
these positions is not here, because it has exposure numbers from SMOKA's lists. It can
be added when NAOJ agrees.

## The footprint

The lists give the telescope pointing, but not the position angle of the camera.
So the outlines of the CCDs on the sky are not known, and the footprint is a circle.
It was measured on 357 exposures of 2016 to 2019, whose CCDs were tied to Gaia
stars:

| Quantity | Result |
| --- | --- |
| True centre minus the listed pointing | median 4.5 arcsec, at most 6.7 arcsec |
| Farthest pixel of a science CCD from the listed pointing | 0.8756 degrees |
| Radius that the adapters use | 0.90 degrees |
| Part of the circle that is on no CCD | 29 % (7 % gaps, 22 % outside the mosaic) |
| Positions on a CCD that the circle misses | 0 of 303,308 |

The published observations support this radius only a little, because only positions inside
the circle count as a match. All but one of the 1,295,264 that match are within 0.88 degrees
of the pointing. The last one is at 0.899 degrees, farther out than any CCD in the
exposures that we measured. If the circle were too small, there would be positions
with the right time just outside it. There are none between 0.90 and 0.98 degrees. Four
positions have the right time to 0.05 s, but are 0.98, 1.30, 2.15 and 4.45 degrees from the
pointing.

The 357 exposures were taken in the r and i bands, and none is newer than 2019.

If SMOKA gave the position angle (`INST-PA`), the adapter could use the outline of each CCD.
Be careful: the CCDs turn from north through west as `INST-PA` grows. This was
measured on 19 exposures with other angles than 0.

## Why SMOKA does not reject a missing exposure

- T09 is the obscode of the whole telescope. Subaru has other cameras. The
  adapter asks only for HSC.
- At least three exposures are missing, and published observations show that they
  were taken: HSCA184530XX of 2019-09-29, and HSCA326230XX and HSCA326236XX of
  2024-06-13.
- An exposure is listed only when it is public.

## Known limits

- **Very short exposures.** For exposures of 7 s or less, the start and the end are
  within 3.5 s of the middle, so they also PASS. The lists have 1,853 such
  exposures of the sky. None of the positions that we collected is from one of them: the
  shortest exposure used is 10 s. A tolerance that depends on the exposure time would remove this limit.
  That is a change of the core, so it is for the MPC to decide.
- **Positions on no CCD.** 29 % of the circle is on no CCD. A position there can PASS.
- **A list that is cut off.** The adapter knows how many exposures each list had. A new and
  longer list that is cut off after a whole line is not noticed, if it still has as many
  exposures as before. This can cost a confirmation, but it cannot reject.
- **Wrong times that pass by chance.** In a test with random times within 30 minutes of real
  exposures, 1.4 % passed with 3.5 s, and 0.4 % with 1 s. A start that is reported in
  TAI passes for exposures of about 67 to 81 s (since 2017; 63 to 77 s before July 2015, and
  65 to 79 s in between). These are 7.7 % of the exposures of the sky.

In the 12 lists, no time can match two exposures: the shortest pause between the end of
one exposure and the start of the next one of the same area is 29.8 s.

## The copy at CADC

CADC, the Canadian Astronomy Data Centre, has a copy of a part of SMOKA's list in
its TAP service (collection `SUBARU`). It can be used without a login.

- It has 28,322 HSC exposures from 2014-03-25 to 2016-06-02. It was last changed on
  2018-04-24.
- For 99 of 99 exposures of 2015-05-20 (from 06:00 UTC on), the start time equals
  SMOKA's.
- Of SMOKA's 34,545 exposures inside these dates, 6,223 are missing (18 %), for
  example at COSMOS.

So `cadc_subaru` is a fallback for 2014 to the middle of 2016.

**CADC's SSOIS is not used.** It lists newer HSC exposures, but its times are
wrong. For 437 exposures at COSMOS, they differ from CADC's own TAP service by up
to 59 s, and only 9 agree within 1 s.

## Other sources

| Source | Result |
| --- | --- |
| HSC-SSP PDR3 database (`frame` tables, proposed in issue #146) | Only the exposures of the HSC-SSP survey, to 2020-01-30. It has the corners of each CCD and the position angle. It needs a free account. It would add CCD outlines for the survey. Not tested |
| HSC Legacy Archive (HSCLA) | Reduced images of other programmes, to 2020. It needs an account. Not tested |
| JVO (Japanese Virtual Observatory) | No HSC or SMOKA service in the registry |
| STARS | Holds everything, but only for the observers |

## What to ask NAOJ

1. May the MPC read the yearly lists by machine, and how often? Each adapter object
   normally loads a file at most once a day. There are exceptions. If a file cannot be
   loaded or read, it is asked for again an hour after that try at the earliest. If only a
   line of it is bad, the file is loaded again within an hour after the line was found. This
   is at most 24 loads a day. If the server answers with an error 5xx, one load is up to 4
   requests. A new start of the program, or a second `Checker` in the same program, loads the
   files again. If this is too often, the MPC can keep a copy (question 2).
2. May the MPC keep a copy, and may some lines of the lists be public as test data?
   Until then, `tests/` has made-up lines. May a table of published observations give the
   numbers and exposure times of a few hundred exposures?
3. When are the lists renewed, and up to which night are they complete?
4. Which HSC exposures are not listed, and why (for example HSCA184530XX,
   HSCA326230XX and HSCA326236XX)?
5. Could the lists give `INST-PA` and `UT-END`? With `UT-END` the tolerance could be
   smaller. With `INST-PA` the adapter could check each CCD.
6. Is a service for machines planned?
7. Is a start like `07:14:60.000` the next minute, rounded to three decimals?
8. Could a list say how many exposures it has, and when it was made?

## Rules of this repository

`AGENTS.md` (rule 7) wants every request to be bounded by a time window, a region and a
number of rows. `smoka_hsc` cannot do this: SMOKA has only whole years as files, 2 to 7 MB
each. The adapter limits the number of requests and the rows that it gives back to the
core. It keeps the lists in memory, each for a day at most.

## Not covered

- Raw images and signals (Part B). SMOKA sends raw files after a request, so a
  small cutout cannot be read directly.
- Suprime-Cam. SMOKA has the same kind of list for it (1999 to 2017).
- Observations that were reported under 568, the older code for all of Maunakea.

## Acknowledgement

Based in part on data collected at the Subaru Telescope and obtained from the SMOKA, which
is operated by the Astronomy Data Center, National Astronomical Observatory of Japan (Baba
et al. 2002, ADASS XI, ASP Conf. Ser. 281, 298).

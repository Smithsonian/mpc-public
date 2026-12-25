# TESS (C57) validation record

Results of the validation steps in [tess-plan.md](tess-plan.md), section 2.
C57 stays `testing` throughout. Each step says what was fixed before it was
run, what was found, and what it does and does not show.

## A1. Independent positives, Sector 20 on (13 December 2026)

**Question.** For published C57 reports from sectors whose image times were
correct when first released (Sector 20 on), does the adapter find the image
and match the reported time to its mid-time, on a CCD that holds the
position?

**Fixed before the run** (in the script's docstring):

- Population: every published C57 observation dated 2019-12-24 or later of
  the numbered asteroids 1001-1030, 2001-2025 and 7001-7015, from the MPC
  observations API. 40 of these objects have such data: 101,711
  observations.
- Sample: 2 observations per (object, year-month), drawn with a fixed seed.
  191 observations, from 23 sectors (22-73), all four cameras, all three
  cadences (1800 s: 12, 600 s: 155, 200 s: 24).
- Pass criterion: PASS / MID_MATCH, |reported − image mid-time| ≤ 1 s.
  Every other result is investigated; none is dropped.

**Where the data come from.** The script (`probe`) asks the MPC's public
observations API (`https://data.minorplanetcenter.net/api/get-obs`, output
format `ADES_DF`) for every published observation of each object, and keeps
those with `stn` C57. Each record carries the published ADES fields,
including `obstime`, `ra`, `dec`, `obsid`, `trksub` (the tracklet name the
submitter gave, ADES `trkSub`), `ref` (the MPS that published it) and
`rmsra`. Each sampled record's time and position were then checked with
archcheck, which found the matching TESS image at MAST; the sector, camera
and CCD below come from that image's file name.

Script and raw results: [validation/tess-a1/](validation/tess-a1/)
(`results.jsonl` holds the 191 checked records; the full download is not
kept, and `probe` fetches it again). The run sent only published positions,
to MAST TESScut. It took 12.6 s per observation (median), 74 s at most.

### Results

| Result | n | Reported − image mid-time | Where |
| --- | ---: | --- | --- |
| PASS / MID_MATCH | 157 | −2.2 to +2.1 ms (median −1.0 ms) | Sectors 22-50, all 4 cameras, 16 CCDs |
| Time is the image start | 24 | −100.0003 to −100.0019 s | every sampled report in Sectors 71-73 (200 s images) |
| Time is 69.18 s late | 10 | +69.1824 to +69.1858 s | Sector 45 CCD 4-3 (6) and Sector 50 CCD 1-4 (4) |

At the time of the run, the 34 wrong times gave UNVERIFIED / INCONCLUSIVE
(TESScut could not reject), and no check failed with an error. Under README
rule 17 as decided later the same day, all 34 are now REJECT, with the image
mid-time in the hint: they are positive evidence of a wrong time.

**1. The adapter works for correct reports.** 157 of 157 reports in
sectors 22-50 that were not affected by findings 2 and 3 match an image
mid-time to 2.2 ms, against a tolerance of 1 s. This holds for all four
cameras. So, from Sector 20, the FFI times include the camera readout
stagger (0 to 1.5 s), as NASA states; without it, cameras 2-4 would be off
by 0.5-1.5 s. The ms-level scatter is about the precision of the reported
times (1 ms) plus small differences in the time conversion.

**2. Reports in Sectors 71-73 give the image start, not the mid-time.**
All 24 sampled reports of the 200 s era are 100.000 s (half an exposure,
to 2 ms) before the image mid-time. This was checked two ways: against the
header times, and against the image file name, which records the start
(for example `tess2023320193508…`: 19:35:08, reported 19:35:07.726). ADES
`obsTime` is the mid-time, so these times are 100 s early. The population
holds 2,855 observations of the 200 s era (dated from 2022-09-01), all with
`ref` MPS 250xxxx. Only 24 of them were checked; whether every one is
affected is not known.

**3. Some reports are 69.18 s late.** 10 sampled reports are 69.18 s
after the image mid-time: 6 on Sector 45 CCD 4-3 (all with `trksub`
starting `LTTP7`) and 4 on Sector 50 CCD 1-4 (`trksub` starting `LT9oP`).
69.18 s is TT − UTC (69.184 s), so these times look like TT given as UTC.

What was measured, and what was not:

- *Measured:* those 10 reports. In the same sample, every other report in
  Sector 45 (17, on 6 other CCDs) and Sector 50 (4, all on CCD 2-3), and
  the Sector 46 reports on CCD 4-3 (`trksub` `LTTPX…`), pass.
- *Not measured:* how far the problem extends. The sample suggests it is
  confined to particular sector-CCD sets, perhaps processed together by
  the submitter, but 10 bad and a few dozen good reports cannot show that.
- *Not checked (an assumption):* that a `trksub` prefix marks one sector
  and CCD. In the sample the names seem to follow camera and CCD (`LT7`
  with 1-1, `LT8` with 1-2, `LTT` with 4-3), but `LT9` occurs on both 1-3
  and 1-4. In the population, 3,771 observations have `trksub` starting
  `LTTP7` and 1,864 starting `LT9oP`. Step A1b (below) tested this
  assumption on 40 more observations, and it held.

**On-sky size.** From each tracklet's own published motion (0.004 to
0.020 arcsec/s), the time errors in findings 2 and 3 move the position along
the track by 0.35 to 1.35 arcsec. The stated `rmsRA` of these reports is
usually 0.71 arcsec. So the errors are systematic and about as large as the
stated uncertainty, though small against the 21 arcsec pixels.

### A1b. Does a tracklet-name prefix mark the late reports?

Run the same day, after A1, to test the assumption in finding 3. Fixed
before the run (script docstring): from the same population, excluding
the 191 already checked, 10 random observations with `trksub` starting
`LTTP7`, 10 starting `LT9oP` (group "prefix"), and 10 other observations
in each of Sectors 45 and 50 (group "control"). Prediction, if the prefix
marks the late reports: every "prefix" observation is 69.18 s late on
Sector 45 CCD 4-3 or Sector 50 CCD 1-4, and every "control" observation
passes. Raw results: `validation/tess-a1/prefix_results.jsonl`.

| Group | n | Result | Images | Reported − image mid-time |
| --- | ---: | --- | --- | --- |
| prefix | 20 | 20 TIME_MISMATCH (TT as UTC) | Sector 45 CCD 4-3: 10; Sector 50 CCD 1-4: 10 | +69.1823 to +69.1858 s |
| control | 20 | 20 PASS | Sector 45 CCDs 1-3, 1-4, 4-1, 4-4; Sector 50 CCD 2-3 | −1.7 to +2.1 ms |

The prediction held for all 40. Limits:

- The prefix group comes from 10 tracklets of 4 objects: random
  observations favour long tracklets (7 of the 10 `LTTP7` draws are from
  one tracklet). The control group comes from 15 tracklets of 6 objects.
- No control observation fell on Sector 50 CCD 1-3, so whether other `LT9`
  tracklets there are late is not tested.
- So, for these 40 objects, the late reports are very likely the
  observations with `trksub` starting `LTTP7` or `LT9oP` (5,635), but
  not every one of them was checked, and other objects may have other
  late sets with other names.

### What this does and does not show

- It shows that Part A finds the right image and mid-time for correct
  reports, across sectors, cameras and cadences, and that it identifies
  wrong times (start time, TT given as UTC) instead of passing them.
- The 1800 s era is thin: 12 reports, all camera 1.
- Sectors 1-19 were excluded on purpose. They are investigated in MPC Jira
  MPC-3915.
- The sample is 40 asteroids numbered 1001-7015. All 191 sampled records
  have `trksub` names starting `LT`, which suggests one submitter (the
  records have no submitter field). Other submitters are not tested.
- Findings 2 and 3 are counts in a sample. The number of affected
  observations in the whole MPC is not known; MPC-3915 is the place to
  measure it.

### Changes made because of this step

- The hint now names the diagnosis: "The reported time matches the start
  of the exposure, not its mid-time." Before, the TESS result said only
  that the index can miss exposures.
- Policy (README rule 17): a positively identified wrong time is rejected,
  even by a source that can only confirm, with the correct time in the
  hint.

## A2. Completeness of the search (13 December 2026)

**Question.** When an image exists at MAST, does the adapter's search
(TESScut for sector and CCD, the MIT schedule for days, the `stpubdata`
bucket listing for file names) find it, in every cadence era, at day and
year boundaries, next to data gaps and near CCD edges? This is item 4 of
Part A in the plan.

**Ground truth.** MAST's download scripts, one per sector
(`tesscurl_sector_N_ffic.sh`), list every calibrated full-frame image in
MAST's product database. They do not depend on the three services the
adapter uses.

**Fixed before the run** (in the script's docstring): 23 sectors (1, 7,
13, 19, 20, 23, 26, 27, 35, 45, 47, 55, 56, 63, 70, 74, 80, 87, 90, 100,
105, 110, 111), covering the 1800, 600 and 200 s eras; fixed random seed;
the three tests below and their pass criteria. Only synthetic positions
(computed from the image WCS) were sent to TESScut. No MPC observation was
used.

Script and raw results: [validation/tess-a2/](validation/tess-a2/)
(`listings.json`, `inject.jsonl`, `edges.jsonl`). The truth lists (about
100 MB) are not kept; `lists` downloads them again.

### Test 1. Bucket listings

For 3 random (camera-CCD, day) cells per sector, the bucket listing of the
day was compared with the truth list for that cell.

**Result: 69 of 69 identical.** No image was missing from the listing, and
there was no extra file.

### Test 2. Injection

For each sector, images were drawn from the truth list: (a) a random image
with a pixel at least 100 px from every edge; (b) the first or last image
next to a data gap, with a pixel 2-5 px inside an edge or corner; (c) the
image that contains 00:00 UTC; (d) the image that contains 1 January, if
the sector has one. The image header gave the mid-time (UTC), and the WCS
gave the position. The full checker had to return PASS / MID_MATCH with
that image.

**Result: 70 cases.**

- **60 PASS, with the same image.** This includes every 00:00 UTC case
  that could be made and both 1 January cases (Sectors 20 and 47).
- **3 UNVERIFIED / INCONCLUSIVE** (Sectors 13, 105 and 110). All three
  positions are 3.7-5.6 px inside the row-1 edge of the CCD. TESScut did
  not list the CCD, so the search found no image. The image exists and
  holds the position. This is a real completeness failure; see Test 3.
- **7 cases could not be made** (Sectors 23, 47, 63, 80, 87, 90, 100). The
  drawn image has **no sky WCS** in its header (no `CTYPE` or `CRVAL`), so
  no position could be computed. 5 of the 7 are images next to a data gap.
  These images exist at MAST and are listed.

**Separate check of the no-WCS images.** A good image from Sector 47,
CCD 4-2 (starting 2022-01-06 20:18:55 UTC), next to images without a WCS,
was checked at its own position and mid-time. The result was UNVERIFIED /
API_ERROR for the whole search, because the adapter could not read the
neighbouring image. An image 30 minutes later, away from them, passed.
So one image without a WCS can stop the check of a correct report in a
nearby image. It never causes a rejection.

### Test 3. Where TESScut's footprint ends

Added after Test 2 and fixed before its run. For one image of each of the
16 CCDs of Sector 105, and of CCDs 1-4, 2-1, 3-2 and 4-3 of Sector 13,
points were placed at 10, 50 and 90 % along each edge and on the diagonal
at each corner. Each point was moved inwards by 0.5, 1, 2, 4, 8, 16, 32
and 64 px. Each position was sent to TESScut exactly as the adapter sends
it (radius 0.01°). The record is the smallest distance at which TESScut
listed the CCD. 320 points, 20 CCDs.

**Result.**

| Edge | Points | Smallest distance listed |
|---|---|---|
| column 45 (first science column) | 60 | 0.5 px, all |
| column 2092 (last science column) | 60 | 0.5 px, all |
| row 2048 | 60 | 0.5 px, all |
| corners (diagonal) | 80 | 0.5 px, all |
| row 1, at 10 % and 90 % | 40 | 2 px (20) or 4 px (20) |
| row 1, at 50 % | 20 | 8 px, all |

The row-1 edge was the same on all 20 CCDs in both sectors: one end needs
2 px, the other 4 px, and the middle 8 px. (The steps are 0.5, 1, 2, 4,
8 px, so "8 px" means more than 4 and at most 8.) This matches the 3
misses in Test 2. TESScut's footprint ends up to about 8 px (about
170 arcsec, 0.05°) short of the row-1 edge. Why is not known. Every
other edge is listed to within 0.5 px.

### What this does and does not show

- The day listings and the file names are complete in every sample.
- Day and year boundaries work, but only 2 cases cover 1 January.
- Positions within about 8 px of row 1 can be missed. For a moving object
  this is a small strip, but it is not zero: the result is UNVERIFIED,
  never a rejection.
- Images without a sky WCS are not rare next to data gaps. How many there
  are in the whole archive was not measured.
- Sector 111 was partial in the download scripts (it ended on
  2026-12-09).
- The search took 12.3 s per check (median), about the same as A1.

### Changes made because of this step (agreed 13 December 2026)

1. **Row-1 edge.** TESScut is now asked with 0.1° more radius than the
   region (0.10° for one position). The image WCS, not TESScut, still
   decides whether the position is on the CCD. A larger radius can list
   more CCDs; the cap of 12 listings is unchanged, and reaching it gives
   UNVERIFIED, never a rejection.
2. **Images without a WCS.** One such image made the whole search
   API_ERROR. Now it is an image whose coverage is `unknown` (README
   rule 18). It matters only if the reported time falls in it; then the
   result is UNVERIFIED / INCONCLUSIVE, with a hint that names the image.
   Otherwise it is ignored. A header with a partial or invalid WCS is
   still an error. The real Sector 47 header is a test fixture
   (`nowcs.fits.header`).

**Checked live after both changes (13 December 2026).** The 3 row-1
cases of Test 2 (Sectors 13, 105, 110) now give PASS / MID_MATCH with the
same image. In Sector 47, CCD 4-2, a report at the mid-time of the good
image that starts at 20:18:55 UTC now passes (before: API_ERROR), and a
report at the mid-time of the image before it, which has no sky WCS,
gives UNVERIFIED / INCONCLUSIVE with that image named in the hint.

## B1. Known asteroids, and controls (24 December 2026)

**Question.** At the position JPL Horizons predicts for a known asteroid,
does the Part B point-source fit (`archcheck.imaging.tess.measure_ffi`)
find signal? And how often does it find "signal" where the asteroid is
not? Part B is diagnostic only: this step decides nothing, and C57 stays
`testing`.

**Fixed before the run** (in the docstring of
[`tess_b1.py`](validation/tess-b1/tess_b1.py), committed before any
sampled image was measured):

- Population: published C57 observations from 2019-12-24 on, of the
  numbered asteroids 3001-3040, 10001-10040 and 20001-20040, chosen to
  spread brightness. None was used in step A1 or in the tests.
- Sample: one observation per (object, year-month), then up to 50 per
  group, with a fixed seed. The C57 report only picks the image.
- Image: the one Part A matches to the report, whatever its decision.
- Truth: JPL Horizons as seen from TESS (`500@-95`), at the image's
  mid-time.
- Measurements, each with `measure_ffi` and its defaults: **A** at the
  Horizons position; **R** at the reported position; **D** 5 pixels
  (105″) away, perpendicular to the motion; **T** at A's sky position in
  the image of the same CCD about one day away, when the asteroid has moved
  on (by 10-144 pixels here).
- No thresholds. Every sampled observation is reported.

**What changed after the design was fixed.** Two things, both recorded in
the data:

1. 12 of the 89 observations failed in every measurement with "invalid
   TESS PRF samples or normalization". Some PRF files at MAST sum to
   80.978 rather than 81, because light falls off their 117 by 117 grid,
   and the loader's check was exact. The check now allows 0.1%, with a test
   (#127). Only those 12 were measured again; their first-run rows are in
   [`results_run1_prf.jsonl`](validation/tess-b1/results_run1_prf.jsonl).
2. The results showed that only a difference with the image a day away
   separates asteroids from blank sky (below), and the design had no
   blank-sky control for that difference. So a `controls` step, added
   after the first results, measures position D in the image used for T
   ("DT"). D - DT is the blank-sky spread of A - T.

**Sample.** 89 observations: 50, 32 and 7 from the three groups (few
fainter asteroids have C57 reports). Reported magnitudes 15.2-19.6; all
four cameras; exposures of 1800 s (10), 600 s (62) and 200 s (17). Part A
matched an image to every report: 62 PASS / MID_MATCH, 17 REJECT /
START_TIME, 4 REJECT / TIME_MISMATCH and 6 UNVERIFIED / INCONCLUSIVE. The
predicted motion during an exposure is under 1 pixel for all of them. All
356 measurements and 89 controls succeeded after the fix.

### Results

Each quantity as 10th / 50th / 90th percentile, n = 89
([`analysis.txt`](validation/tess-b1/analysis.txt)).

| Measurement | S/N (free fit) | Forced S/N | Reduced χ² |
|---|---|---|---|
| A: Horizons position | -7.7 / 18.0 / 162 | -38.6 / 6.9 / 65.1 | 4.8 / 204 / 9177 |
| R: reported position | 0.3 / 18.0 / 144 | -38.6 / 7.0 / 62.8 | 4.8 / 203 / 9202 |
| D: 105″ away | -23.5 / 9.2 / 245 | -45.0 / -8.1 / 55.3 | 3.5 / 175 / 8365 |
| T: same sky, a day away | -28.2 / 3.8 / 151 | -54.5 / -6.0 / 22.6 | 5.3 / 210 / 9298 |

| Difference, forced S/N | 10th / 50th / 90th | ≥ 3 | ≥ 5 | ≥ 10 |
|---|---|---|---|---|
| A - T (asteroid) | 4.3 / 9.5 / 37.0 | 99% | 81% | 47% |
| D - DT (blank sky) | -1.65 / -0.37 / 0.94 | 1% | 1% | 0% |

A - T ≥ 5, by reported magnitude: 100% at 15-16 (n = 7) and 16-17
(n = 19), 86% at 17-18 (n = 43), 45% at 18 and fainter (n = 20). D - DT
≥ 5 in 1 of 89. By exposure time: 100% of 1800 s images, 90% of 600 s,
35% of 200 s.

### Findings

**1. In one image, the fit cannot tell an asteroid from blank sky.**
Positions with no asteroid reach S/N 5 as often as those with one, at
magnitude 18 and fainter (D 65%, A 45%), and in 60% of D positions
overall. The 7 by 7 stamp spans 147″, and stars in it dominate: the
median reduced χ² is about 200, and 520 on camera 1, nearest the
ecliptic. The free fit reaches the edge of its 1-pixel search for about
half of the asteroids, at every magnitude, so its position says little:
the fitted position is a median 20″ (1 pixel) from Horizons, while the
reported positions are a median 1.5″ from it. R and A agree closely,
as expected when the reports are good to a small fraction of a pixel.

**2. The difference with the same sky a day later separates them.**
Forced at the predicted position, A - T is at least 5 for 81% of the
asteroids and D - DT for 1% of the blank positions. D - DT has a spread
of about 1, so the pipeline's pixel errors fit the difference of two
images well, though they do not fit a single image. Every asteroid
brighter than 17 passes 5. The fainter ones that do not are mostly in
200 s images (Sector 72).

**3. The one blank-sky outlier** (D - DT = 6.7) is in Sector 28,
camera 1, a 1800 s image: possibly a variable star or another moving
object. It has not been inspected.

**4. A prototype bug** (the PRF check) was fixed in #127.

### What this does and does not show

It shows that, at a predicted position, the difference of the image and
the same sky a day away gives a signal for most known asteroids brighter
than 18 and almost never on blank sky. It does not show:

- how faint a source can be found (no injected sources yet, and only 20
  observations fainter than 18);
- anything about objects moving fast enough to trail (all moved under 1
  pixel per exposure);
- the false-detection rate near bright stars, variable stars or other
  moving objects, beyond these 89 positions;
- that the single-image measurements are of any use alone. They are not,
  in crowded fields.

Using another image of the same sky is the absence test of Part C: it
needs no orbit, only the reported position, but its result depends on the
other image also being usable.

### Next

- Make the difference with an image a day away (or several) part of the
  Part B measurement, and report it beside the single-image fit.
- Injected PRF sources at known fluxes, to measure completeness by
  magnitude and exposure time.
- Measure the false-detection rate of the difference on more blank
  positions, including near bright and variable stars.
- Then repeat this step on a fresh sample.

## B2. Injected point sources (24 December 2026)

**Question.** How bright must a point source be for the forced difference
with the same sky a day away (`difference_ffi`, the measurement that
worked in step B1) to find it, by exposure time? Is the flux it measures
right?

**Fixed before the run** (in the docstring of
[`tess_b2.py`](validation/tess-b2/tess_b2.py)):

- Positions and images: B1's 89 blank positions D, in B1's image A (the
  target) and B1's image T a day away (the reference).
- Injection: the PRF that `measure_ffi` loads there, scaled to a flux and
  added to the target stamp at D, with the source's own Poisson noise.
  Nothing is added to the reference.
- Fluxes: TESS magnitudes 14 to 20 (15,000 e/s at magnitude 10), and zero.
- No thresholds.

**What changed.** The design was meant to be committed before the run,
but a lint warning stopped the commit command and the run went ahead. The
script was committed afterwards exactly as it ran (it was not changed in
between), and its lint fixes are a separate commit.

**Results** ([`analysis.txt`](validation/tess-b2/analysis.txt)): the
fraction of injections with difference S/N ≥ 5, and the median measured
over injected flux.

| TESS mag | All (89) | 1800 s (10) | 600 s (62) | 200 s (17) |
|---|---|---|---|---|
| 16.0 | 100%, ×0.98 | 100%, ×1.00 | 100%, ×0.98 | 100%, ×0.95 |
| 17.0 | 76%, ×0.96 | 100%, ×1.00 | 89%, ×0.96 | 18%, ×0.88 |
| 17.5 | 28%, ×0.93 | 80%, ×0.99 | 27%, ×0.93 | 0%, ×0.84 |
| 18.0 | 2%, ×0.88 | 0%, ×0.99 | 3%, ×0.88 | 0%, ×0.77 |
| 18.5 | 1%, ×0.78 | 0% | 2% | 0% |

At zero flux, the difference S/N has median -0.37 and standard deviation
1.24, and reaches 5 at 1 of 89 positions (B1's outlier). Brighter than 16,
every injection is found, with the flux right to 2% or better. Fainter,
the measured flux is low by about 0.4 of its error, the offset seen at
zero flux.

**Findings**

1. **Where half are found (S/N ≥ 5):** about magnitude 17.7 in 1800 s
   images, 17.3 in 600 s and 16.6 in 200 s. At S/N ≥ 3 the limits are
   about half a magnitude fainter, with 1 null in 89 above 3.
2. **The flux is unbiased for bright sources,** and slightly low near the
   limit. The offset at zero flux (-0.37 of the error) is probably from
   stars that change a little between the two images or near the edge of
   the stamp; it has not been investigated.
3. **A single image is no use below magnitude 16:** with nothing
   injected, 60% of these positions already reach single-image S/N 5.
4. **Consistent with B1:** B1's asteroids are reported in V or G, about
   0.5-1 magnitude fainter than in the TESS band. B1's recovery (86% at
   reported 17-18, 45% fainter) matches these limits.

**What this does and does not show.** The injected sources have exactly
the model PRF and do not trail, so real sources will be found a little
less often. The 1800 s and 200 s groups are small (10 and 17 positions).
The positions are B1's, so all lie in fields where TESS reports were
made.

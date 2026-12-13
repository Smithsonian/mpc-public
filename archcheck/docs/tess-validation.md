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
   API_ERROR. Now it is an image whose footprint is `unknown` (README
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

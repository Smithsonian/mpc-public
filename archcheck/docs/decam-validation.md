# DECam (W84) image-check validation record

Results of the validation study for the DECam image check described in
[decam-image-plan.md](decam-image-plan.md). The image check is diagnostic
only: it decides nothing. Each step says what was fixed before it was run,
what was found, and what it does and does not show.

## B1. Known TNOs and Centaurs, and blank sky (28-29 December 2026)

**Question.** In archival DECam exposures, does the image check
(`archcheck.imaging.decam`) find the signal of known numbered TNOs and
Centaurs at their JPL Horizons positions, and does it separate them from
blank positions? Does the difference with another exposure of the field
separate them better? Only detections bright enough for a single exposure
are in scope; nothing here stacks images.

**Fixed before the run** (the script's docstring, committed before any
sampled image was measured):

- Population: the numbered objects in the MPC's lists of TNOs and
  Centaurs. A random 400 of them, drawn with a fixed seed, were checked
  for published W84 observations.
- Sample: up to 2 observations per object, from different nights, at
  most 60 in all.
- Part A: the raw exposure from `NoirlabArchiveAdapter` whose mid-time is
  within 2 s of the reported time. With no such exposure, the observation
  is reported as unmatched and not measured.
- Truth: JPL Horizons, astrometric position from site W84 at the
  exposure's mid-time, with its rates, V magnitude and 3-sigma
  uncertainty.
- A: the forced measurement at the Horizons position. D: the same at a
  blank position 20″ east (west if east is off every CCD). The blank
  position is not checked for stars.
- Reference: another exposure in the same filter, 2 hours to 30 days
  away, nearest first; the first of up to 3 that covers the position is
  used. T and DT: the forced measurement there at A's and D's positions.
- Reported without thresholds. Every observation is reported.

**Where the data come from.** The MPC's TNO and Centaur lists and its
observations (get-obs), the NOIRLab Astro Data Archive for the exposures
and pixels, and JPL Horizons for the truth. Script and results:
[validation/decam-b1/](validation/decam-b1/). `sample.json` holds the 60
sampled observations, `results.jsonl` the measurements, and
`analysis.txt` the full printed analysis. `results_run1_errors.jsonl`
keeps the first run's failed rows. `unmatched.txt` (from
`unmatched_probe.py`) lists the exposures nearest each unmatched
observation. The population file (1.7 MB) is not kept; `probe` fetches it
again.

**What changed after the design was fixed.** All of it is in the git
history:

1. The first run (28 December) measured 36 observations. 15 failed for
   reasons in the prototype or the archive, not in the measurement:
   - 6 exposures from 2013: Part A's fallback source names them
     `dec<number>`, which the prototype refused. They are now matched by
     mid-time alone.
   - 5 exposures from 2017 whose only processing is labelled `vx`, and
     which the prototype did not recognise. Other processings (`vx`,
     DES's `d1`, the Legacy Surveys' `ls11`) are now used when there is
     no numbered Community Pipeline version.
   - 1 VR image with no MAGZERO. It is now measured; only its difference
     with another exposure is lost.
   - 1 reference search that reached the archive's 500-row cap. Such a
     search is now split in time.
   - 2 archive timeouts.

   After those fixes, only those 15 were measured again (29 December).
   All 15 measured.
2. Both runs measured whole CCD extensions from the archive. The faster
   cut-out route (Data Lab, with the CCD layout) is not used when the
   headers are already in hand, as they are here; it gives the same flux
   (checked live on 5 exposures).
3. The check of unmatched observations (`unmatched_probe.py`) was added
   after the results. It is not part of the fixed design.

**Results** (51 measured, 9 unmatched):

| | S/N 10th / 50th / 90th | ≥ 3 | ≥ 5 | ≥ 10 | n |
|---|---|---|---|---|---|
| A, object | 2.3 / 6.9 / 63.6 | 80% | 65% | 37% | 51 |
| D, blank | −1.8 / 0.0 / 1.8 | 6% | 4% | 4% | 51 |
| A − T, difference | 1.1 / 3.6 / 26.4 | 59% | 41% | 24% | 29 |
| D − DT, blank difference | −1.4 / 0.0 / 1.3 | 3% | 0% | 0% | 29 |

By Horizons V magnitude (A ≥ 5 / A − T ≥ 5):

| V | n | A ≥ 5 | A − T ≥ 5 |
|---|---|---|---|
| < 20 | 5 | 100% | no reference |
| 20-21 | 2 | 50% | 50% |
| 21-22 | 12 | 75% | 71% |
| 22-23 | 16 | 50% | 43% |
| > 23 | 16 | 62% | 0% |

- **Bright objects are found.** All 5 objects brighter than V 20 reach
  S/N 5, with a median of 34.
- **Blank positions rarely reach S/N 5.** 2 of 51 do (S/N 45 and 10).
  The first is beside a bright source: half of its stamp's neighbouring
  pixels are masked as another source. It has no reference. The second
  is a fixed source: it is also there in the reference a day later
  (S/N 6.9).
- **The difference removes most of what the blank positions show.** No
  blank position reaches S/N 5 in the difference (29 with a reference).
  One reaches 3.4: the fixed source above, which does not cancel
  exactly.
- **The free fit agrees with the truth.** Its median offset from the
  Horizons position is 0.14″ (90th percentile 0.97″). The median
  Horizons uncertainty is 0.13″.
- **The faint end is weak.** Above V 23, A reaches S/N 5 in 10 cases.
  Only 3 of those have a reference, and their differences are 1.3-2.6.
  Even with a perfect reference the difference would be about S/N 6/√2
  ≈ 4. Reports this faint need stacking, which is out of scope.
- **Only 29 of 51 have a reference** in the same filter within 30 days
  that covers the position.
- **The model fits.** The reduced chi-squared has a median of 1.05 for
  both A and D.

**Unmatched observations** (9; see `unmatched.txt`):

- 2 report the exposure's start, not its mid-time. For both, an exposure
  starts within 0.4 s of the reported time (90 s exposures, 2013 and
  2014).
- 5 (from 2015 and 2016, 40 s exposures) are 60-80 s after the nearest
  exposure's mid-time, and 40-60 s after it ended. These may be times
  from stacked or combined images; this study does not say which.
- 1, from 2015, is 5.2 s from the nearest mid-time, inside the exposure
  but outside the 2 s match.
- 1, from 2022, has no DECam exposure within 10 minutes and 1.2° in the
  archive.

**What B1 does and does not show.**

- It shows that the forced measurement finds known objects brighter than
  about V 22 in single DECam images, and that blank sky rarely produces
  a false signal, alone or in the difference.
- The sample is TNOs and Centaurs, which move slowly (a few ″/hour), so
  their images are not trailed. Faster objects, such as NEOs and
  main-belt asteroids, are not tested.
- The blank positions are 20″ from the object, not chosen to avoid stars.
  So the 2 false signals in 51 are a rough rate only.
- Nothing was injected. The faint limit is not measured.
- 51 observations of 31 objects is small; the percentages above have
  wide uncertainties.

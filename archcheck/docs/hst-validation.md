# Hubble (250) image-check validation record

Results of the validation study in [hst-image-plan.md](hst-image-plan.md),
section 5. The image checks are diagnostic only: they decide nothing, and
250 stays `testing` throughout. Each step says what was fixed before it was
run, what was found, and what it does and does not show.

## B1. Known asteroids, and blank sky (24 December 2026)

**Question.** At the position an ephemeris predicts for a known asteroid,
does the prototype trail measurement (`archcheck.imaging.hst.measure_flc`)
find the asteroid's trail? And how often does it find a "trail" at a
position with no known asteroid?

**Fixed before the run** (in the script's docstring, committed before any
sampled trail was measured):

- Population: every trail in Kruk et al. (2022, A&A 661, A85, table A1)
  identified with a numbered asteroid, on ACS/WFC or WFC3/UVIS: 452 trails
  of 294 asteroids, 2002-2021. Kruk et al. found and identified the trails;
  nothing in this study chose them.
- Sample: 150 trails, drawn with a fixed seed; one exposure of each,
  drawn from the exposures in which the trail was seen.
- Truth: JPL Horizons, as seen from Hubble (`500@-48`), astrometric RA and
  Dec at the exposure's mid-time. Nothing from Kruk et al. is used as
  truth. Horizons reproduces the position in our recorded test of (79184)
  to 0.00001″.
- Measurement A: `measure_flc` at the Horizons position, with its
  defaults (trails up to 8″, a search 1″ around the position). This is
  what the prototype does with a report that gives only a position and a
  time.
- Measurement B: where the predicted trail is longer than 6″, the same
  with a longer length limit (1.5 times the prediction, at most 30″). This
  stands in for a limit taken from the submitter's own tracklet.
- Blank sky: in each exposure, one position 20″ from the asteroid,
  perpendicular to its motion. It is not checked for stars or galaxies.
- Reported without thresholds. Every sampled trail is reported.

**Where the data come from.** Kruk et al.'s catalogue from VizieR (the CfA
mirror), the exposures and their image files from MAST, and the
predictions from JPL Horizons. Script and results:
[validation/hst-b1/](validation/hst-b1/). `sample.json` holds the 150
sampled trails with their exposures and predictions, `results.jsonl` the
measurements, `geometry.json` the chords (below) and `analysis.txt` the
full printed analysis. The catalogue is not kept; `probe` fetches it
again.

**What changed after the design was fixed.** Three things, all recorded
in the git history:

1. A smoke test, on a trail outside the sample, found that the script
   added half the exposure time in seconds to a date in days. It was
   fixed before the sample was measured.
2. The first run refused all 28 WFC3/UVIS exposures. The prototype
   expected 2048 rows per CCD, but WFC3/UVIS images have 2051. The
   prototype was fixed (on `archcheck/hst-image`), and only those 28
   trails were measured again. Their first-run results are kept in
   `results_run1_wfc3.jsonl`.
3. The chord analysis (below) was added after the first results, to
   explain the long trails. It is not part of the fixed design.

### Results

| Outcome | Trails |
| --- | ---: |
| Measured (A) | 146 |
| Position off both CCDs | 2 |
| File not served by MAST (HTTP 404) | 1 |
| Subarray exposure (not supported yet) | 1 |

Of the 146 measured trails, 119 are on ACS/WFC and 27 on WFC3/UVIS. The
asteroids are magnitude 16-24 in the Hubble filter used (Kruk et al.'s
Obsmag; median 20.8). The
Horizons 3-sigma uncertainty is 0.06″ (median), 0.17″ at the 90th
percentile.

**How close the fitted trail is to Horizons** (measurement A, offset of
the fitted trail's centre from the predicted mid-time position, by the
length of the trail, from Horizons positions at the start and end of the
exposure):

| Trail length | n | Within 0.1″ | Within 0.3″ | Within 0.5″ | Fitted / predicted length (median) |
| --- | ---: | ---: | ---: | ---: | ---: |
| under 4″ | 39 | 51% | 77% | 87% | 0.96 |
| 4-8″ | 74 | 24% | 59% | 65% | 0.96 |
| 8-15″ | 26 | 0% | 27% | 31% | 0.57 |
| 15″ and over | 7 | 0% | 0% | 29% | 0.44 |

The direction of the fitted trail matches the predicted motion to 0.3°
(median) for trails under 8″.

**S/N alone does not separate asteroids from blank sky.** Every measured
asteroid has S/N of at least 10, but so do 99% of blank positions:

| Set | n | S/N 10th / 50th / 90th percentile |
| --- | ---: | --- |
| Asteroids (A) | 146 | 46 / 147 / 471 |
| Blank sky (A) | 145 | 26 / 52 / 102 |

**The fitted width does.** The blank-sky "signals" are narrow (0.4-0.6
pixel), short, near the edge of the 1″ search, and almost all their
pixels carry the cosmic-ray flag. They are cosmic rays. The asteroid
trails are wider:

| Width at least | S/N at least | Asteroids | Blank sky |
| ---: | ---: | ---: | ---: |
| 0.6 px | 10 | 94% | 49% |
| 0.85 px | 10 | 88% | 13% |
| 1.2 px | 10 | 76% | 10% |

These are not proposed thresholds. The blank positions that pass are
probably stars and galaxies, which this study did not check for.

### Findings

**1. The prototype finds short trails of known asteroids.** For trails
under 4″, the fitted centre is within 0.3″ of Horizons for 77%, and the
fitted length is 0.96 of the prediction (median). The ACS/WFC pixel is
0.05″.

**2. Cosmic rays take over the search.** For 18 of the 146 asteroids
(12%), the best fit is a narrow point 0.5-1″ from the asteroid, on pixels
flagged as cosmic rays, not the trail. The search keeps the highest S/N
within 1″, and a cosmic ray can beat a faint trail. Excluding narrow fits
from the search, or masking cosmic-ray pixels that lie off the trail,
should fix most of these. The plan's choice to keep flagged pixels
usable (asteroid trails get the same flag) is what lets cosmic rays in.

**3. Long trails are curved, and the straight template misses them.**
Hubble's orbital motion bends the trails of nearby objects. From Horizons
positions at the start and end of each exposure, the mid-time position is
0.7″ (median) from the centre of the straight line between them for
trails of 8-15″, against 0.08″ for trails under 4″:

| Trail length | n | Mid-time to chord centre (median) | Fitted / chord length (median) | Offset from mid-time (median) |
| --- | ---: | ---: | ---: | ---: |
| under 4″ | 39 | 0.08″ | 0.96 | 0.09″ |
| 4-8″ | 74 | 0.13″ | 0.96 | 0.19″ |
| 8-15″ | 26 | 0.70″ | 0.57 | 0.86″ |
| 15″ and over | 7 | 0.78″ | 0.44 | 0.75″ |

So a straight template fits only part of a long trail, and its centre is
not the mid-time position. A longer length limit (measurement B) does not
help (fitted / chord 0.57 for 8-15″ trails). This is the plan's open
question 5: long trails need a curved template, or must be measured in
pieces. About a quarter of the sampled trails are longer than 8″.

**4. The prototype refused all WFC3/UVIS exposures.** Fixed (finding 2
under "What changed"). After the fix, WFC3/UVIS trails are found as on
ACS/WFC, with lower S/N (median 95, against 187).

**5. Small prototype bugs.** One blank position near a WFC3/UVIS image
edge raised an error ("cannot convert float NaN to integer") instead of a
measurement. Subarray exposures are still refused, as the plan says.

### What this does and does not show

It shows that the trail measurement finds most short trails of known
asteroids at their predicted positions, on both instruments and across
2002-2021, and that the fitted width, not the S/N, is what separates them
from blank sky.

It does not show how faint a trail can be and still be found: these
asteroids were found by eye in Kruk et al.'s images, so they are mostly
bright (median S/N 147). Injected trails (plan, section 5) are the test
for that. It does not test false reports at positions with real sources,
and it does not set any threshold.

### Next

1. Fix findings 2, 3 and 5 in the prototype (`archcheck/hst-image`), then
   repeat B1 on a new sample from the same population.
2. Injected trails of known flux, length and direction, to measure how
   faint a trail can be found, and the false-detection rate with the
   width taken into account.
3. Genuine cosmic rays and hot pixels from the `DQ` flags, as in the
   first experiment (plan, section 5).

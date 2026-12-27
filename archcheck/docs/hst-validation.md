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

## B2. The same sky in another exposure (24 December 2026)

**Question.** B1's blank positions that pass its width test (fitted width
at least 0.85 pixel and S/N at least 10) are probably stars and galaxies.
Does the difference with another exposure of the same sky, taken after
the asteroid has moved on, remove them while keeping the asteroids?

**Fixed before the run** (in the docstring of
[`hst_b2.py`](validation/hst-b2/hst_b2.py), committed before any exposure
in it was measured):

- Population: the 146 trails B1 measured, with B1's exposure (A), its
  blank position and B1's Horizons chord (the straight line from the
  asteroid's position at the start of the exposure to its position at the
  end).
- Template: a straight trail along the chord, of the nominal width (0.85
  pixel), fitted with no search (`archcheck.imaging.hst.forced_flc`, new
  in `archcheck/hst-image`). Not B1's fitted trail, which a cosmic ray
  took over in 12% of cases. The blank position gets the same length and
  direction.
- Second exposure (T): from the same visit, with the same instrument and
  filter, the one nearest in time whose own Horizons chord stays more
  than 1″ from every point of A's chord.
- Measured in A and in T at the chord and at the blank position, as
  rates (electrons per second, so exposures of different lengths
  compare); reported as the difference S/N, (A - T) over the combined
  error.
- No thresholds. Every trail is reported.

**Sample.** 143 of the 146 trails had a T; 3 (AH11328, AH11813,
AH12320) had no exposure in their visit that the asteroid had moved
clear of. The first candidate worked for all 143. T was a median 9
minutes from A (10th to 90th percentile: 64 minutes before to 80 after).
The blank position was off T's CCDs for 2 trails (and also off A's for
one), leaving 141 blank pairs. In T, no asteroid passed within 1″ of the
blank position.

### Results

Each quantity as 10th / 50th / 90th percentile
([`analysis.txt`](validation/hst-b2/analysis.txt)).

| Quantity | 10th / 50th / 90th | ≥ 3 | ≥ 5 | ≥ 10 |
|---|---|---|---|---|
| Asteroid, forced S/N in A | 10.1 / 60.3 / 323 | | | |
| Asteroid, forced S/N in T | -3.6 / -1.1 / 3.9 | | | |
| A - T (asteroid), n = 143 | 7.8 / 48.7 / 277 | 96% | 92% | 85% |
| Blank, forced S/N in A | -2.7 / -0.5 / 5.1 | | | |
| D - DT (blank), n = 141 | -2.5 / 0.2 / 3.3 | 11% | 4% | 1% |

By chord length, A - T ≥ 5 and D - DT ≥ 5:

| Chord | A - T ≥ 5 | D - DT ≥ 5 |
|---|---|---|
| under 4″ | 97% (39) | 3% (38) |
| 4-8″ | 94% (71) | 0% (70) |
| 8-15″ | 81% (26) | 8% (26) |
| 15″ and over | 86% (7) | 43% (7) |

B1's width test in A, then the difference:

| | Pass the width test | Of those, difference ≥ 5 | Both |
|---|---|---|---|
| Asteroids | 125 of 143 | 94% | 118 of 143 (83%) |
| Blank positions | 18 of 141 | 0 of 18 | 0 of 141 |

### Findings

**1. The difference removes every blank position that passed the width
test.** All 18 have D - DT below 5 (-4.3 to 4.4). Where they had signal in
A, the same signal is in T (for example AH11080: S/N 20.3 in A, 18.4 in
T; AH12446: 14.2 and 11.3): something fixed on the sky, as B1 supposed.
Together, the width test and the difference keep 83% of the asteroids
and none of the 141 blank positions.

**2. The difference keeps the asteroids.** A - T is at least 5 for 92%,
and for 97% of trails under 4″. The asteroid is gone from T (forced S/N
there: median -1.1).

**3. Long templates pick up cosmic rays.** D - DT reaches 5 for 6 blank
positions, 3 of them with templates of 15″ or more, and its spread is
about 1.9 (robust), not 1. Cosmic rays differ between exposures, and the
pixels they hit (DQ 4096 and 8192) are kept as usable, because moving
objects get those bits too. The six positive outliers have 3-8% of their template
weight on such pixels in A, against 0-3% in T, or the reverse for the
negative ones.

**4. Without the width test, the difference alone lets through 4% of blank
positions** (6 of 141), mostly long templates: they are cosmic rays, which
the width test removes.

### What this does and does not show

It shows that the two tests remove different things: the width removes
cosmic rays and hot pixels (sharper than the PSF), and the difference
removes stars and galaxies (still there later). Neither needs an orbit:
the difference needs only the reported position, the trail's length and
direction (here from Horizons; for a report, from the trail measured in
A, not from the tracklet, so that each observation's result stays its
own), and another exposure of the same sky. It does not show how
faint a trail can be found (these are B1's bright asteroids), and the 3
trails with no usable T show that a visit does not always have one.

## B3. Trails injected at blank positions (24-27 December 2026)

**Question.** B1 and B2 measured bright asteroids. How faint a trail can
each measurement find: B1's free search (`measure_flc`) and B2's forced
difference with another exposure?

**Fixed before the run** (in the docstring of
[`hst_b3.py`](validation/hst-b3/hst_b3.py), committed with B2's design,
before any exposure in it was measured):

- Positions: 50 of B2's blank positions, drawn with a fixed seed.
- Injected trail, one per position: length 1, 2, 4 or 8″ and a random
  direction, exactly the template shape (0.85 pixel wide), added to the
  stamp read from exposure A only. Its flux is set by its S/N in the
  forced fit: 0 (the null), 3, 5, 10 and 20.
- Measured: `measure_flc` with its defaults, called "recovered" if it
  passes B1's width test with its centre within 0.3″ of the injected one;
  and B2's forced difference, A (with the trail) minus T (without), with
  the injected length and direction.
- No thresholds.

**What changed.** 15 of the 50 positions failed on 24 December with
connection errors while MAST could not be reached. They were measured
again on 27 December with the same script; the failed rows are in
[`results_run1_network.jsonl`](validation/hst-b3/results_run1_network.jsonl).

### Results

([`analysis.txt`](validation/hst-b3/analysis.txt), n = 50 at each S/N.)

| Injected S/N | Free search recovered | Difference S/N, 10th / 50th / 90th | Difference ≥ 5 |
|---|---|---|---|
| 0 (null) | 0% | -2.5 / 0.5 / 2.9 | 2% |
| 3 | 0% | -0.5 / 2.6 / 4.9 | 6% |
| 5 | 0% | 0.9 / 4.0 / 6.3 | 26% |
| 10 | 0% | 4.3 / 7.5 / 9.8 | 78% |
| 20 | 10% | 10.5 / 14.4 / 16.8 | 100% |

The forced fit in A measures the injected S/N with a median ratio of
0.98, so the injection is as intended. The difference's S/N is about 0.7
of the injected S/N, as expected when the errors of two similar
exposures combine. Trail length makes little difference to it (at S/N
10: 91%, 69%, 73% and 80% for 1, 2, 4 and 8″).

### Findings

**1. The free search does not find faint trails.** With nothing
injected, the search 1″ around a blank position already finds a sharp
source in 41 of 50 cases (width under 0.7 pixel; median S/N 52, 0.78″
from the position): a cosmic ray. An added trail changes the fit at every
position, but the search keeps choosing the brighter, sharper source.
Only at S/N 20 is the trail recovered, and then in 10% of cases. This is
B1's finding 2 (cosmic rays take over the search) at its worst.

**2. The forced difference finds trails at S/N about 10.** 78% are found
at injected S/N 10 and all at 20, with 1 of 50 nulls at difference S/N 5.

**3. So the free search is the weak part of the Hubble prototype.**
Forced at the reported position, with a length and direction, the
measurement works; searching for the best trail near the position does
not, because cosmic rays win. The search needs to ignore cosmic-ray
pixels or prefer trails of the PSF's width, or the length and direction
must come from somewhere other than the search.

### What this does and does not show

The injected trails have exactly the template shape and are straight, so
real trails (curved above 8″, B1 finding 3) will do a little worse. The
forced difference was given the true length and direction; for a real
report these are not known in advance, so B3 shows the best case for the
difference, not what a report would get. 50 positions is a small sample.

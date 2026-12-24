# Review of the TESS point-source measurement (Part B)

**Independent review · 12 December 2026 · branch `archcheck/tess-b`**

This covers `archcheck/imaging/` (the commit "Measure a point source and
its local background in a single TESS FFI"). The overall review is in
[tess-review.md](tess-review.md); its labels are used here too:
**[Verified]**, **[Assumption]**, **[Experiment]**, **[Recommendation]**.

## What the code does

**[Verified]** by reading the code and rerunning the three examples in
`measurements.json`, which reproduce exactly.

- `measure_ffi` reads the image header again (to check that the release,
  pipeline version and checksum have not changed since Part A), then seven
  full rows of the science image and of the uncertainty image (59,808
  bytes each), and keeps a 7 × 7 stamp.
- `load_prf` reads the four MAST PRF models around the position (115,200
  bytes each) and interpolates them bilinearly in detector position.
- `fit_point_source` fits a PRF and a tilted plane by weighted least
  squares, at 19 × 19 trial positions in steps of 1/9 pixel, and keeps the
  best. It also reports a "forced" flux at the reported position. (This
  review describes that version. Since 2026-12-23 the PRF is interpolated
  by photutils and the position is fitted continuously; see "Position
  grid" below.)
- Nothing in it changes a `Checker` decision.

## Checks of the method

**PRF orientation and file names. [Verified]** The first header block of
one PRF file for each of the 32 combinations (4 cameras × 4 CCDs × 2 model
sets) was read at MAST. All have axis 1 = CCD column and axis 2 = CCD row,
both with step +1/9 pixel, centre at sample 59 (one-based). So the code's
indexing (`samples[row, column]`, centre 58 zero-based) is right on every
detector, and its table of file-name digits finds every file.

**PRF accuracy. [Verified]** The MAST README says bilinear interpolation
between the PRF grid points "is accurate to 1--5%". For a source with S/N
of 1,600, a 1-2 per cent model error alone gives a reduced χ² of several
hundred. The large χ² for Metis and Juno is therefore expected.

**The fit is statistically correct when its model is exact.
[Experiment]** Sources drawn from the PRF itself, on the 1/9-pixel grid,
with Gaussian noise from the real Metis uncertainty image, 300 trials per
flux:

| Injected flux (e/s) | Mean pull | Pull spread | Median χ²/dof | Position error (px, rms) |
| ---: | ---: | ---: | ---: | ---: |
| 50 | −0.14 | 1.34 | 0.96 | 0.44 |
| 200 | −0.13 | 1.03 | 0.99 | 0.08 |
| 2,000 | −0.01 | 0.97 | 1.05 | 0.00 |
| 25,000 | −0.01 | 1.04 | 1.01 | 0.00 |

On blank sky (2,000 trials), 2.1 per cent of fits give S/N > 3, because the
search keeps the best of 361 positions; none gives S/N > 5. These checks
are now tests (`tests/imaging/test_fit_statistics.py`).

**Position grid. [Experiment]** A bright source (25,000 e/s) placed
half-way between two 1/9-pixel samples (1/18 pixel, about 1.2 arcsec
off the grid) gives χ²/dof of 281 with no other error. At half a pixel off
it gives 484. So the 1/9-pixel grid alone inflates χ² for bright sources,
and limits position accuracy to about ±1.2 arcsec. This was recorded as a
known limitation in the tests. **Fixed 2026-12-23:** with photutils'
`ImagePSF` and a continuous position fit, the same source gives χ²/dof of
about 2, and simulated sources of 2,000 and 20,000 e/s at random positions
give flux pulls with a spread of 1 (it was 3 and 31).

**Stationary stars. [Experiment]** At Paolicchi's reported position
(RA 325.34599°, Dec −42.50835°), in reprocessed images of camera 1, CCD 1,
taken near 05:59:42 UTC on several days:

| Day of 2018 | Asteroid present? | Forced flux (e/s) | χ²/dof |
| --- | --- | ---: | ---: |
| 222 | no | −43.9 ± 1.3 | 261 |
| 223 (11 Aug) | yes | +129.8 ± 1.4 | 289 |
| 224 | no | −44.5 ± 1.3 | 273 |
| 225 | no | −45.1 ± 1.3 | 273 |

(Day 220 and 221 have no images: a data downlink gap.)

- Without the asteroid the fit is the same every day (−44 e/s), so the
  negative value and the large χ² come from stationary stars and background
  structure, which the tilted plane cannot model.
- The asteroid adds about 175 e/s, about 130 times the formal error. So
  Paolicchi is clearly detected, but only by comparing with the same sky at
  other times. The single-image fit (131 e/s, χ²/dof 289) could not show it.

**Motion during the exposure. [Verified]** arithmetic from the research
note's own pixel positions: Paolicchi moved about 34 pixels per day, so
0.7 pixel (15 arcsec) during one 30-minute image. Such a source is not a
point source. For Metis and Juno in 200-second images the motion was 1.2-2.5
arcsec, small compared with a 21-arcsec pixel.

## Software review

- The code is short, careful and well documented. It checks file types,
  units, release, checksum, shape and finiteness, and raises an error
  instead of returning a doubtful number. **[Verified]**
- `imaging/tess.py` depends on the adapter and on `Footprint._wcs`, a
  private attribute. **[Recommendation]** Give the footprint a public
  method for pixel ↔ sky.
- The PRF files are static calibration data, read again for every
  measurement (460 kB). **[Recommendation]** An explicit, opt-in local
  cache. (The "no cache in the core" rule is about archive answers, which
  can change; calibration files are versioned.)
- The tests mostly compare with values that the same code computed from
  the same data. The new statistical tests add independent evidence.

## Recommendations, in order

Updated 13 December 2026: archcheck must work for new objects as well as
known ones, and a new object has no orbit or ephemeris. So the checks must
not assume which object it is, or how fast it moves. See [tess-plan.md](tess-plan.md), section 3, which
splits the work into Part B (signal in this image) and Part C (is that
signal transient?).

1. **Check motion only when the tracklet gives it** (P1). With a known
   rate, compute the motion during `TSTOP - TSTART`; above a limit to be
   measured (perhaps 0.2 pixel), report "trailed". With no tracklet, flag
   that the motion is unknown. Never use an orbit or the designation:
   archcheck must work for new objects, which have neither.
2. **Part C: a light curve at the fixed position** (P0). Measure the same
   sky position in every image of the sector. Classify: transient, not
   shown to be transient, or undetermined. Do not subtract a reference that
   is assumed to be free of the object: a slow object (a distant TNO) can
   stay in one pixel for days, and subtracting such a reference would
   remove its own signal. "Not shown to be transient" never counts against
   an observation. (The Paolicchi experiment above chose its comparison
   days from the published reports; a check cannot assume that.)
3. **Continuous position** (P1). Interpolate the PRF between samples and
   fit position and flux together.
4. **Report, do not decide** (policy). Keep returning measurements only.
   Do not add thresholds until the validation study in
   [tess-plan.md](tess-plan.md) has measured completeness and false
   detections and the MPC has agreed them.

None of these is implemented. Items 1-3 change the method, so they should
be agreed first.

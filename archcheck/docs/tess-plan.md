# TESS research and validation plan

**MPC observatory code C57 · updated 13 December 2026 after the
[independent review](tess-review.md) and the first
[validation step](tess-validation.md)**

The aim is to check an ordinary observation in one archived TESS
full-frame image (FFI). Part A asks whether the reported time and position
match that image. Part B asks whether the pixels show the object there.
Neither answer alone establishes the object's identity. Trails and
measurements made by stacking several FFIs are excluded.

Rules that hold throughout:

- C57 stays `testing`. No TESS result can reject an observation.
- A missing product, an incomplete search, an outage, a bad header, an
  unknown release or a failed coordinate transformation gives UNVERIFIED.
- Part B gives measurements for people to read. It never changes a
  decision, and has no detection threshold until a validation study has
  set one and the MPC has agreed it.
- Live tests use public observations and public ephemerides only. No
  confidential submission goes to an external service, and TESScut
  receives a sky position with each search.

## 1. Decisions needed from the MPC first

1. **Release-dependent times (Sectors 1-19). DECIDED 13 December 2026:**
   the MPC wants the correct time. The current (corrected) release is the
   reference; a report that matches only the first release gives
   REJECT / SUPERSEDED_TIME, with the corrected mid-time in the message
   (README.md rule 17; changed from UNVERIFIED on the same day: the MPC
   does not correct submissions). Implemented. The existing C57 data in the MPC are investigated
   separately, and with care, in MPC Jira MPC-3915; no bulk run and no
   correction until that ticket says so.
2. **Required submission fields.** Should C57 submissions quote the FFI
   file name and data release (for example in ADES `notes` or a new
   field)? With them, Part A needs no search.
3. **Correction of old observations.** Whether the MPC corrects the times
   of existing C57 observations is outside archcheck. The astrometric effect
   is small (about 0.02 arcsec for Paolicchi).

## 2. Part A: validation before any use

1. **Independent positives in correct releases. DONE 13 December 2026**
   ([record](tess-validation.md#a1-independent-positives-sector-20-on-13-december-2026)).
   157 of 191 sampled reports (Sectors 22-73) pass within 2.2 ms. The other
   34 are wrong times that the adapter identified: every sampled Sector 71-73
   report is the image start (100 s early), and 10 reports, on Sector 45
   CCD 4-3 and Sector 50 CCD 1-4, are 69.18 s late (TT given as UTC). Still thin:
   the 1800 s era (12 reports, camera 1) and other submitters.
2. **Original releases.** The search of `s00NN_original` for Sectors 1-6
   and 8-19 is built (README rule 17). Measuring the reports of these
   sectors, camera by camera, is part of MPC Jira MPC-3915.
3. **Coverage near edges.** For known stars near CCD edges and corners,
   compare the WCS position with the catalogue position. Measure the WCS
   error as a function of position on the CCD, and choose an edge margin.
4. **Completeness of the search. DONE 13 December 2026**
   ([record](tess-validation.md#a2-completeness-of-the-search-13-december-2026)).
   Bucket listings: 69 of 69 match MAST's lists. Injection: 60 of 63 usable
   cases pass with the same image. The 3 misses are 3.7-5.6 px inside
   row 1, where TESScut's footprint ends up to 8 px short (all 20 CCDs
   mapped); every other edge is listed within 0.5 px. Images with no sky
   WCS (common next to data gaps) make the whole search API_ERROR. Fixed:
   TESScut is asked with 0.1 degree more radius, and an image without a
   WCS is one whose footprint is unknown (README rule 18).
5. **A search without TESScut.** Find out whether a per-sector file list
   (MAST bulk-download scripts or CAOM) is complete. If so, use it.
6. **Batches.** The same reports, alone and in batches, in both orders,
   give the same results (already tested offline; repeat live).

## 3. Part B: method development

1. **Motion check first.** From the submitted tracklet only (never an
   ephemeris: archcheck must work for new objects, which have none),
   compute the motion during `TELAPSE`. If it is more than a fraction of a
   pixel (to be measured, for example 0.2 pixel), the source is not a
   point source: report "trailed", and do not fit a point source.
2. **Remove the stationary sky.** For the same sky position, take images
   from nearby times when the object has moved away (at least 3 pixels).
   Use their median as the model of stars and background, and fit only the
   difference. In this review this turned Paolicchi from an ambiguous fit
   (χ²/dof ≈ 290 on every day) into a clear result: −44 ± 1 e/s without the
   asteroid and +130 ± 1 e/s with it.
3. **Continuous position.** Interpolate the PRF between its 1/9-pixel
   samples and fit the position continuously. A bright source half-way
   between samples now gives χ²/dof of about 280 from this alone.
4. **Honest errors.** Estimate errors from the scatter of the difference
   images at blank positions near the target, not only from the pipeline's
   uncertainty image.

## 4. Part B: validation study

Use a held-out sample, chosen before the method is fixed:

- **Known objects** with good orbits (numbered asteroids), predicted with
  JPL Horizons as seen from TESS, across all cameras, brightnesses, crowding
  and quality flags.
- **Displaced positions** (the same images, positions moved by a few
  pixels) and **blank sky**, to measure false detections.
- **Injected sources** (the PRF, with known flux, added to real images), to
  measure completeness and astrometric bias.
- **Real C57 reports**, after Part A, compared with the known-object
  results.

Report recovery, false-detection rate and position error by brightness,
crowding, motion, detector position and quality flag. MPC staff inspect
every disagreement. Only then propose thresholds, for the MPC to decide.

## 5. Order of work

See the pull-request sequence in the [review](tess-review.md), section 6.
Part A and Part B stay in separate branches and pull requests.

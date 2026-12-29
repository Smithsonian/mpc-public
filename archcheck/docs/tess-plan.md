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
   WCS is one whose coverage is unknown (README rule 18).
5. **A search without TESScut.** Find out whether a per-sector file list
   (MAST bulk-download scripts or CAOM) is complete. If so, use it.
6. **Batches.** The same reports, alone and in batches, in both orders,
   give the same results (already tested offline; repeat live).

## 3. Parts B and C: method development

**Inputs (decided 13 December 2026).** archcheck must work in the same
way for known objects and for new ones. A new object has no designation
beyond the submitter's temporary one, no orbit and no ephemeris. So the
checks use only what was reported: the time, the position, and, if the
submission has one, the submitter's own tracklet (its other positions and
times). They never use the object's designation, never look up an orbit or
an ephemeris for it, and never assume a rate of motion. A known object is
checked exactly like a new one. (An ephemeris lookup would also send the
designation to an outside service.) The ephemeris predictions in this
review were used only to choose test cases, never inside a check.

**Part B: is there signal at (RA, Dec) in this image?** Measured on the
image itself. Nothing is subtracted, so nothing can remove the object's own
signal.

1. **Motion during the exposure, only when it is known.** If the tracklet
   gives a rate, compute the motion during `TSTOP - TSTART`. Above a limit
   to be measured (perhaps 0.2 pixel), report "trailed" and do not fit a
   point source. With no tracklet the motion is unknown: say so, and fit,
   but flag that the point-source shape is an assumption.
2. **Continuous position. [Done, 2026-12-23]** photutils interpolates
   the PRF between its 1/9-pixel samples and astropy fits the position
   continuously. A bright source half-way between samples gave χ²/dof of
   about 280 from the grid alone; it now gives about 2.
3. **Report, do not decide.** A flux and its formal error, and the fit
   diagnostics. Stars in the stamp dominate the χ² (Paolicchi: about 270 on
   every day, with or without the asteroid), so the formal S/N is not a
   detection probability.

**Part C: is the signal at (RA, Dec) transient?** For the same sky
position, measure the flux in every image of the same sector and camera
(a light curve at a fixed position, not following any object).

1. **Classify the light curve; never subtract a guess.** No reference
   image is assumed to be free of the object. The answer is one of:
   - *transient*: the flux in the reported image is significantly above
     the level in images far from it in time, and that level is steady
     (Paolicchi: +130 ± 1 e/s against −44 ± 1 e/s on other days);
   - *not shown to be transient*: the same flux is present across the
     sector. A static star explains this, and so does a slow object that
     stays in one pixel for days (a distant TNO near its stationary point).
     This is never evidence against the observation;
   - *undetermined*: too few images, data gaps, quality flags, or a
     variable level (a variable star, scattered light, or a slow object
     moving through).
2. **Use the tracklet only to help, never to decide.** If the tracklet
   shows that the object was more than a few pixels away at some times,
   those images make the best comparison. Without a tracklet, compare with
   the images furthest away in time, and use the shape of the light curve.
3. **Honest errors.** Estimate the scatter from the light curve itself, and
   from nearby blank positions, not only from the pipeline's uncertainty
   image.
4. **Optional corroboration.** A catalogue star (for example Gaia) at the
   position explains a constant signal. It is recorded, not used to decide.

Practical note: a single TESS image reaches only about magnitude 17-18
(an estimate, not checked in this review), so most TNOs are too faint to be
seen in one image. TESS reports of TNOs
will usually come from stacking images, which is out of scope. The TNO
case still matters for the rules above, which must be safe for any object.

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

Step B1 (24 December 2026): known asteroids with displaced, blank-sky and
day-later controls; [results in tess-validation.md](tess-validation.md#b1-known-asteroids-and-controls-24-december-2026).
Step B2: injected point sources, measured with that difference;
[results](tess-validation.md#b2-injected-point-sources-24-december-2026).

## 5. Order of work

See the pull-request sequence in the [review](tess-review.md), section 6.
Part A and Part B stay in separate branches and pull requests.

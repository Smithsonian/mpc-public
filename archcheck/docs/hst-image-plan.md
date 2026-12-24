# Hubble image checks: plan

**MPC observatory code 250 · written 21 December 2026**

This plan is for Part B (question 3: is there a source at the reported
position in that exposure?) and Part C (question 4: is that signal absent
at the same position at other times?) for the Hubble Space Telescope. See
"What archcheck checks" in [README.md](../README.md). Part A for Hubble
(an adapter for MAST) is a separate piece of work, offered by an outside
contributor. This plan does not depend on it.

The plan uses ideas from HSTCheck (Benn Johnson, MIT licence,
<https://github.com/Benn-Johnson-Analyst/HSTCheck>), reviewed by the MPC in
December 2026. No HSTCheck code is copied.

Rules that hold throughout, as for TESS ([tess-plan.md](tess-plan.md)):

- Part B gives measurements for people to read. It never changes a
  decision. It has no detection threshold until a validation study has set
  one and the MPC has agreed it.
- A check uses only what was reported: the time, the position, and the
  submitter's own tracklet, if there is one. It never uses the object's
  designation, an orbit or an ephemeris, and never assumes a rate of
  motion. Ephemerides are used only to choose test cases.
- An outage, a bad header or a changed file gives an error, never a
  measurement of the wrong pixels.

## 1. What makes Hubble different

1. **Objects are trailed.** The pixels are small (0.05 arcsec for ACS/WFC,
   0.04 arcsec for WFC3/UVIS), and exposures are long (often 300 to
   1000 s). An asteroid that moves 30 arcsec per hour crosses 50 to 170
   pixels in one exposure. A point-source fit, as for TESS, does not
   apply. The measurement must fit a trail: a line segment blurred by the
   point spread function (PSF).
2. **Trails can be curved.** Hubble orbits the Earth in about 95 minutes
   at about 7.5 km/s. For an asteroid 1 au away, this parallax alone
   moves the object by up to about 37 arcsec per hour, and its direction
   changes along the orbit. So the trail's direction and length are not
   the same as the motion between the submitter's positions. HSTCheck saw
   curved trails in real data. The first prototype therefore searches over
   direction and length, and does not use the tracklet.
3. **Cosmic rays and hot pixels are common.** They are sharper than the
   PSF. A trail is as wide as the PSF. So the width of the best-fitting
   template separates them (HSTCheck's width test). The prototype reports
   the width; it does not decide.
4. **The images are calibrated and have errors and flags.** The `_flc`
   file of an exposure (calibrated, CTE-corrected, not resampled) has, for
   each of its two CCDs, a science image (`SCI`, electrons), an error image
   (`ERR`, one standard deviation, electrons) and a data-quality image
   (`DQ`, bit flags). Because `_flc` pixels are not resampled, their errors
   are close to independent. This makes a proper signal-to-noise ratio
   possible.

## 2. Reading the image

Measured on `jffv42k6q_flc.fits` (ACS/WFC, 168,439,680 bytes) on
21 December 2026:

- MAST answers HTTP Range requests at
  `https://mast.stsci.edu/api/v0.1/Download/file?uri=mast:HST/product/<obs_id>_flc.fits`
  with status 206 and no redirect.
- The layout is: a primary header (no data); then `SCI`, `ERR`, `DQ` for
  extension version 1 (`CCDCHIP` 2), then the same for version 2
  (`CCDCHIP` 1); then small tables (`HDRLET`, `WCSCORR`, `WCSDVARR`,
  `D2IMARR`). Each image is 4096 pixels wide, with 2048 rows for ACS/WFC and 2051 for WFC3/UVIS. `SCI` and `ERR` are 32-bit
  floats, `DQ` is 16-bit integers.
- So archcheck can read the headers one by one (each about 6 to 23 kB),
  find the CCD that holds the position, and then read only the rows it
  needs: 16 kB per row of `SCI` or `ERR`, 8 kB per row of `DQ`. No
  170 MB download is needed. HSTCheck downloads whole files; this is the
  main change of method.
- **Distortion.** The `SCI` header has a SIP polynomial (order 5) and also
  names two lookup tables, kept at the end of the file. Leaving out the
  lookup tables moves positions by at most 0.0034 arcsec (0.07 pixel),
  median 0.0009 arcsec, over the whole of CCD 1 of this exposure. The
  prototype uses the SIP polynomial alone. This must be measured again for
  WFC3/UVIS and for other dates (section 6).

## 3. Part B: the trail measurement

For one exposure and one reported position:

1. Read the headers. Check the instrument (`ACS` with `WFC`, or `WFC3`
   with `UVIS`), the file type, the image sizes, types and units, and
   that `ROOTNAME` is the requested exposure.
2. Find the CCD whose `SCI` WCS puts the position on its pixels.
3. Read a stamp of `SCI`, `ERR` and `DQ` around that pixel. The stamp is
   large enough for the longest trail searched, plus the search radius.
4. Give each pixel a weight of 1/`ERR`². A pixel gets weight zero if it
   has a bad `DQ` flag, or a non-finite value, or `ERR` <= 0.
   - Bits 4096 and 8192 do not make a pixel bad. The pipeline sets them
     where an exposure differs from others of the same visit. That is
     where cosmic rays are, and also where moving objects are. HSTCheck
     made the same choice for 4096. The prototype reports the fraction of
     trail pixels with these bits.
   - Every other bit makes the pixel bad (for example hot pixels,
     saturation, lost data). The bit list must be checked against the ACS
     and WFC3 data handbooks before any validation (section 6).
5. Subtract a constant background: the median of the usable pixels after
   clipping at 3 standard deviations.
6. Search a set of templates. Each template is a straight line segment of
   a given length and direction, blurred by a circular Gaussian PSF of a
   given width, normalised to a sum of 1. For each template and each
   trial centre within the search radius, compute the weighted
   least-squares flux and its error:
   - flux = Σ(K · w · d) / Σ(K² · w), error = 1 / √Σ(K² · w),
     signal-to-noise ratio (S/N) = flux / error;
   - here K is the template, w the weight and d the data minus background.
   This is a matched filter with the pipeline's own pixel errors. It uses
   Fourier transforms (NumPy only, no new dependency).
7. Search in two stages. First, all directions and lengths at the
   expected PSF width, with steps fine enough that the end of the trail
   moves by about one pixel between steps. Then, near the best template, a
   finer search over direction, length and PSF width.
8. Report, do not decide:
   - the best centre, length, direction (on the sky, east of north), PSF
     width, flux, flux error and S/N;
   - the offset of the trail centre from the reported position (the
     reported position is the centre of the trail, at mid-exposure);
   - the S/N of a point source forced at the reported position, for
     comparison;
   - the number of templates searched, and flags: the best centre or
     length at the edge of the search, a large fraction of the trail on
     bad pixels, part of the stamp off the CCD.

**What the S/N means.** For one fixed template, the S/N is a proper
measurement, because the `_flc` errors are close to independent. The best
S/N of a search is not: it is the largest of many trials, so noise alone
gives values well above zero. The prototype reports the number of trials.
A threshold needs the false-detection rate measured on blank sky (section 5).
HSTCheck's S/N was measured on a smoothed image as if the pixels were
independent, so it overstated the S/N; this method avoids that.

**What the width means.** A cosmic ray or hot pixel is sharper than the
PSF. The best PSF width is reported for people to read. HSTCheck's
experience (width limits about 1.8 to 2.0 pixels FWHM) is a starting point
for the validation study, not a threshold.

**Shape from SEP.** Beside the trail fit, `imaging/shape.py` reports the
moments of the SEP source at the reported position (major and minor axes,
elongation, number of pixels, brightest pixel's share of the flux). They
need no model. The minor axis plays the same part as the width: a cosmic
ray is narrower than the PSF. Elongation and the number of pixels mostly
measure how far the object moved, so a slow asteroid looks like a cosmic
ray on them; they are reported but should not be used alone.

**First test (21 December 2026).** On ACS/WFC exposure `jfcpaoatq`
(F814W, 91 s), at the JPL Horizons position of (79184) 1993 KO3 seen from
Hubble, the prototype found a trail 1.675 arcsec long at position angle
73.5 degrees, with its centre 0.048 arcsec from the predicted position and
S/N 170. Horizons gives 1.668 arcsec and 73.1 degrees. It read 18 byte
ranges (9.3 MB) in 21 s, mostly waiting for the rate limit of one request
per second. 98% of the trail's template sum is on pixels with DQ bit
4096, which confirms HSTCheck's finding. 6.5% of the template's weight is
on warm or hot pixels (bits 64 and 16), which the prototype leaves out.

On simulated noise, the full search gives a best S/N of about 3.8
(median; 101 by 101 pixels, 10-pixel search radius, lengths up to 30
pixels). A threshold must allow for this.

## 4. Part C: absence at other times (later)

Question 4 asks whether the signal is absent at the same sky position in
other exposures. For Hubble:

1. List the other `_flc` exposures of the same visit that cover the
   position (Part A can do this once the MAST adapter exists).
2. In each, measure the flux with the same template, at the same sky
   position (not following any object).
3. Classify, as for TESS: *transient* (flux present only in the reported
   exposure), *not shown to be transient* (flux present in the others too;
   this is never evidence against the observation, because a slow object
   can stay in one place), or *undetermined*.
4. Different filters and exposure times give different depths. Compare
   in units of each exposure's own flux error, and report the depth.

HSTCheck's absence test is a version of this. Its comparison of strip
medians in noise units did not allow for different depths and filters.

## 5. Validation study (before any threshold)

- **Known asteroids** from Kruk et al. (2022, Hubble Asteroid Hunter),
  with positions predicted by JPL Horizons as seen from Hubble (`@-48`),
  chosen before the method is fixed. Report recovery, position error and
  the S/N distribution, by length, brightness, instrument and filter.
- **Blank sky**: the same exposures, at positions moved away from the
  trail, to measure the false-detection rate of the full search.
- **Injected trails** of known flux, length and direction, added to real
  `_flc` stamps, to measure completeness and position bias.
- **Cosmic rays and hot pixels**, chosen from `DQ` flags and from
  differences between exposures of the same visit, to measure how well
  the width separates them.
- **HSTCheck's benchmark cases** (received 22 December 2026), as labelled
  data. Their positions for known asteroids should come from an
  ephemeris, not from a measurement on the image. Only three asteroids
  have ephemeris positions.

**First experiment (23 December 2026, not a validation).** On the 129
usable rows of HSTCheck's cases (49 MB of stamps read with `measure_flc`):

- Most rows labelled "cosmic ray" (40 of 44) or "hot pixel" (22 of 40)
  are saturated stars or bleed columns, with a peak above 20,000 e and
  unusable pixels at the position. They test the bad-pixel rule, not the
  shape measures.
- 266 genuine cosmic rays were taken from the same stamps: pixels flagged
  4096 or 8192, usable, above 5 sigma, not saturated, at least 40 pixels
  from the reported position. Against the 41 asteroid rows, the area under
  the ROC curve was 0.89 for the trail width, 0.95 for SEP's minor axis,
  0.94 for SEP's number of pixels and 0.97 for SEP's elongation. These
  asteroids are bright (median S/N 157), which favours the last two.

The scripts and full results are outside the repository, with the MPC.

**Step B1 (24 December 2026)**, known asteroids from Kruk et al. and
blank sky: results in [hst-validation.md](hst-validation.md).

Only after this, propose thresholds, for the MPC to decide.

## 6. Open questions

1. Check the bad `DQ` bit list against the ACS and WFC3 data handbooks.
2. Measure the SIP-only position error for WFC3/UVIS, for subarrays and
   for older ACS data.
3. ACS/WFC and WFC3/UVIS only, as in the proposed MAST adapter. WFPC2,
   ACS/HRC and WFC3/IR have different files and pixels.
4. Subarray exposures: smaller images; the prototype rejects sizes other
   than full frame until they are tested.
5. Curved trails: a straight template loses some signal. Measure how much
   on real cases, then decide whether a curved template is needed.
6. Whether, and how, to use the submitter's tracklet (direction and
   length of the trail), allowing for Hubble's parallax.
7. When a MAST adapter exists: accept a Part A `Exposure`, and check that
   the file has not changed since Part A (as `measure_ffi` does for TESS).

## 7. Order of work

1. This plan.
2. A diagnostic prototype, `archcheck/imaging/hst.py` (reading the file)
   and `archcheck/imaging/trail.py` (the measurement), with tests on
   recorded Hubble data and on simulated noise and trails. It changes no
   decision. Branch `archcheck/hst-image`, on top of `archcheck/tess-b`.
3. The validation study (section 5).
4. Part C.

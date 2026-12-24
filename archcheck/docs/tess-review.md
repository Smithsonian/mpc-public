# Review of the TESS (C57) work

**Independent review · 12 December 2026 · branches `archcheck/tess-a` and `archcheck/tess-b`**

This review covers the TESS work delivered as `archcheck-tess.zip`: the
research note, the Part A adapter (exposure, time and coverage) and the
point-source measurement (Part B). The point-source code is reviewed in
more detail in `tess-point-source-review.md`, on the `archcheck/tess-b`
branch. The updated plan is in [tess-plan.md](tess-plan.md).

Every statement is labelled:

- **[Verified]**: checked in this review, against primary documents, archive
  files or a run of the code. The evidence is given.
- **[Assumption]**: believed, but not checked here.
- **[Experiment]**: a result of an experiment in this review, on a small
  sample. It is evidence, not a validated rule.
- **[Recommendation]**: what we suggest. Changes to MPC policy or to the
  architecture are not made until they are agreed.

## Summary

1. The software works as described. Its safety rule holds: nothing from the
   TESS source can reject an observation. **[Verified]**
2. The time conversion is correct. Subtracting `BARYCORR` from the image
   mid-time gives the time at the spacecraft. **[Verified]**
3. **The research note draws the wrong lesson from (3176) Paolicchi.** The
   original Sector 1 images do match the MPC reports to about 1 ms, but the
   original images are the ones with the wrong clock. NASA found that TESS
   times in Sectors 1-19 were first released 2 s too late, and corrected
   them in reprocessed releases. So these MPC reports carry the old error.
   The reprocessed time is the better estimate of when the light arrived.
   **[Verified]** (details below)
4. Part B: a single-image fit cannot tell an asteroid from the stationary
   stars around it. Comparing with the same sky position in neighbouring
   images can, and it detects Paolicchi clearly. **[Experiment]**
5. Too much TESS-specific code has entered the shared core (`timing.py`,
   `models.py`, `executor.py`). It can be made generic and simpler; this
   needs a decision before it is changed (section 5).

## 1. What was recovered, and how it relates to the current branches

**[Verified]**

- The ZIP's SHA-256 matches the published value. The Git bundle verifies.
  Its two branches were imported unchanged, with their history and author
  ("Codex"):
  - `archcheck/tess-part-a` at `df4b67c`: the research note (`8de1e0f`),
    the adapter (`d5c5055`) and a formatting commit;
  - `archcheck/tess-point-sources` at `6665993`: Part A plus `archcheck/imaging/`.
- The loose `archcheck/` folder in the ZIP is identical to
  `archcheck/tess-point-sources`. The wheel was not used.
- Both were made on `archcheck/rubin` at `3e2f084`. The current
  `archcheck/rubin` (PR #119) is `e1a9912`. The difference is small: four
  files (README, TODO, and two docstrings in fallback adapters).
- The commits were replayed, without conflicts, onto `e1a9912` as two new
  local branches: `archcheck/tess-a` (Part A) and `archcheck/tess-b` (Part
  B, on top of `tess-a`). The imported branches are kept unchanged.
- No dependency changed (`pyproject.toml` and `uv.lock` are identical).
- The Roman branch (`archcheck/roman`, PR #125) is also built on #119.
  The two will conflict only in shared lists: the registry version, the
  README tables and `adapters/__init__.py`.

| Check (Python 3.14, offline) | Imported | Replayed on `e1a9912` |
| --- | --- | --- |
| Part A tests | 457 passed | 457 passed |
| Part A + B tests | 473 passed | 473 passed (477 with the new tests) |
| ruff, ruff format, mypy | clean | clean |
| Live test `tests/integration/test_tess.py` | passed | passed |

The other agent reported 456 and 472 passes with one test skipped. The
skipped test needs a private Rubin cassette, which is present here, so it
runs and passes. The DECam, CFHT and Rubin tests all pass on both new
branches, so no regression was found there.

The three point-source measurements in `measurements.json` were reproduced
exactly from the live archive (offsets 1.997, 0.130 and 1.623 arcsec;
fluxes 25,467.88, 28,551.21 and 131.03 electrons per second).

## 2. Scientific assessment

### 2.1 Time: the conversion is correct

**[Verified]** For one Sector 1 image (camera 1, CCD 1, 11 August 2018), the
Rømer delay computed independently from JPL Horizons (TESS relative to the
Solar System barycentre, at the image mid-time, in the direction of the
reference pixel `BTC_PIX1`, `BTC_PIX2`) is 452.628 s. The header's
`BARYCORR` is 452.626 s. They agree to 1.7 ms. This confirms that:

- `BARYCORR` is the light-time correction that the pipeline ADDED to the
  spacecraft time, for the direction of the reference pixel, at mid-time;
- `BTC_PIX1` and `BTC_PIX2` are one-based FITS pixel numbers (with
  zero-based numbers the agreement is 30 ms worse);
- subtracting it gives the TDB time at the spacecraft. (Since the change in
  section 5, the adapter states it as `light_time_s` and the core removes
  it.) The same correction is removed whatever the asteroid's
  direction, so the result does not depend on where the asteroid is.

Other points, all **[Verified]** in real Sector 1 headers and the TESS
Science Data Products Description Document (SDPDD, Rev F, Table 4):

- The SDPDD defines `TELAPSE` as "TSTOP - TSTART", but in reprocessed
  releases it is not: for the Paolicchi image of 11 August, `TSTOP -
  TSTART` is 1799.979 s and `TELAPSE` is 1800.000 s (in the original
  release, 1799.999 s). This fits DRN 30 §2.1: starts moved by +31 ms and
  ends by +11 ms, so the interval shrank by 20 ms, while `TELAPSE` stayed
  nominal. The mid-time is the middle of `TSTART` and `TSTOP`; using
  `TELAPSE` would put it 10 ms late. The delivered code was right to use
  both ends; this was found when its tests failed on the first version of
  the change in section 5.
- `EXPOSURE` is `TELAPSE` × `DEADC`, with `DEADC` = 0.792 (0.99 for the
  frame transfer, times 0.8 for cosmic-ray mitigation, which drops 2 of
  every 10 two-second frames). It is the time on source, not the elapsed
  time. Using it for the mid-time would be wrong, as the note says.
- The TDB to UTC conversion in astropy assumes a geocentric clock. For TESS,
  up to about 375,000 km from Earth, the error is about 0.1 ms.
- NASA states the absolute accuracy of TESS times as ±50 ms (Data Release
  Note 25) or better than 0.1 s (Instrument Handbook §9.6).

### 2.2 Time: what the Paolicchi example really shows

**[Verified]** from the Data Release Notes (DRNs). Exact quotations are in
section 7.

- Sectors 1-19, as first released, had times **2 s too late**, from "an
  off-by-one error in ground system software" (DRN 27, Sector 20; repeated
  in DRN 29 and 31). "Timestamps from Sectors 1–19 can be corrected by
  subtracting 2 seconds."
- Sectors 1-6 also had a drift in the spacecraft clock kernel, "about 2
  seconds by the end of Sector 6" (DRN 42).
- Until Sector 19, full-frame-image times did not include the staggered
  readout of the cameras (0, 0.5, 1.0 and 1.5 s for cameras 1, 3, 4 and 2)
  or of the CCDs (0.02 s steps) (DRN 25, 26). Sector 20 and later include
  them (DRN 27).
- The electronics correction moved integration starts by +31 ms and ends
  by +11 ms (DRN 30 §2.1).
- Reprocessed releases fixed all of these: DR30 for Sectors 14-19, DR42 for
  1-6, DR46 for 7-13.

**[Verified]** by reading both releases of the seven Paolicchi images
(`s0001_original`, release 1, and `s0001`, release 42):

| Report (2018, UTC) | Detector | Report − original (ms) | Report − reprocessed (s) |
| --- | --- | ---: | ---: |
| Jul 25 22:44:42.704 | 1-2 | −0.6 | +1.949 |
| Aug 03 02:14:43.033 | 1-1 | −1.2 | +2.580 |
| Aug 07 06:44:42.286 | 1-1 | −1.1 | +1.978 |
| Aug 11 06:14:42.147 | 1-1 | −1.2 | +1.977 |
| Aug 13 12:44:42.065 | 1-1 | −1.2 | +1.973 |
| Aug 18 00:44:41.918 | 1-1 | −1.4 | +1.982 |
| Aug 22 09:14:41.757 | 1-1 | −0.7 | +1.971 |

For camera 1 the DRNs predict reprocessed − original = −2 s + 0.021 s (the
mid-time moves by the mean of +31 and +11 ms) = **−1.979 s**, plus a small
drift. The measured shifts on CCD 1 are 1.968 to 1.982 s. So the documented
corrections explain the difference. The conclusion:

- The MPC reports were made from the original release. They inherit its
  error: they are about 2 s later than the time the light arrived.
- They are not wrong in the sense of "not made from a real image". They
  match the archive as it was when they were measured.
- The 3 August image is an exception: 0.6 s more. Its original header also
  has a `TELAPSE` 4.5 ms shorter than the others, consistent with the clock
  kernel problem noted for Sector 1 (DRN 1 §3.10). **[Assumption]** This is
  the cause; not checked further.

**What it means on the sky.** Paolicchi moved about 34 pixels (714 arcsec)
per day, so 2 s is about 0.02 arcsec, much less than a TESS pixel (21
arcsec). For astrometry the error does not matter. For archcheck it does,
because the check asks whether the reported time is the mid-time of a real
exposure, with a tolerance of 1 s. **[Verified]** arithmetic.

**[Recommendation]** (MPC policy; not implemented):

- Do NOT widen the C57 time tolerance. That would hide a known, documented
  error, as the research note also says.
- Instead, for Sectors 1-19, compare with the release the submitter used.
  The original products still exist at MAST for Sectors 1-6 and 8-19
  (**[Verified]**: directories `s0001_original` to `s0019_original`, except
  `s0007_original`). A match with the original release should be recorded
  as such ("matches release 1, which NASA has since corrected by −1.98 s").
- Decide whether the MPC wants to correct the times of old C57
  observations. That is outside archcheck.

The research note's sentence "These seven headers support the original
release as the source of the reported times" is correct. Its implication
that the original times are the better ones is not. The note has been
annotated (see its correction box).

### 2.3 Coverage: detector footprint

**[Verified]** in code and real headers:

- The footprint is the image's own TAN-SIP WCS, checked by a round trip on
  a 3 × 3 grid, and the science pixels only (columns 45-2092, rows 1-2048,
  one-based). The pixel conventions are applied correctly (zero-based edges
  43.5-2091.5 and −0.5-2047.5).
- A failed inversion raises an error, which gives UNVERIFIED, never "not
  covered". This is the right choice.

**[Assumption]** The SPOC WCS is accurate to a fraction of a pixel across
the CCD. Not checked here. The edge margin (10 arcsec, half a pixel) is
small compared with WCS errors near the corners of a TESS CCD, which can be
larger. Coverage near edges needs the validation in the plan.

### 2.4 Archive completeness

**[Verified]** The search uses three services: TESScut (which sector and
CCD), the MIT observing schedule (which days), and the public S3 listing
(which files). The S3 bucket holds only the current release. A miss
therefore says little, which is why `can_reject = False` is right.

**[Recommendation]** Check whether MAST's bulk-download scripts
(`tesscurl_sector_N_ffic.sh`), or MAST CAOM, list every FFI of a sector in
one request. That could replace the MIT schedule and the S3 listings, and
would not send the position to TESScut. **[Assumption]** that these lists
are complete; not checked.

### 2.5 Spacecraft position

**[Verified]** The code compares the reported geocentric position of TESS
with JPL Horizons, separately from any decision. This only shows that the
submitter used the same ephemeris. TESS moves 1-4 km/s relative to Earth,
so a 2 s time error moves the expected position by 2-8 km. A check of the
position at the reported time cannot detect the release error.

### 2.6 Point sources

See `tess-point-source-review.md` on `archcheck/tess-b`. In short:

- The fit is statistically correct when its model is exact. **[Experiment]**
- On real images, the χ² is dominated by stationary stars and by the
  1/9-pixel position grid, not by the asteroid. **[Experiment]**
- In 30-minute images a main-belt asteroid can move most of a pixel during
  the exposure (Paolicchi: 0.7 pixel). It is not then a point source.
  **[Verified]** arithmetic from the note's own pixel positions.
- Comparing with the same position in images without the asteroid detects
  Paolicchi at about 130σ. **[Experiment]**

## 3. Software design and code quality

What works well:

- Errors are never turned into "not found". Every failure becomes
  UNVERIFIED, with a reason. This is tested.
- `HttpClient.request_range` is careful: it refuses a server that ignores
  the range, a wrong length or a compressed answer, and never reads a whole
  image by accident. It is useful for other FITS archives.
- The image footprint (`kind = "image"`) is generic: any archive that gives
  a FITS WCS could use it.
- `can_reject` is a simple, general way to say "this source can only
  confirm".
- The documents are clear and honest about limits.

Problems, in the shared core (item 1 is now fixed; see section 5):

1. `timing._start_mid_tai` had a TESS branch: it reads a `clock` dictionary
   from `Exposure.extra`, re-runs the TESS conversion, and parses the TESS
   file name. Shared code now depends on one adapter's private data.
2. `timing.py` has three TESS functions. Two of them (`tess_filename_bounds`
   and `tess_index_dates`) only format UTC times for file names. They were
   put in `timing.py` because AGENTS.md says it is the only place where
   times are converted.
3. `models.py` now imports `astropy.wcs`, and `Footprint` builds a WCS when
   it is created or loaded. Every user of archcheck pays for this.
4. `executor._ask` inverts the WCS for every exposure and observation, then
   `verdicts` does it again. One position whose inversion fails makes the
   whole source fail for every observation in the group.
5. `tess_index.py` and `tess_state.py` are adapter code, but sit in the
   top-level package.

Problems in the adapter:

6. `ffi_path(original=True)` allows only Sector 1. Original releases exist
   for Sectors 2-6 and 8-19.
7. The MIT schedule has a hard-coded fix for one row with a wrong date.
   It is a third-party file, not a MAST product.
8. Each streamed range request opens a new HTTP session, so there is no
   connection reuse.
9. `tess_state.py` keeps a module-level HTTP client and changes its allowed
   hosts.

Tests: there are many, they are well-written and they run offline. But
most expected values were computed by the same code from the same data, so
they protect against change, not against a wrong method. Examples: the
timing tests expect the values `tess_ffi_times` produced; the usage guide's
Juno PASS uses, as the reported time, the mid-time the code itself derived.
New, independent tests were added for the fit (on `tess-b`). For Part A,
the independent evidence is the `BARYCORR` check and the release analysis
in section 2.

## 4. Bugs, risks and recommendations, by priority

| # | Priority | Kind | Item |
| --- | --- | --- | --- |
| 1 | P0 | Science, policy | Sectors 1-19: reported times follow the original release, which NASA corrected by about −2 s. Decide how to compare (section 2.2). Do not widen the tolerance. |
| 2 | P0 | Science | Part B must compare with the same sky in other images. A single-image fit cannot separate the asteroid from stars. |
| 3 | P1 | Science | Check motion during the exposure before treating a source as a point source. 30-minute images of main-belt asteroids are often trailed by more than half a pixel. |
| 4 | P1 | Validation | No Part A test uses an independently reported time from a sector that was correct when first released (Sector 20 or later). Find real C57 reports there. |
| 5 | P1 | Measurement | The fit uses only 1/9-pixel positions. Interpolate the PRF and fit the position continuously. **Done 2026-12-23** (photutils `ImagePSF`, astropy fit). |
| 6 | P2 | Design | TESS code in the shared core (section 3, items 1-5). |
| 7 | P2 | Robustness | One failed inversion fails the whole group. Mark only that observation UNVERIFIED. |
| 8 | P2 | Completeness | Search original releases for Sectors 2-6 and 8-19 too. |
| 9 | P2 | Privacy | TESScut receives each searched position. Prefer a search that does not need it (section 2.4). |
| 10 | P3 | Efficiency | Reuse HTTP connections for range reads. Cache the PRF files (static calibration, 460 kB per measurement), with the user's consent. |
| 11 | P3 | Tidiness | Module-level client in `tess_state.py`; the hard-coded schedule row. |

No clear bug was found that would give a wrong answer today, so the code
was not changed. All the issues above are either policy, design, or
limits of the method.

## 5. Proposed simplification

**[Recommendation]** These change the architecture, so they wait for a
decision.

1. **DONE (agreed and implemented on 13 December 2026).** **A generic time
   declaration instead of a TESS branch.** As implemented: `Exposure` has
   `light_time_s` (the correction the archive added, which the core
   removes) and, for a new `jd` time format, `time_zero_jd` (the FITS
   JDREF). The TESS adapter reads and checks the clock keywords
   (`read_clock`) and gives `exptime_s` = TSTOP - TSTART (not TELAPSE; see
   section 2.1). The file-name check became a generic base-class helper,
   `check_start`. The original proposal was: add to
   `Exposure` one optional field, for example `light_time_s`: "a correction
   that the archive added to `time_native`, in seconds; archcheck removes
   it". Add a `jd` time format with a stated zero point. The adapter then
   returns `time_native` = TSTART (as written), `time_scale` = TDB,
   `exptime_s` = TELAPSE, and `light_time_s` = BARYCORR in seconds. The
   TESS branch, the `clock` dictionary and the file-name check leave
   `timing.py`. The same declaration fits Kepler/K2 and other spacecraft
   archives that publish barycentric times.
2. **A general helper to format UTC times**, in `timing.py`
   (`utc_strftime(mjd, fmt)`). The TESS file-name functions then move to
   the adapter.
3. **Adapter code in one place**: `archcheck/adapters/mast_tess/`
   holding the adapter, the index and the file-name rules. `tess_state.py`
   is a separate diagnostic, not part of `Checker`: keep it outside the
   package, for example in `tools/`.
4. **Load the WCS lazily**, only when a position is tested, and import
   `astropy.wcs` there. `Footprint` would check the cards when created,
   but build the transform on first use.
5. **One inversion per observation and exposure**, cached, used by both the
   executor and `verdicts`; a failure marks only that observation.
6. **Investigate a one-request file list per sector** (section 2.4) to
   replace three services.

What should stay: `request_range`, the image footprint, `can_reject`, the
strict header checks, and the rule that a failure is never "not found".

## 6. Suggested sequence of pull requests

Each builds on #119 and is small enough to review.

1. **Shared building blocks, no TESS**: `HttpClient.request_range`, the
   image footprint (with lazy WCS), `can_reject` and INCONCLUSIVE in
   `verdicts` and README rule 2. Tests that DECam, CFHT and Rubin are
   unchanged.
2. **Generic time declaration** (after agreement on section 5, item 1).
3. **TESS Part A, current releases only**: the adapter, its index, the
   research note with the correction, the plan, `testing` in the registry.
4. **Original releases for Sectors 1-19**, after the MPC has decided how
   to treat release-dependent times (section 2.2).
5. **Spacecraft position diagnostic** (`tess_state`), as a tool, optional.
6. **Part B, measurement only**: single-image fit with continuous position,
   motion check, independent tests. Never changes a decision.
7. **Part B, difference with neighbouring images**, and the tools for the
   validation study in the plan.

## 7. Sources

Data Release Notes at https://archive.stsci.edu/missions/tess/doc/tess_drn/:

- DRN 1 (Sector 1) §3.10: "Due to an error in the spacecraft clock kernel,
  the two-minute cadence durations vary by ∼0.51 msec and the FFI durations
  vary by ∼7.8 msec".
- DRN 25 (Sector 18): cameras are "staggered by 0.5 seconds … Camera 1 (0
  second offset), Camera 3 (0.5…), Camera 4 (1.0…), and Camera 2 (1.5…)";
  "the FFI time stamps are not corrected"; "absolute accuracy of the
  timestamps (± 50 ms)".
- DRN 27 (Sector 20) §3.3: "The reported times are too large by 2 seconds.
  The issue was caused by an off-by-one error in ground system software …
  timestamps from Sectors 1–19 can be corrected by subtracting 2 seconds."
- DRN 30 (reprocessing of Sectors 14-19) §2.1: "the reported times in
  previous data releases were too late by 2 seconds"; start times "shifted
  forward by 31 milliseconds, and the end times … by 11 milliseconds".
- DRN 42 (reprocessing of Sectors 1-13, DR42 and DR46): "A drift term in
  the spacecraft clock kernels was present in Sectors 1–6 … about 2 seconds
  by the end of Sector 6 … removing this error in DR42 and DR46."

Others:

- TESS Science Data Products Description Document, EXP-TESS-ARC-ICD-TM-0014
  Rev F, Table 4 (header keywords).
- TESS Instrument Handbook §2.6.2 and §9.2 (cosmic-ray mitigation), §9.6
  (time accuracy).
- Woods et al. 2021, PASP 133, 014503, §4.7: LINEAR-TESS reported "UTC time
  at the midpoint of the integration", after removing the barycentric term.
  It does not say which release was used.
- MAST PRF README:
  https://archive.stsci.edu/missions/tess/models/prf_fitsfiles/start_s0004/00README.txt
  ("accurate to 1--5%").

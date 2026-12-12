# Checking TESS observations submitted to the MPC

**Research note · 12 December 2026 · Observatory code C57**

The Minor Planet Center (MPC) can check the time and sky position of a
standard TESS observation against a calibrated full-frame image (FFI).
The image also lets us look for a point source at the reported position.
**Keep automatic rejection off while validating both checks.** The same
exposure can have different times in two official data releases. A faint
source can also be hard to distinguish from the background.

This note reports experiments with public data. In archcheck, Part A
checks the exposure and coverage. Part B checks for a signal. The
[archcheck README](../README.md) describes what the software implements.
The measurements below do not establish acceptance thresholds.

| Question | Evidence from this study | What remains open |
| --- | --- | --- |
| Was there an exposure at the reported time? | Seven original Sector 1 images matched seven MPC times to within 1.5 milliseconds. | Which release supplied each submitted time? |
| Did the detector cover the position? | All seven positions mapped onto science pixels in those images. | How reliable is the mapping near edges, gaps and on frames with poor pointing? |
| Was there a point source? | Bright peaks followed predictions for Metis and Juno. A historical Paolicchi position gave a weaker result. | What detection rule works across fields, brightnesses and detectors? |

## What counts as one observation

[C57 is the Transiting Exoplanet Survey Satellite (TESS)](https://minorplanetcenter.net/iau/lists/ObsCodes.html).
Use a **single archived FFI** as the measurement unit. TESS combines short
integrations on board to make each FFI. The nominal intervals were 1,800 s
in Sectors 1–26, 600 s in Sectors 27–55 and 200 s from Sector 56 in the data
studied here. See [NASA's data product guide](https://heasarc.gsfc.nasa.gov/docs/tess/data-products.html).

The scope here is a point source measurable in one such image. Exclude
observations made by stacking multiple FFIs and measurements of trails.
A series of separate images can help validate the method. Each image must
supply its own evidence.

## Find the image and recover its time

Use the [MIT observing intervals](https://tess.mit.edu/public/files/TESS_FFI_observation_times.csv)
to narrow the search to a sector and orbit. A sector is a period during
which TESS observes one field. [TESScut](https://mast.stsci.edu/tesscut/docs/getting_started.html)
can suggest the camera and detector (CCD) for a sky position. It can also
return small image cutouts for all available times in a sector. These are
useful ways to find candidates. An interval or a predicted pointing alone
does not establish coverage.

Check the actual calibrated `_ffic.fits` product in the [Mikulski Archive
for Space Telescopes (MAST)](https://archive.stsci.edu/missions/tess/ffi/).
Search adjacent days when the time interval crosses midnight. Save the
full path, data release (`DATA_REL`), camera, CCD, cadence number
(`FFIINDEX`, if present) and quality flags (`DQUALITY`). A filename alone
can identify different products in different directories.

### Convert the image midpoint to UTC at TESS

The time needed by the MPC is the midpoint at the spacecraft. The sampled
science image headers use Barycentric Dynamical Time (TDB) and include
a light travel correction to the Solar System barycentre. Converting
the time scale to UTC alone leaves this correction in place.

Use the **science image extension**. The primary header and the science
extension can give different times in early releases. Check that `TIMESYS=TDB`,
`TIMEREF=SOLARSYSTEM` and `TIMEUNIT=d`. For these products the following
Astropy calculation reverses the recorded correction. All header time
values in the calculation are in days.

```python
from astropy.time import Time

# h is the FITS header of the science image, normally HDU 1.
mid = (h["TSTART"] + h["TSTOP"]) / 2
at_tess = h["BJDREFF"] + mid - h["BARYCORR"]
utc_mid = Time(h["BJDREFI"], at_tess, format="jd", scale="tdb").utc
```

For a TESScut time series with the same convention, replace
`mid - h["BARYCORR"]` with each row's `TIME - TIMECORR`. Keep the two
parts of the Julian date separate to preserve precision. Use the
correction recorded for that product once. The reference pixel for an
FFI is given by `BTC_PIX1` and `BTC_PIX2`. Adding a new correction for
the asteroid's direction would change the question.

For example, [Metis in Sector 71](https://archive.stsci.edu/missions/tess/ffi/s0071/2023/297/3-4/tess2023297115829-s0071-3-4-0266-s_ffic.fits)
has `TSTART=3242.002057547519`, `TSTOP=3242.004372129833` and
`BARYCORR=0.002320051`. The correction is **+200.452 s**. The recovered
midpoint is **2023-10-24 12:00:08.127 UTC**. The elapsed interval
(`TELAPSE`) is about 200 s, while the effective integration time
(`EXPOSURE`) is 158.4 s. Using half the latter to move from start to
midpoint would give a time about 20.8 s too early. The header's
`DATE-OBS` describes the start and can retain a barycentric correction.
See the [TESS archive product specification](https://archive.stsci.edu/missions/tess/doc/EXP-TESS-ARC-ICD-TM-0014-Rev-F-FINAL.pdf).

### Check the science pixels

Use the image's world coordinate system (WCS), including its distortion
terms, to map right ascension and declination to a pixel. Compare with
the science limits in the header. In the examples the array was
2,136 × 2,078 pixels. The active columns were 45–2,092 (`SCCSA` to
`SCCED`) and rows 1–2,048 (`SCIROWS` to `SCIROWE`) in one-based FITS
coordinates. Add one to zero-based array coordinates before comparing.
Pixels outside this rectangle include readout data. An invalid WCS or
a missing header leaves coverage unresolved.

## A historical test with (3176) Paolicchi

The [MPC Observations API](https://docs.minorplanetcenter.net/mpc-ops-docs/apis/get-obs/)
returned 996 distinct observation times for designation `3176` in
`ADES_DF` format after selecting `stn=C57`. They span 25 July to
22 August 2018. The analysis used two different tests. In both,
**residual = reported UTC time − reconstructed UTC midpoint**.

### All 996 reports compared with two time series

We requested two 3 × 3 pixel TESScut time series in Sector 1. They were
centred at (329.18833°, −40.89004°) and (324.75107°, −42.62587°).
Each contained 1,282 cadences. We compared every reported time with the
nearest midpoint in **each** series, regardless of the asteroid's position.

| Camera and CCD | Residual range (s) | Median (s) | Within 1 s | Within 3 s |
| --- | ---: | ---: | ---: | ---: |
| 1, 2 | +0.958 to +2.637 | +1.960 | 1 | 996 |
| 1, 1 | +0.978 to +2.657 | +1.980 | 1 | 996 |

**This is a timing comparison only.** It gives no count of how many
positions landed on the correct detector or had a visible source.
For 995 reports the nearest time differed by more than one second on
both detectors. The 20 ms difference between detectors is consistent
with the staggered CCD readout. A blanket three-second tolerance would
conceal the release difference.

### Seven original images checked individually

For seven reports spread across the interval, we read the original
calibrated image headers and projected the reported positions through
each WCS. The [original Sector 1 files](https://archive.stsci.edu/missions/tess/ffi/s0001_original/)
were data release 1. The [reprocessed files](https://archive.stsci.edu/missions/tess/ffi/s0001/)
were release 42. Each row below uses the same camera and CCD for both
releases. Pixel coordinates refer to the original image and start at zero.

| Reported UTC in 2018 | CCD on camera 1 | Original pixel (x, y) | Original residual (ms) | Reprocessed residual (s) |
| --- | ---: | ---: | ---: | ---: |
| Jul 25 22:44:42.704 | 2 | 100.3, 630.6 | −0.585 | +1.949 |
| Aug 03 02:14:43.033 | 1 | 1992.2, 583.9 | −1.192 | +2.580 |
| Aug 07 06:44:42.286 | 1 | 1853.2, 560.6 | −1.074 | +1.978 |
| Aug 11 06:14:42.147 | 1 | 1700.4, 552.4 | −1.209 | +1.977 |
| Aug 13 12:44:42.065 | 1 | 1622.0, 559.3 | −1.151 | +1.973 |
| Aug 18 00:44:41.918 | 1 | 1477.8, 576.0 | −1.407 | +1.982 |
| Aug 22 09:14:41.757 | 1 | 1343.1, 589.7 | −0.748 | +1.971 |

The final example also illustrates a change in quality flags. The
original image has `DQUALITY=0`. The reprocessed image has `DQUALITY=2048`,
which indicates predicted stray light from Earth or the Moon. Check the
local background before using the pixels.

> **Correction (independent review, 12 December 2026).** NASA's release
> notes say that TESS times in Sectors 1-19 were first released about 2 s
> too late, and were corrected in reprocessed releases (DRN 27, 30 and 42).
> So the reprocessed times are the better estimate of when the light
> arrived, and the MPC reports below inherit the original error. For camera
> 1 the documented corrections predict a shift of −1.979 s, as measured.
> See [the review](tess-review.md), section 2.2.

These seven headers support the original release as the source of the
reported times. The agreement measures consistency with that release.
It does not establish millisecond accuracy of the spacecraft clock.
[Release note 42](https://archive.stsci.edu/missions/tess/doc/tess_drn/tess_reprocessing-sector_1_13_drn42_v02.pdf)
describes clock drift and electronic corrections.
[Release note 30, section 2.1](https://archive.stsci.edu/missions/tess/doc/tess_drn/tess_reprocessing-sector_14_19_drn30_v02.pdf)
explains the camera and CCD timing offsets. Product names can change
too. On 3 August the original filename contains `015943` and the
reprocessed name contains `015942`.

### Checking the observer's position at one epoch

For MPC observation `LWhAu54w0000EhPb0100001TX`, the reported position
was (325.34599°, −42.50835°) at 2018-08-11 06:14:42.147 UTC.
The [original image](https://archive.stsci.edu/missions/tess/ffi/s0001_original/2018/223/1-1/tess2018223055942-s0001-1-1-0120-s_ffic.fits)
gave 06:14:42.148209 UTC. The [reprocessed image](https://archive.stsci.edu/missions/tess/ffi/s0001/2018/223/1-1/tess2018223055942-s0001-1-1-0120-s_ffic.fits)
gave 06:14:40.170247 UTC.

At the reported epoch the submitted spacecraft position in kilometres
relative to Earth's centre was (121472.600, 207815.323, 109516.158).
A [JPL Horizons](https://ssd-api.jpl.nasa.gov/doc/horizons.html) geometric
state vector for TESS (`COMMAND=-95`, `CENTER=500@399`, `TIME_TYPE=UT`,
`REF_SYSTEM=ICRF`, `REF_PLANE=FRAME`, `VEC_CORR=NONE`, `OUT_UNITS=KM-S`)
gave (121472.60023, 207815.32168, 109516.15778). The positions differ by
**1.36 m** in three dimensions. This checks one observer position. The
submitter may have used the same ephemeris. It cannot establish a source
detection or a general tolerance for spacecraft positions.

## Looking for a point source

![Three independent TESS images show a bright peak moving from upper left to lower right through the predicted positions of Metis.](metis.png)

*Metis, 24 October 2023. Each panel shows one unstacked FFI cutout. Fixed
sources stay in place while the brightest peak moves. The circles mark
predictions from TESS. Their radii are for display only.*

For (9) Metis and (3) Juno we used **predictions**, independent of any
MPC submission. We asked Horizons for astrometric coordinates as seen
from TESS (`CENTER=@-95`, quantity 1) at each recovered midpoint. We
mapped each prediction through the image WCS. In a 5 × 5 pixel box
around the nearest pixel, we subtracted the median of the larger cutout
and measured the flux-weighted centre. The last column gives the angular
separation from the prediction.

| Object and UTC midpoint | Sector, camera, CCD | FFIINDEX | Predicted RA, Dec (degrees) | Offset |
| --- | --- | ---: | --- | ---: |
| Metis · Oct 24 2023 06:00:08.137 | 71, 3, 4 | 870174 | 96.187409, +23.520236 | 1.44″ |
| Metis · Oct 24 2023 12:00:08.127 | 71, 3, 4 | 870282 | 96.225616, +23.528261 | 2.14″ |
| Metis · Oct 24 2023 18:00:08.118 | 71, 3, 4 | 870390 | 96.263091, +23.536146 | 0.40″ |
| Juno · Nov 26 2023 00:00:07.326 | 72, 4, 2 | 884322 | 162.597211, +0.249182 | 0.64″ |

We read the FITS headers and selected rows of the science image using
HTTP byte ranges. For the 19 × 19 cutouts we retrieved 19 full rows
(162,336 bytes) from each 35,547,840-byte file. Verify the returned
range and length before interpreting pixels. A short read gives no
evidence about source brightness.

The brightest pixel in each cutout was the nearest pixel to the prediction.
The [Metis images](https://archive.stsci.edu/missions/tess/ffi/s0071/2023/297/3-4/)
used 19 × 19 cutouts. The [Juno image](https://archive.stsci.edu/missions/tess/ffi/s0072/2023/329/4-2/tess2023329235828-s0072-4-2-0267-s_ffic.fits)
used 13 × 13. Juno's file sits under the previous UTC day because the
image began before midnight. All four frames had `DQUALITY=0`. Expected
motion during one frame was 1.2–2.5 arcsec, small compared with a TESS
pixel of about 21 arcsec.

### A trial fit to the shape of the source

The [TESS pixel response function (PRF)](https://archive.stsci.edu/missions/tess/models/prf_fitsfiles/)
models how a point source distributes light across pixels. We interpolated
four nearby models for each detector, using the Sector 1–3 models for
Paolicchi and the later models for Metis and Juno. On a 7 × 7 cutout we
fitted a positive source amplitude and a sloping background by unweighted
least squares. We searched up to 10/9 pixel from the central pixel along
each axis in steps of 1/9 pixel. The offset is relative to the position
used to select the cutout.

| Target position | Peak / median (electrons per second) | PRF offset | Correlation of pixels with fitted PRF shape |
| --- | ---: | ---: | ---: |
| Metis at noon, predicted | 8,038 / 346 | 2.00″ | 0.997 |
| Juno, predicted | 10,432 / 1,061 | 0.13″ | 0.999 |
| Paolicchi, 11 August report, reprocessed pixels | 168 / 136 | 1.62″ | 0.658 |

A close fitted position can coexist with weak evidence. The Paolicchi
fit used the reprocessed pixels and the submitted coordinates. It remains
inconclusive. A search near a supplied position can fit noise or a
background star. Correlation is descriptive here. It gives neither a
detection probability nor an estimate of the astrometric uncertainty.

## Can a catalogue replace the pixel check?

A suitable catalogue would provide independent single-image detections,
measured coordinates, uncertainties, quality flags and links to specific
FFIs and releases. We did not identify a public catalogue with documented
completeness for this purpose as of the date of this note.

| Resource | What it offers and how to use it |
| --- | --- |
| [LINEAR-TESS, Woods et al. (2021)](https://doi.org/10.1088/1538-3873/abc761) | Section 4.7 describes MPC submissions and timing. Ask the team about per-frame detections and image identifiers. Looking up a reported measurement in the MPC itself would be circular. |
| [TESS Asteroid Database (TAD)](https://archive.stsci.edu/doi/resolve/resolve.html?doi=10.17909/f501-br69) | The MAST DOI page was reserved for a future product. Check availability and the meaning of its coordinates before adoption. |
| [TSSYS-DR1, Pál et al. (2020)](https://doi.org/10.3847/1538-4365/ab64f0) | Provides 9,912 asteroid light curves. Useful for selecting validation targets. |
| [TEQUILA](https://archive.stsci.edu/hlsp/tequila) | Difference photometry for variable sources in Sectors 1–26. Its Solar System flags can help identify contamination. |
| [tess-asteroids](https://altuson.github.io/tess-asteroids/) | Extracts moving-target pixels and light curves. A position used to extract flux is a prediction unless measured separately. |

A missing entry in any of these resources is insufficient evidence to
reject a submission.

## Validation before operational use

1. **Preserve provenance.** Request the FFI identifier and release when
   possible. Compare original and reprocessed times for older data.
   Investigate ambiguous matches individually. Keep these cases out of
   automatic rejection until the MPC agrees on the time convention.
2. **Measure errors in coverage.** Test known observations on all cameras
   and cadence regimes, especially near detector boundaries and gaps.
   Verify the same result for a single report and for a batch. Treat
   incomplete archive answers and unusable headers as unresolved.
3. **Calibrate the signal test separately.** Fit a PRF with the pixel
   uncertainties. Compare with a background-only model. Check neighbouring
   images for fixed stars, blending and artefacts. Include empty sky,
   deliberately displaced positions and injected point sources. Report
   recovery and false detections by brightness, crowding and quality flag.
4. **Evaluate on new data without affecting submissions.** Record image
   provenance, timing residuals, pixel coordinates, quality flags and
   fit diagnostics. Have MPC staff inspect disagreements on a held-out
   sample before setting thresholds. A missing image, an unusable image
   and a valid image with no measurable source require separate handling.

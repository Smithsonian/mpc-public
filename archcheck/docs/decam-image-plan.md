# DECam (W84) image check: plan

W84 is the observatory code named most often in the MPC's helpdesk tickets
about archival submissions: 204 of the 507 open tickets on 28 December 2026.
Most are archival DECam measurements of TNO candidates. This page covers
Part B for W84: is there a signal at the reported position in the reported
exposure?

## Scope

- **In scope:** detections bright enough to be seen in one exposure.
- **Out of scope for now:** measurements made by stacking exposures
  (shift-and-stack). Those need their own method, and a report of one
  can't be checked against a single image.
- **Diagnostic only.** Nothing here changes a verdict. Part A
  (`noirlab_archive`) decides which exposure; Part B only measures.

## How it works (`archcheck/imaging/decam.py`)

1. **Products.** Part A gives the raw exposure (`c4d_YYMMDD_HHMMSS_ori`).
   `find_products` finds its InstCal image (`_ooi`), weight map (`_oow`,
   inverse variance) and data-quality mask (`_ood`, 0 = good) at the NOIRLab
   Astro Data Archive, by name and mid-time, newest complete version.
2. **CCD.** `read_headers` fetches every extension's header from the
   archive (about 150 kB). `locate` finds the CCD whose WCS holds the
   position. A position in a gap between CCDs is reported as off the CCD,
   not as "no signal".
3. **Pixels.** Only that one extension of each product is downloaded:
   about 5 MB of image, 2.5 MB of weights and 0.1 MB of mask, not the
   316 MB file. The image's own WCS decides the pixel position.
4. **Measurement.** A pixel-integrated Gaussian with the CCD's FWHM (from
   its header) and a constant background, fitted by weighted least
   squares, with masked pixels left out:
   - forced at the reported position;
   - free within 1 arcsec, on a quarter-pixel grid;
   - other sources in the stamp are masked, so they don't bias the
     background.

   SEP's shape at the position is added, as for Hubble.
5. **Difference.** Fluxes are put on a magnitude-25 scale from MAGZERO.
   `find_references` lists other InstCal images of the field in the same
   filter; `difference_instcal` subtracts the forced flux at the same sky
   position. A moving object is absent from the other exposure; a star or
   galaxy is not.

## Known limits

- **Speed.** One measurement downloads about 8 MB and the header JSON. On
  28 December 2026 this took 1-4 minutes, mostly the weight map (once
  197 s). The 300 s download limit (`HttpClient.max_download_s`) applies.
- **MAGZERO** is assumed to give total counts for magnitude zero, as the
  DECam Community Pipeline documents. The difference only needs it to be
  consistent between exposures; validation step B1 checks that.
- **Point sources only.** TNOs move about 1-5 arcsec per hour, so they
  barely trail in a DECam exposure. Faster objects (NEOs, main belt) trail,
  and the Hubble trail fit (`imaging/trail.py`) would be the model.
- **The reference gap.** It has to be long enough for the object to move
  several FWHM, which for a TNO can be hours. The TESS study (B3) showed a
  shorter gap is better once that's met, because the sky changes less.
- **Reference images can be in another filter or a different pipeline
  version.** `same_band` is recorded; validation uses the same filter only.

## Validation

- **B1 (designed 28 December 2026, `docs/validation/decam-b1/`):** known
  numbered TNOs and Centaurs in published W84 observations. Measured at
  their Horizons positions from W84, with a blank position 20 arcsec away,
  and the difference with another exposure of the field. Results:
  `docs/decam-validation.md`.
- **Next:** injected sources of known flux, to measure how faint a
  single-exposure detection can be found; then the helpdesk cases.

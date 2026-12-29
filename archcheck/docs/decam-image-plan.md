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
3. **Pixels.** A cut-out of that CCD of each product, from Astro Data
   Lab's cut-out service (`https://datalab.noirlab.edu/svc/cutout`, given
   the archive file name and extension; the file does not have to be in
   Data Lab's image index). About 0.1 MB each, 1-16 s on 28 December 2026.
   If the service fails (it answered HTTP 500 for 1 of 5 exposures tried),
   the whole CCD comes from the archive instead: about 5 MB of image,
   2.5 MB of weights and 0.1 MB of mask, 1-4 minutes. `pixels_from` says
   which. The image's own WCS decides the pixel position.
4. **Measurement.** A pixel-integrated Gaussian with the CCD's FWHM (from
   its header) and a constant background, fitted by weighted least
   squares, with masked pixels left out:
   - forced at the reported position;
   - free within 1 arcsec, on a quarter-pixel grid;
   - other sources in the stamp are masked, so they don't bias the
     background.

   SEP's shape at the position is added (`imaging/shape.py`, as in the
   Hubble prototype, #139).
5. **Difference.** Fluxes are put on a magnitude-25 scale from MAGZERO.
   `find_references` lists other InstCal images of the field in the same
   filter; `difference_instcal` subtracts the forced flux at the same sky
   position. A moving object is absent from the other exposure; a star or
   galaxy is not.

## NSC DR2 first (`archcheck/imaging/nsc.py`, `w84.py`)

Before any pixels are fetched, `measure_w84` asks the NOIRLab Source
Catalog DR2 (`nsc_dr2.meas`, through Data Lab's query service) for a
detection in Part A's exposure within 1″ of the reported position. It
takes about 5 s.

- A row there shows there was a signal, and the image is not measured.
- No row, a date after NSC DR2 (November 2019), or NSC unreachable: NSC
  says nothing, and the image is measured as above. A missing row is
  never the answer, because NSC keeps only S/N ≥ 5 sources that pass its
  own checks.

In B1's 51 observations up to 2019, 21 had such a row, and no blank
position 20″ away had a source within 1″. The research notes are in
`archcheck-external-data/nsc-catalog-research/`.

## Known limits

- **Speed.** The CCD is predicted from the exposure's pointing and a fixed
  CCD layout (`imaging/decam_layout.json`, measured from 16 exposures; see
  `docs/validation/decam-layout/`), and the cut-outs carry the CCD's FWHM.
  A measurement then takes about 30-60 s. Within 20 arcsec of a CCD edge,
  or for a CCD absent from files of that date, the header JSON (about
  150 kB, 15-100 s) decides instead. Data Lab refuses some files (HTTP 500,
  about a third of those tried); the archive fallback then takes 2-5
  minutes. Searching Data Lab's index (SIA) is not used: it was slow and
  lacked most of the exposures W84 reports use.
- **MAGZERO** is assumed to give total counts for magnitude zero, as the
  DECam Community Pipeline documents. The difference only needs it to be
  consistent between exposures; validation step B1 checks that.
- **Point sources only.** TNOs move about 1-5 arcsec per hour, so they
  barely trail in a DECam exposure. Faster objects (NEOs, main belt) trail,
  and the Hubble trail fit (`imaging/trail.py` in #139) would be the model.
- **The reference gap.** It has to be long enough for the object to move
  several FWHM, which for a TNO can be hours. The TESS study (B3, on the
  #145 branch) showed a shorter gap is better once that's met, because the
  sky changes less.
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

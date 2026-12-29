# DECam CCD layout (28 December 2026)

`archcheck/imaging/decam_layout.json` places a position on a DECam CCD from
the exposure's pointing alone, so the image check can ask Data Lab for that
CCD's cut-outs without first fetching the archive's header answer (15-100 s).

- `layout_study.py`: for 16 InstCal exposures (2014-2026; the 2014 test
  exposure and those B1 matched), the archive's `ra_center`/`dec_center` and
  each CCD's outline from its own WCS, as tangent-plane offsets.
  `exposures/` holds the result per exposure (the header answers are not kept).
- `layout_build.py`: the packaged layout is the median outline of each CCD;
  then a leave-one-out test against each exposure's own WCS (`results.txt`).

## Results

- The layout is fixed to within 9.8 arcsec at worst between exposures
  (median 3-6 arcsec), with a mean shift of about 0.1 arcsec. The
  differences grow towards the field edge (refraction, filter).
- Leave-one-out, 20 arcsec margin: all 29 B1 positions (16 object, 13
  blank) get the right CCD. Of 22,663 random positions on a CCD, 20,053 get
  the right CCD, 2,402 are within 20 arcsec of an edge and are left to the
  header answer. The other 208 are S30 in files before 2017, when S30 was
  absent; `predict_ccd` now leaves those to the header answer too.
- S30 (CCDNUM 2) is absent from files up to 2017-01-09 and present from
  2017-03-25; N30 (CCDNUM 61) is absent throughout. The extension number is
  guessed from these dates and corrected from each cut-out's own CCDNUM.
- Live (28 December 2026), measuring B1 exposures without the header answer:
  29-36 s, with the same forced flux as B1's whole-CCD measurement. An
  exposure Data Lab does not serve (HTTP 500) falls back to the header
  answer and the archive: 121 s, also the same flux.

# cadc_ssois cassettes

Recorded live from CADC SSOIS's fixed-position search
(`https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/cadcbin/ssos/fixedssos.pl`) on
2026-12-09 with the adapter's own `build_params`:

- `fixed_227.525_-27.026.tsv`: every DECam image containing RA 227.525, Dec
  -27.026 (431 rows, all dates), including the integration fixture's raw file
  `c4d_140428_080931_ori` and its processed products.
- `fixed_empty_10.0_85.0.tsv`: a position with no DECam images. The answer is
  only the header line.
- `fixed_568_150.121_2.206_excerpt.tsv`: part of the CFHT/MegaCam answer at
  RA 150.1208, Dec 2.2057 (COSMOS). It has the header and the rows dated
  2013-01-14 to 2013-01-19, copied unchanged. The full answer has 4,969 rows
  (663 KB). That is too large to keep, so the live test reads it in full.

What the live service showed (2026-12-09):

- Columns: Image, Date/Time, Filter, Exptime, Image_target,
  Telescope/Instrument, Datalink. For DECam, Image is "<file name> <md5>" and
  Datalink points back to the NOIRLab archive. For MegaCam, Image is the
  exposure name (for example `1605920o`) and Datalink points to CADC.
- Date/Time is the exposure mid-time in UTC, truncated to whole seconds:
  08:08:12 for the fixture (NOIRLab `dateobs_center` 08:08:12.434684), 07:58:24
  for 07:58:24.506088.
- `telinst` filters by instrument. This search ignores `epoch1`/`epoch2`, so
  it returns every date. For example, a deep field such as COSMOS returns
  about 25,000 DECam rows (6.8 MB, 2.4 s).
- A malformed request (bad or missing `pos`) gets HTTP 200 with an empty body.
- The index is behind NOIRLab. At COSMOS its DECam rows ended 2026-01-05, but
  NOIRLab had exposures there up to 2026-11-27.
- The `userephem` search would accept a time window. But it returned an empty
  body for every ephemeris format we tried. The section of the documentation
  that describes the format no longer exists.

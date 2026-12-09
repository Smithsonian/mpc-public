# cadc_ssois cassettes

Recorded live from CADC SSOIS's fixed-position search
(`https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/cadcbin/ssos/fixedssos.pl`) on
2026-12-09 with the adapter's own `build_params`:

- `fixed_227.525_-27.026.tsv`: every DECam image containing RA 227.525, Dec
  -27.026 (431 rows, all dates), including the integration fixture's raw file
  `c4d_140428_080931_ori` and its processed products.
- `fixed_empty_10.0_85.0.tsv`: a position with no DECam images; the answer is
  the header line alone.

What the live service showed (2026-12-09):

- Columns: Image ("<file name> <md5>"), Date/Time, Filter, Exptime,
  Image_target, Telescope/Instrument, Datalink (back to the NOIRLab archive).
- Date/Time is the exposure mid-time in UTC, truncated to whole seconds:
  08:08:12 for the fixture (NOIRLab `dateobs_center` 08:08:12.434684), 07:58:24
  for 07:58:24.506088.
- `telinst` filters by instrument. `epoch1`/`epoch2` are ignored by this
  search, so every date comes back: a deep field such as COSMOS returns about
  25,000 DECam rows (6.8 MB, 2.4 s).
- A malformed request (bad or missing `pos`) gets HTTP 200 with an empty body.
- The index lags NOIRLab: at COSMOS its DECam rows ended 2026-01-05, while
  NOIRLab had exposures there to 2026-11-27.
- The `userephem` search, which would take a time window, returned an empty
  body for every ephemeris format tried; the documentation section describing
  the format no longer exists.

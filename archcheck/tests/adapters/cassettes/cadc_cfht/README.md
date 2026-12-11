# cadc_cfht cassettes

Recorded live from CADC's TAP service
(`https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/argus/sync`) on 2026-12-09 with
the adapter's own `build_query`. They were recorded again as VOTable on
2026-12-11, when the TAP code moved to pyvo; the row did not change.

- `tap_1605920_150.121_2.206.xml`: raw MegaCam science exposures starting in a
  window round 2013-01-17 13:10 UTC at RA 150.1208, Dec 2.2057 (COSMOS). One
  row: exposure `1605920o`, 120.115 s, proposal 13AD99.
- `tap_empty.xml`: the same position in Hawaiian daytime; no rows.
- `tap_bad_column.txt`: the HTTP 400 body for a query naming a missing column.

What the live service showed (2026-12-09):

- `caom2.Observation` joined to `caom2.Plane` answers a time-and-position query
  in about 0.5 s (`ivoa.ObsCore` is as fast with a time window, but a query
  without one took 34 s). Science exposures have `intent = 'science'` and
  `type = 'OBJECT'`; raw ones are `calibrationLevel = 1`.
- `time_bounds_lower` and `time_bounds_upper` are MJDs whose difference equals
  `time_exposure` (seconds). `time_bounds_lower` is sometimes given to five
  decimals only (0.86 s), sometimes to seven.
- `position_bounds` is the mosaic outline, `polygon ra dec ...` (about 1 by 1
  degree).
- Not yet confirmed: that `time_bounds_lower` is the shutter-open time in UTC.
  CADC's file service returned 503 for every CFHT header that day (its status
  page showed a partial outage). SSOIS's mid-times for three exposures differ
  from `time_bounds_lower` + exptime/2 by 0.3 to 2.0 s, beyond what SSOIS's
  whole-second truncation explains, so the headers need checking before the
  source is made active.

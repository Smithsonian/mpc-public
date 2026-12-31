# cadc_subaru cassettes

Recorded live from CADC's TAP service
(`https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/argus/sync`) on 2026-12-30, with
the adapter's own `build_query`. Nothing in these files is invented.

- `tap_HSCA021804_177.775_3.905.xml`: HSC sky exposures that start within 10
  minutes of 2015-01-25 13:45:18 UTC, at RA 177.77479, Dec 3.90456. This is the
  position of K01XP5Z (2001 XZ255) that the MPC published for
  2015-01-25T13:45:47.980Z (T09, reference `~8r3J`). Two rows: `HSCA021802XX`
  (3 s) and `HSCA021804XX` (60 s). The second one is the exposure of the
  published observation: its middle is 0.04 s before the published time.
- `tap_empty.xml`: the same position half a day earlier, in Hawaiian daytime; no
  rows.
- `tap_bad_column.xml`: the HTTP 400 body for a query naming a missing column.

What the live service showed (2026-12-30):

- The collection `SUBARU` has 28,322 rows with `instrument_name = 'HSC'`, from
  2014-03-25 to 2016-06-02. The last change was on 2018-04-24. It also has rows
  for Suprime-Cam, FOCAS, CIAO and FCS. The adapter does not ask for them.
- For 99 exposures of 2015-05-20 from 06:00 UTC on, `time_bounds_lower` equals the
  start time in SMOKA's list, and none of SMOKA's exposures is missing. The centre of
  `position_bounds` is 0.14 arcsec from SMOKA's pointing, for all 99.
- `position_bounds` is a square, with its corners 1.2476 degrees from the centre.
  It is not the outline of the camera.
- A query without a time window or an ID can take longer than 180 s.

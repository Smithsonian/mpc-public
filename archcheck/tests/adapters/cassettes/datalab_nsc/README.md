# datalab_nsc cassettes

The adapter queries the NSC DR2 image table `ivoa_nsc_dr2.siav1` through Data
Lab's TAP service (`https://datalab.noirlab.edu/tap/sync`). Recorded live
with the adapter's own `build_query`. The answers were first recorded as CSV
on 2026-12-09, then recorded again as VOTable on 2026-12-11, when the TAP code
moved to pyvo. The rows did not change.

- `tap_fixture_227.525_-27.026.xml`: CCD images starting between 07:48:11 and
  08:08:13 UTC on 2014-04-28 near RA 227.525, Dec -27.026. Nine rows from three
  exposures, including CCD 26 of `c4d_140428_080931_ooi_VR_v1`, the
  integration fixture.
- `tap_empty_10.0_85.0.xml`: the same night at RA 10, Dec +85, which DECam
  cannot observe (2026-12-11). No rows.
- `tap_bad_column.xml`: the answer to a query that names a column that does
  not exist. TAP replies with HTTP 200 and a VOTable whose QUERY_STATUS is
  ERROR. It does this even when the query asked for CSV.
- `sia_nsc_dr2_db_error.xml`: recorded from Data Lab's SIA endpoint during its
  outage that afternoon (QUERY_STATUS ERROR, "Cannot connect to database"). The
  tests use it for the same failure through TAP, because TAP uses the same
  error format.
- `tap_pool_error.xml`: recorded from TAP on 2026-12-13, during another
  outage. QUERY_STATUS ERROR, "CannotGetJdbcConnectionException: Could not
  get JDBC Connection ... pool error Timeout waiting for idle object". The
  query was a count of `instrument_name` and `telescope` for one night.

What the live services showed (2026-12-09):

- `date_obs` is the header DATE-OBS (exposure start, UTC). It matched the raw
  file header of the fixture. `mjd_obs` is the same instant as an indexed MJD
  (Modified Julian Date). `exptime` is in seconds. `ra1, dec1 ... ra4, dec4`
  are the CCD's corners in order. The service respects MAXREC.
- Why not SIA (`/sia/nsc_dr2`), which the first version used? It returned only
  CCDs whose box contains POS and whose centre lies within about SIZE/2 of
  POS. At the fixture position, SIZE 0.0056 gave 0 rows, 0.1 gave 21, 0.2 gave
  96, 0.3 gave 153, and 0.35 and above all gave 156. Then it answered "Cannot
  connect to database" for hours. Every SIA collection failed in the same way
  from two networks. TAP on the same table kept answering in about 2 s.

The fixture exposure was first found in an SIA response. The Asteroid
Institute recorded that response for their `cutouts` package
(https://github.com/B612-Asteroid-Institute/cutouts, BSD-3). The tests no
longer use that recording, and it has been removed.

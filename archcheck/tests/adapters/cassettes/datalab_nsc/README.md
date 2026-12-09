# datalab_nsc cassettes

The adapter queries the NSC DR2 image table `ivoa_nsc_dr2.siav1` through Data
Lab's TAP service (`https://datalab.noirlab.edu/tap/sync`). Recorded live on
2026-12-09 with the adapter's own `build_query`:

- `tap_fixture_227.525_-27.026.csv`: CCD images starting between 07:48:11 and
  08:08:13 UTC on 2014-04-28 near RA 227.525, Dec -27.026. Nine rows from three
  exposures, including CCD 26 of `c4d_140428_080931_ooi_VR_v1`, the
  integration fixture.
- `tap_bad_column.xml`: the answer to a query naming a column that does not
  exist. TAP replies HTTP 200 with a VOTable whose QUERY_STATUS is ERROR, even
  when CSV was asked for.
- `sia_nsc_dr2_db_error.xml`: recorded from Data Lab's SIA endpoint during its
  outage that afternoon (QUERY_STATUS ERROR, "Cannot connect to database"). It
  stands in for the same failure through TAP, which uses the same error format.

What the live services showed (2026-12-09):

- `date_obs` is the header DATE-OBS (exposure start, UTC; it matched the raw
  file header of the fixture), `mjd_obs` the same instant as an indexed MJD,
  `exptime` seconds. `ra1, dec1 ... ra4, dec4` are the CCD's corners in order.
  MAXREC is honoured.
- Why not SIA (`/sia/nsc_dr2`), which the first version used: it returned only
  CCDs whose box contains POS and whose centre lies within about SIZE/2 of POS
  (at the fixture position SIZE 0.0056 gave 0 rows, 0.1 gave 21, 0.2 gave 96,
  0.3 gave 153, 0.35 and above all 156), and then answered "Cannot connect to
  database" for hours. Every SIA collection failed the same way from two
  networks, while TAP on the same table kept answering in about 2 s.

The fixture exposure was first found in an SIA response recorded by the
Asteroid Institute for their `cutouts` package
(https://github.com/B612-Asteroid-Institute/cutouts, BSD-3). That recording is
no longer used by the tests and has been removed.

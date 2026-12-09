# noirlab_archive cassettes

Recorded live from `https://astroarchive.noirlab.edu/api/adv_search/find/` on
2026-12-09, using the adapter's own `build_query`. The archive is public, so
there was nothing secret to remove:

- `find_fixture_exposure.json`: raw DECam object exposures with mid-time in
  2014-04-27 07:46:32Z to 08:38:13Z near RA 227.525, Dec -27.026. Five rows,
  including the integration fixture `c4d_140428_080931_ori`.
- `find_empty.json`: the same field at 18:00Z (daytime in Chile). The archive
  answers with a header and no rows.
- `find_bad_query.json`: the HTTP 400 body the server returns for a range
  search on `dateobs_min`.

Synthetic, kept on purpose:

- `find_two_exposures.json`: two invented exposures with the geometry that the
  core policy tests in `tests/unit/test_api.py` need. Its shape follows the
  live answers (bare and `file:` keys, `dateobs_min` typed `str` with a `Z`
  suffix). But the pointings are invented.
- `find_schema_changed.json`: a live-shaped answer with fields removed.

What the live archive showed (2026-12-09):

- The answer is a list: `META`, `PARAMETERS` and `HEADER` in the first item,
  then one object per row carrying every field twice, bare and `file:`-prefixed.
- `dateobs_min` equals the raw file's header DATE-OBS (shutter open, TIMESYS
  UTC) and ends in `Z`. `dateobs_center` is the mid-time, `dateobs_max` the end.
  `exposure` is EXPTIME in seconds. Science frames have `obs_type` `object`.
- The archive searches `dateobs_min` as a string. So it refuses a range on it
  with HTTP 400 `BADQUERY`. Ranges on `dateobs_center` and `caldat` work. The
  ends of a range are included.
- Timestamps sent without a time zone are read as Tucson local time (UTC-7).
  For example, a query for 08:00 to 08:20 without `Z` finds nothing. A query
  for 01:00 to 01:20 finds the 08:00 to 08:20 UTC exposures. Always send `Z`.

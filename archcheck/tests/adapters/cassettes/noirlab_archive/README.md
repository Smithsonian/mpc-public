# noirlab_archive cassettes

Recorded live from `https://astroarchive.noirlab.edu/api/adv_search/find/` on
2026-12-09, using the adapter's own `build_query` (public archive, nothing
secret to scrub):

- `find_fixture_exposure.json`: raw DECam object exposures with mid-time in
  2014-04-27 07:46:32Z to 08:38:13Z near RA 227.525, Dec -27.026. Five rows,
  including the integration fixture `c4d_140428_080931_ori`.
- `find_empty.json`: the same field at 18:00Z (daytime in Chile); the archive
  answers with a header and no rows.
- `find_bad_query.json`: the HTTP 400 body the server returns for a range
  search on `dateobs_min`.

Synthetic, kept on purpose:

- `find_two_exposures.json`: two made-up exposures with the geometry the core
  policy tests in `tests/unit/test_api.py` need. Its shape follows the live
  answers (bare and `file:` keys, `dateobs_min` typed `str` with a `Z`
  suffix), but the pointings are invented.
- `find_schema_changed.json`: a live-shaped answer with fields removed.

What the live archive showed (2026-12-09):

- The answer is a list: `META`, `PARAMETERS` and `HEADER` in the first item,
  then one object per row carrying every field twice, bare and `file:`-prefixed.
- `dateobs_min` equals the raw file's header DATE-OBS (shutter open, TIMESYS
  UTC) and ends in `Z`. `dateobs_center` is the mid-time, `dateobs_max` the end.
  `exposure` is EXPTIME in seconds. Science frames have `obs_type` `object`.
- `dateobs_min` is searched as a string, so a range on it is refused with
  HTTP 400 `BADQUERY`. `dateobs_center` and `caldat` ranges work; range ends
  are inclusive.
- Timestamps sent without a zone are read as Tucson local time (UTC-7): a query
  for 08:00 to 08:20 without `Z` finds nothing, and one for 01:00 to 01:20
  finds the 08:00 to 08:20 UTC exposures. Always send `Z`.

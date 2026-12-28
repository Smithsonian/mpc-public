# rubin_dp2 cassettes

DP2 data may only be seen by Rubin data-rights holders. So this folder holds no
DP2 rows, except the few that Rubin itself has published. It holds:

- `rubin_example.psv` and `rubin_example.db.csv`: **real, and published by
  Rubin**. They are the files `tests/data/example.psv` and
  `tests/data/example.db.csv` of https://github.com/lsst-ssp/sarc-guidance
  (commit 7d5a2d4, 2026-12-18), copied without changes. The first is Rubin's
  example of a submission: 18 detections from `dp2.Source`. The second gives
  the values of the same 18 detections in Rubin's own database. They are
  used under the BSD 3-Clause License in `rubin_example.LICENSE`.
- `bad_column_400.xml`: the live HTTP 400 answer (2026-12-09) to a query that
  names a column that does not exist.
- `no_token_401.html`: the live HTTP 401 page for a wrong token.

The tests build the archive's answers from `rubin_example.db.csv`
(`FakeDp2` in `test_rubin_dp2.py`). The column names, types and units are
those of Rubin's public schema, DP2 version 1.1.1
(https://github.com/lsst/sdm_schemas). **Invented**: the visit numbers, the
detector and the exposure time, because the example does not give them. The
answers are written as TABLEDATA. The live service uses BINARY2, which
`tap.py` reads in the same way (see the `rubin_ppdb` cassettes).

Never copy other DP2 rows into this folder.

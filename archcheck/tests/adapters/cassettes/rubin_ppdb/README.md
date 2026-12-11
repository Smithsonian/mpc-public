# rubin_ppdb cassettes

PPDB data may only be seen by Rubin data-rights holders. So this folder holds
no real PPDB rows. It holds:

- `diasource_empty_ids_1_2.xml`: a live answer (2026-12-10) to the adapter's
  own lookup of the IDs `LSST-AP-DS-1` and `LSST-AP-DS-2`, which do not exist.
  It has no rows. It shows the real column definitions and the BINARY2
  encoding that the service always uses.
- `bad_column.xml`: the live HTTP 400 answer to a query that names a column
  that does not exist.
- `wrong_token_401.html`: the live HTTP 401 page for a wrong token.
- `diasource_synthetic_three.xml`: **synthetic**. The column definitions are
  copied from the empty answer above. The three detections are invented
  (visit 2099010100001, IDs 9099010100001000001 to ...003, near RA 180,
  Dec -30) and written as TABLEDATA. `exposureTime` is empty, as in every
  live row we saw. The third detection is withdrawn. The offline tests use it
  to check how rows are read and how the core decides.

Real rows are kept outside the repository, in
`~/.config/archcheck/private-cassettes/rubin_ppdb/`, next to the token:
`diasource_5_real.xml` (5 detections that the MPC accepted, looked up by the
adapter on 2026-12-10) and `diasource_5_real_ids.txt` (their `obsSubID`s).
The test `test_private_cassette_parses` reads them and is skipped where they
are absent. To record them again, run the adapter's own lookup with a token
and save the answer there; never copy them into this folder.

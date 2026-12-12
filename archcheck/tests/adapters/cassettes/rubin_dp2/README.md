# rubin_dp2 cassettes

DP2 data may only be seen by Rubin data-rights holders. So this folder holds no
real DP2 rows. It holds:

- `visitdetector_empty_10.0_80.0.xml`: a live answer (2026-12-09) to the
  adapter's own query at RA 10, Dec +80. Rubin cannot observe there, so the
  answer has no rows. It shows the real column definitions and the BINARY2
  encoding that the service always uses for these tables.
- `bad_column_400.xml`: the live HTTP 400 answer to a query that names a
  column that does not exist.
- `no_token_401.html`: the live HTTP 401 page for a wrong token.
- `visitdetector_synthetic_two_detectors.xml`: **synthetic**. The column
  definitions are copied from the empty answer above. The two rows are
  invented (visit 2099010100001, detectors 10 and 11, near RA 180, Dec -30)
  and written as TABLEDATA. The offline tests use it to check how rows are
  read and how the core decides.

Real rows are kept outside the repository, in
`~/.config/archcheck/private-cassettes/rubin_dp2/`, next to the token. The test
`test_private_cassette_parses` reads them and is skipped where they are absent.
To record them again, run the adapter's own query with a token and save the
answer there; never copy them into this folder.

# Submission samples

- `mpc_goodsubmit.psv`, `mpc_goodsubmit.xml`: the MPC's public ADES examples,
  downloaded on 2026-12-09 from
  `https://data.minorplanetcenter.net/media/ades/goodsubmit.psv.txt` and
  `.../goodsubmit.xml.txt`, unchanged. They are ADES version 2017 and use
  made-up positions (one at the pole); they test the reader, not the archives.

The DECam and CFHT cases in `tests/unit/test_submissions.py` are built
in the test from the integration fixtures, so the times and positions are real.

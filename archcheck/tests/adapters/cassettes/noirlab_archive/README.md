# noirlab_archive cassettes

**These are synthetic, not live recordings.** The sandbox that wrote the first
version of this adapter could not reach `astroarchive.noirlab.edu`. Their shape
(a list whose first item holds `META`, `PARAMETERS` and `HEADER`, then one object
per row with `file:`-prefixed keys) is copied from the recorded payload in
astroquery's NOIRLab tests (`astroquery/noirlab/tests/expected.py`). The exposure
IDs follow real DECam naming but the pointings are made up.

Replace them by recording the live service once (see `../../../HANDOFF.md`,
"Next steps"), and check that `dateobs_min` really is the exposure start.

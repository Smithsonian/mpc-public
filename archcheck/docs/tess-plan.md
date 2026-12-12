# TESS research and implementation plan

**MPC observatory code C57 · 12 December 2026**

The aim is to check an ordinary observation in one archived TESS full-frame image (FFI). The first question is whether the reported time and position match that image. The second is whether the pixels support a point source there. Neither answer alone establishes the object's identity. Exclude trails and measurements made by stacking several FFIs.

## 1. Establish which archive can answer each question

The [research note](tess-research.md) gives the source survey, links, working time conversion, measured offsets and sample images. MAST holds the calibrated images. We found no public catalogue with documented completeness for this test. Use catalogue matches for corroboration only. Ask the LINEAR-TESS and TESS Asteroid Database teams about measured positions, file identifiers and data releases.

## 2. Check time and detector coverage

Develop `archcheck/tess-part-a` against the current Rubin branch. Keep the C57 registry entry in testing. Use only published positions in the live experiments, because a TESScut search sends a sky position to MAST.

1. Search the TESScut detector list, MIT observing intervals and public MAST file index. Include nearby start times across hour, day and year boundaries. Allow a direct file lookup for a known release.
2. Recover the UTC spacecraft midpoint from the science extension. Store the path, release, detector, processing version, quality, native clock and cadence identifier where available.
3. Use that image's distorted sky mapping and its science pixels. Check the observer's geocentric position separately against JPL Horizons when ADES supplies the vector.
4. Replay known positive, missing and corrupted responses offline. Verify a real midnight crossing for Juno and the conflicting Sector 1 time for Paolicchi. Compare the same reports alone, in a batch and in reverse order.

A matching midpoint and footprint can confirm Part A. An index miss, a conflicting release, failed projection or archive error must stay unresolved. Before operational use, measure the miss rate across all four cameras, cadence regimes, releases, chip edges and observing gaps.

## 3. Measure a point source in one image

Develop `archcheck/tess-point-sources` separately on top of Part A. Read a small science cutout and its uncertainty pixels from the exact file. Evaluate the local TESS pixel response function (PRF) at the reported position and search nearby for a centroid. Retain both flux estimates, uncertainties, offsets, residuals, quality flags and calibration files. Return measurements for human review without a pass or rejection threshold.

Validate with predicted Metis and Juno positions and with published C57 reports. Include displaced positions and blank sky. Where possible, inspect nearby individual frames for stationary stars. A bright coincident source is a useful clue, but a fixed star can produce one too.

## 4. Decide when the evidence is reliable

Use a separate held-out sample and injected point sources to estimate missed detections, false associations and astrometric bias by brightness, crowding, detector position and image quality. Keep a record of archive failures separately from usable images with no clear signal. Have MPC staff inspect disagreements and decide the time convention, required submission fields, tolerances and acceptable error rates before any use in adjudication.

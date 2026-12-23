# Try the C57 archive check

Only use this trial with single, untrailed TESS full-frame images (FFIs).
The caller must identify eligible reports. The four input fields do not
indicate a trail or stack. The installed registry leaves C57 in testing.
Run from `archcheck/` after `uv sync --all-groups --locked`.

## Search by time and sky position

This example uses a public prediction for Juno. TESScut receives the
sky position and search radius. Keep unpublished positions out of the
live search until the MPC approves that disclosure. The private registry
copy below enables only the TESS trial for this Python process.

```python
from archcheck import Checker
from archcheck.registry import Registry, load_registry
from archcheck.footprint import image_pixel

registry = load_registry()
(entry,) = (s for s in registry.source if s.adapter == "mast_tess")
trial = Registry(
    registry_version=registry.registry_version + "-C57-trial",
    source=(entry.model_copy(update={"status": "active"}),),
)
checker = Checker(registry=trial)
result = checker.check_observation(
    "C57", "2023-11-26T00:00:07.326Z", 162.597211171, 0.249182324
)
print(result.decision, result.reason, result.attempts)
if result.match:
    exposure = result.match.exposure
    print(exposure.exposure_id, exposure.extra["data_rel"], exposure.extra["dquality"])
    print(result.match.mid_utc, result.match.offset_from_mid_s)
    print(image_pixel(exposure.footprint, result.ra_deg, result.dec_deg))
```

The reference run found FFI 884322 on camera 4, CCD 2. Its midpoint
agreed within a millisecond. A match records the best available evidence
even when the decision is UNVERIFIED. Check the decision explicitly.
A PASS covers time and sky position only. The configured 10 arcsec edge
margin applies, so inspect the signed distance before reading pixels.

The search intersects the TESScut detector list with the days in the MIT
observing schedule. It lists public MAST bucket keys for each candidate
detector and hour and reads 23,040 bytes per candidate at MAST. A minute
of padding accommodates the filename clock. The science header supplies
the time and footprint. The example took 13 HTTP requests. This is a
small-scale trial. The indexes can lag or miss a detector or release.
A non-match gives UNVERIFIED / INCONCLUSIVE. An archive failure gives
UNVERIFIED with its own reason. The only rejections are positively
identified wrong times: an image start or end, TT or TAI given as UTC
inside the image, or a superseded release (README.md rule 17).

## Inspect an identified product

With a known basename, this operation sends only a file request to MAST.
Use the original directory only when the source release is known. Some
filenames also changed during reprocessing. Read the expected path from
the submission or archive record.

```python
from archcheck.adapters.mast_tess import MastTessAdapter
from archcheck.timing import exposure_times_many

adapter = MastTessAdapter()
name = "tess2018223055942-s0001-1-1-0120-s_ffic.fits"
images = [adapter.read_ffi(name, original=old) for old in (True, False)]
for image, times in zip(images, exposure_times_many(images), strict=True):
    print(image.exposure_id, image.extra["data_rel"], times.mid_utc)
```

Release 1 gives 06:14:42.148 UTC and release 42 gives 06:14:40.170 UTC.
The published report gives 06:14:42.147 UTC. Investigate a difference like
this before changing time tolerances.

## Check a spacecraft position separately

This optional comparison sends the epoch and spacecraft query to JPL
Horizons. The reported coordinates stay local. It accepts geocentric
ICRF kilometres only. The result is a distance, without a verdict.

```python
from archcheck.tess_state import compare_tess_position

state = compare_tess_position(
    "2018-08-11T06:14:42.147Z",
    sys="ICRF_KM",
    ctr=399,
    pos1=121472.600,
    pos2=207815.323,
    pos3=109516.158,
)
print(state.residual_km * 1000)  # about 1.34 metres with a numeric JD
```

The [study](tess-research.md) used a calendar timestamp for the same
query. Rounding in the numeric Julian date changes the last centimetres.
The [validation plan](tess-plan.md) lists what remains before deployment.

## Measure a single point source

The optional `archcheck.imaging` module takes a calibrated basename or
an Exposure returned by Part A. It never changes a Checker result.
The direct file operation uses the position locally. One example is
the noon image of Metis in the research note.

```python
from archcheck.imaging import measure_ffi

measurement = measure_ffi(
    "tess2023297115829-s0071-3-4-0266-s_ffic.fits",
    96.225615610,
    23.528260973,
)
print(measurement.model_dump_json(indent=2))
```

To follow a Part A search using the same release, pass the matched
Exposure. The code reads the header again to check the path, release,
pipeline version and science checksum. It cannot verify a whole-file
checksum using just a small cutout.

```python
from archcheck import Decision
from archcheck.imaging import measure_ffi

if result.decision == Decision.PASS and result.match:
    m = measure_ffi(result.match.exposure, result.ra_deg, result.dec_deg)
    print(m.offset_arcsec, m.fit.forced_flux, m.fit.reduced_chi2, m.dquality)
```

The code reads seven rows from the science image and the corresponding
uncertainties, then keeps a 7 × 7 stamp. It interpolates up to four
MAST pixel response functions (PRFs) at this detector location. The
initial research experiment used unweighted fits. This implementation
weights the fit by the inverse variance of each pixel and includes a
sloping background. photutils interpolates the PRF between its
1/9-pixel samples. The forced flux is fitted exactly at the reported
position. The free fit tries positions up to one pixel either side along
each axis, on a grid of 1/4 pixel, then astropy fits the position
continuously from the best of them. The flux and its error are the exact
weighted least-squares values at the fitted position.

| Target | Release | Fitted offset | Fitted flux (electrons/s) | Reduced chi-square |
| --- | ---: | ---: | ---: | ---: |
| Metis, predicted | 100 | 1.15″ | 25,568 | 1,017 |
| Juno, predicted | 102 | 0.13″ | 28,551 | 269 |
| Paolicchi, reported position on a reprocessed image | 42 | 1.62″ | 131 | 289 |

The Metis row was measured with the current fit. The Juno and Paolicchi
rows were measured with the earlier fit on the 1/9-pixel grid.

**Inspect residuals, DQUALITY and fit flags before using a measurement.**
The table shows why a close fit alone is insufficient. The formal errors
assume an exact PRF and independent pixel errors. The reduced chi-square
values are much larger than one. Blending, background structure and
errors in the source model can dominate. The fitted signal-to-noise
ratio cannot be used as a detection probability. An empty flags list
only means the fit was positive and away from the grid boundary.
A stationary star can explain a peak at a predicted asteroid position.

An unusable pixel, invalid uncertainty, incomplete stamp or failed
archive request raises an exception. Leave the signal unresolved.
Do not convert a failure into a non-detection. No stacking, trail fit,
stationary-source subtraction or automatic source decision is included.

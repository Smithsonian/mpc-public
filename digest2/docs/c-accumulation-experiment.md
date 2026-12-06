# Paired accumulation on the existing C search

This opt-in experiment leaves the original C trial-orbit construction, distance
limits, stability cuts, endpoint synthesis, solar/site geometry, photometry,
astrometric-offset stencil, random sequence, bin tags and recursion decisions
unchanged. The existing Raw and NoID outputs remain available. No experimental
weight participates in a stopping decision or replaces an operational score.
Only the NEO class is requested, matching the NEO-only comparison configuration.

## Why trial frequencies are not weights

`dRange` recursively bisects distance. `aRange` selects a random point in the
middle third of each angle interval, then recursively subdivides intervals which
find new bins, remain wide, or are young. Consequently the number of probes in a
bin depends on the search history. Multiplying each trial by population density
would count this adaptive effort as physical probability.

Every terminal distance interval is instead assigned its full linear width;
every terminal angle interval gets its angle width. Their rectangles cover the
searched domain without overlap. Internal probes and the two boundary distances
still steer the original search and bin union, but have zero quadrature area.
The terminal interior points give a nonuniform Riemann quadrature; because they
are jittered in the middle third, this is NOT an unbiased Monte Carlo estimate.
The search refines to find bins, not to control integral error. Convergence is
not guaranteed at its existing stopping criteria.

## Two contribution rules on the same trials

1. **Range-weighted stored kernel:** integrate the original stored SS cell value
   under `d rho0 d rho1`, with no unscaling. This isolates unique-bin counting
   versus range-area accumulation, but retains a heuristic population kernel;
   it is not a Bayesian posterior.
2. **Element-density finite-endpoint integral:** undo `muk.c`'s square-root
   pseudo-volume scaling, divide recovered counts by `dq de di[radians] dH`,
   and apply the finite-endpoint change of variables below. NEO and other are
   separated by `q<1.3`, an exact q-bin boundary. Each rule returns All/Raw and
   Unk/NoID, without fitting any threshold.

The original low/high H-bin clamping is preserved. Its tails are not a
normalizable population model. These scores must not be described as calibrated
posterior probabilities. Both use the same original offset hypotheses with equal
discrete weight (one or nine); this does not add a Gaussian astrometric likelihood.

## Measure for the actual finite-chord construction

At two fixed observer positions and times, the C solver constructs

```
r0 = R0 + rho0 u0
v  = (R1 + rho1 u1 - r0) / dt
```

This is a finite endpoint chord, not instantaneous angular-velocity ranging.
The Cartesian volume element in endpoint solid-angle coordinates is

```
d^3r0 d^3v = rho0^2 rho1^2 / dt^3
             * dOmega_sky0 dOmega_sky1 d(rho0) d(rho1).
```

For Keplerian `(q,e,i,Omega_node,omega_peri,M)` at that state,

```
|d(elements)/d(r0,v)| = 2(1-e)/(K^3 sqrt(a) e |sin(i)|).
```

The solver samples angle `alpha`, with `b=|r0-R1|` and its existing `tz`:

```
rho1 = b sin(alpha) / sin(alpha+tz)
|d(rho1)/d(alpha)| = |b sin(tz) / sin(alpha+tz)^2|.
```

Thus each density contribution is proportional to

```
population_density * rho0^2 rho1^2 * (1-e)/(sqrt(a) e |sin(i)|)
                   * |d(rho1)/d(alpha)| * Delta_rho0 * Delta_alpha.
```

Tracklet-common constants `2/(K^3 dt^3)` and the uniform orbital-angle factor
`(2*pi)^-3` cancel in each class ratio. They are omitted from reported evidence,
which is therefore relative, not an absolute likelihood across tracklets.
Using `rho0^4` would be the instantaneous approximation and is not used here.
The independent test differentiates the complete six-dimensional endpoint-to-
orbital-element map numerically, including all angular variables, to verify this
chain rather than simply comparing the formula with itself.

## Run and inspect

Rebuild the extension after changing C headers/source. For example:

```bash
python -m digest2.c_accumulation \
  --input /absolute/path/discovery_labeled.obs \
  --baseline /absolute/path/digest2_noid_scores.csv \
  --model /absolute/path/digest2.model.csv \
  --obscodes /absolute/path/digest2.obscodes \
  --config /absolute/path/MPC.lf.config \
  --workers 4 --verify-passive \
  --output /absolute/path/c_accumulation.csv
```

`--verify-passive` scores each input three ways: normal C, passive observer, and
active accumulation. It checks exact equality of the original floating-point
scores and a 64-bit fingerprint of the distance/angle/offset traversal in passive
and weighted modes. The runner also compares rounded original Raw/NoID with the
saved CLI baseline for every valid tracklet. Output mismatches are failures,
not silently ignored rows. All model caches are private temporary copies.

For a small trace, add `--limit 2 --trace-dir /absolute/path/new_trace_directory`
and use a fresh output filename. The trace has angle rows and distance rows joined
by `column`. Angle rows record terminal angle contributions; distance rows record
whether that column is terminal and its final integrated contributions. Sum the
eight contribution columns in distance rows to reconstruct the returned evidence.
The `new_tag` field is the angle's legacy per-distance tag event, not a population
weight. Traces can be large; never enable them on the entire catalog.

No-support weights remain missing scores. The C engine's legacy fallback to NEO
100 is returned separately, never presented as a computed density integral.
Signed second ranges, coordinate singularities, non-finite arithmetic, interval
coverage and all rejections are exposed for diagnosis. No arbitrary singularity
floor or population smoothing is introduced. Truth labels are joined after
inference, not passed to C.

## Evaluation limits

Compare the original and alternative scores on the same supported tracklets, and
separately report the full cohort with a stated label-blind fallback. Use the same
NEO-recovery target when comparing non-NEO rejection; equal numerical thresholds
are inappropriate. Equal total recovery need not preserve the same individual
NEOs. Rare NEO tails and changes with sampling/roundoff need special attention.

The currently available later-object cohort has already been examined during
previous experiments; it is a useful diagnostic, not a new untouched final test
set. Keep repeated object identities grouped and obtain fresh validation before
accepting an operational scoring or threshold change.

## All-probe quadrature and the native parser

The second quadrature uses **every existing trial**, including internal probes.
Angle probes are consumed in sorted order without changing their evaluation or
random-number order. Their second endpoint distances define positive cell widths
at adjacent-range midpoints, with constant continuation to the two admissible
range bounds. This is equivalent to piecewise-linear/trapezoidal integration in
`rho1`. All existing first-distance probes, including the two endpoints, are
integrated similarly in sorted `rho0` order. No new orbit is generated.

This produces eight additional `voronoi_*` evidence values, with the same two
population interpretations and All/Unk variants. Because this quadrature already
integrates in physical `rho1`, its density integrand uses

```
population_density * rho0^2 rho1^2 * (1-e)/(sqrt(a) e |sin(i)|).
```

The angle-to-range derivative MUST NOT be applied a second time. Terminal
quadrature remains available as a diagnostic; its earlier internal-point
zero-weight statement does not apply to all-probe quadrature. Both are positive
spacing-based rules, not importance sampling by raw trial frequency.

The authoritative benchmark uses the **native C CLI**, to retain its exact
MPC80 date/angle parsing. The Python input path differed enough on two of 35,743
objects to change a displayed legacy score. The full native run instead matches
every original output line (worker completion order can vary).

Build the native executable in an isolated location, then opt in explicitly:

```bash
./digest2-experimental --density-output /absolute/path/new_sidecar.csv \
  /absolute/path/discovery_labeled.obs \
  -c /absolute/path/MPC.lf.config -m /absolute/path/digest2.model -u 4
```

The sidecar refuses to overwrite an existing file and requires a NEO-only
configuration. Without an output request, ordinary output and scoring remain unchanged.
The compatibility environment variable `DIGEST2_ACCUMULATION_OUTPUT` also works;
an explicit `--density-output` filename takes precedence. The sidecar includes the original unrounded scores, traversal
fingerprint/counters, eight terminal and eight all-probe evidence values, and
partition/numerical diagnostics. Convert a finite positive evidence pair to a
score with `100 * neo/(neo+other)`. Treat any numerical warning or zero-support
pair as missing experimental evidence, not as a probability of one.

Trace rows `rho1_segment` describe the all-probe column integration;
`rho0_segment` rows contain the final all-probe contributions. Sum the eight
contribution fields in `rho0_segment` rows to reconstruct `voronoi_evidence`.
The original `distance` trace rows reconstruct terminal evidence separately.

## Results of the first paired native run (2026-12-05)

All 35,755 inputs were processed; the same 12 singletons lack original scores.
There are 24,630 NEO and 11,113 non-NEO scored tracklets. The original CLI output
is identical by object, and the terminal/all-probe runs have exactly equal
fingerprints, trial counts and original unrounded scores on all 35,743 objects.
They visited 2,364,762,147 angle probes and 79,055,417 first-distance probes.
The all-probe run took 68.47 seconds on four of ten CPUs.

With full-sample thresholds chosen retrospectively to retain 24,601 NEOs:

| Method | Score threshold | NEO selected | Non-NEO selected |
| --- | ---: | ---: | ---: |
| Original NoID | 65 | 24,601 | 10,807 |
| All-probe stored-kernel NoID | 62.343500586455306 | 24,601 | 10,502 |
| All-probe element-density NoID | 1.530700184351806 | 24,601 | 9,293 |

These full-cohort numbers use the original score, without looking at the label,
for 1,717 no-support cases and one numerically flagged object. All no-support
cases happen to be NEOs with original Raw=NoID=100. Among them, 1,528 have no
accepted orbit in the original search; the others have no supported population
at its accepted nodes. Unsupported cases and original fallbacks must stay visible
in completeness accounting. The flagged object is 00EfB2s; its native traversal
contains non-finite/ill-conditioned angle-to-range operations. No singularity
floor or silent clipping is used. It retains its original score in evaluation.

The terminal rule lacked support on another 2,231 NEOs which all-probe quadrature
can score. Its matched-recovery density result rejects 1,834 non-NEOs, versus
1,820 for all-probe quadrature. Their similarity is useful but is not a certified
integration error bound; both reuse a bin-discovery sampler.

The all-probe density rule exchanges 23 NoID-retained NEOs for 23 NoID-missed
NEOs. It therefore preserves the total count, not the same individual objects.
With thresholds fitted before 2024 and frozen for later unseen catalog identities,
original NoID misses 5/8,580 NEOs and rejects 70/2,687 non-NEOs; stored-kernel
weighting misses 23 and rejects 273; density weighting misses 19 and rejects 697.
This later cohort has been inspected before and is not an untouched final test.

The controlled conclusion is limited: correct range-area accounting alone gives
a modest retrospective gain in the very-high-recall tail; element-density
weighting gives a larger gain over NoID. Neither establishes equal future NEO
retention. There is no operational score/threshold replacement in this change.

## Optional calculated score output

`--density-output FILE.csv` writes the existing evidence/diagnostic fields plus
`density_raw`, `density_raw_status`, `density_noid`, and `density_noid_status`.
Raw uses all-probe element-density All evidence; NoID uses Unk. A finite positive
pair with no numerical failure yields `100*neo/(neo+other)` and status `ok`.
A score is blank when its status is `no_support`, `numerical_failure`, or
`invalid_evidence`. The CLI does not silently substitute an original score.
Original scores are present separately in `legacy_raw` and `legacy_noid` and
remain the only scores in ordinary stdout. Existing CSV files are not overwritten.
The current integration path requires a NEO-only configuration.

## Orbit-class scope

Both calculated density scores are NEO-versus-non-NEO scores, using q<1.3 AU.
No density integration for the other configured classes is implemented or validated.
The optional density output rejects multi-class configurations. Without an output
request, all configured classes retain ordinary original scoring. See
[OPERATIONS.md](../OPERATIONS.md) for separate-run examples and CSV interpretation.

## Compact NoID-only CSV

`--density-noid-output FILE.csv` provides `trksub,density_noid` only. It shares
the exact score formula and validity checks of the detailed output. Leading and
trailing designation padding is stripped. Missing or flagged evidence is `NA`,
not zero; recognized unscored tracklets also receive `NA`. A valid zero is `0`.
The option requires the same NEO-only configuration, refuses overwrite, and can
be combined with `--density-output` using distinct filenames. Normal stdout is
unchanged. See [OPERATIONS.md](../OPERATIONS.md) for examples and selection policy.

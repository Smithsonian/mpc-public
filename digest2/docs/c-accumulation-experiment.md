# Optional NEO element-density integration

This research score retains digest2's trial generation, domain, astrometric
stencil, population, recursion decisions and ordinary Raw/NoID outputs. The
optional CSVs evaluate one additional accumulation rule on the existing trials.
It supports NEO versus non-NEO only (q<1.3 AU); other requested classes are
rejected when density output is enabled. See [OPERATIONS.md](../OPERATIONS.md)
for explicit CLI commands and missing-value handling.

## One integration rule

Raw uses the All population and NoID uses Unk. Recover counts by undoing the
model's square-root pseudo-volume scaling, then divide by the q/e/i/H cell
volume, with inclination in radians. Integrate the resulting density in physical
endpoint ranges using positive adjacent-probe widths. Every existing range probe
is used; endpoint values continue constantly to the admissible bounds. This is
piecewise-linear/trapezoidal quadrature with no additional orbit solutions.
The earlier stored-kernel and terminal-rectangle controls have been removed.

The actual finite-chord construction is

```
r0 = R0 + rho0*u0
v  = (R1 + rho1*u1 - r0) / dt
```

Its Cartesian measure is

```
d^3r0 d^3v = rho0^2 rho1^2 / dt^3
             * dOmega0 dOmega1 d(rho0) d(rho1)
```

The relative inverse Keplerian element Jacobian is

```
|d(q,e,i,Omega,omega,M)/d(r0,v)|
    = 2(1-e)/(K^3 sqrt(a) e |sin(i)|)
```

Consequently, a contribution is proportional to

```
f(q,e,i,H) * rho0^2 rho1^2 * (1-e)/(sqrt(a) e |sin(i)|)
          * d(rho0) d(rho1)
```

Tracklet-common constants cancel in the NEO/other ratio. A uniform orbital-angle
prior is assumed. The finite-endpoint construction, rather than an instantaneous
rho^4 approximation, determines the measure. Because the quadrature already
integrates physical rho1, the angle-to-range derivative must not be multiplied
again. The independent six-dimensional finite-difference test checks this map.

Scores use `100*NEO_evidence/(NEO_evidence+other_evidence)`. The CLI and private
Python diagnostic binding share the same C validity function. Numerical warnings,
non-finite or negative evidence and zero support yield a missing result, not a
probability of one. No fallback is applied inside the scorer.

## Developer verification

The supported user interface in this PR is the native CLI. `Digest2.classify_*`
continues to report original class scores. Its private `_extension` diagnostic
API is used for testing; it is not a new supported high-level density API.
The research runner is `tools/c_accumulation.py`, outside the installed package.
Its baseline format and commands are documented in [tools/README.md](../tools/README.md).
The Python and native MPC80 parsers can differ at floating-point precision, so
native parsing is authoritative for the recorded comparisons.

An explicitly requested developer trace contains `rho1_segment` and
`rho0_segment` rows and four evidence columns (All NEO, All other, Unk NEO,
Unk other). Sum the `rho0_segment` contributions to reconstruct the integral.
Traversal fingerprints and counters check that enabling integration does not
alter the search; partition widths are diagnostics, not error bounds. Traces
are not requested by either CLI output option and should be used only on small
samples. No unused integration variants run in the background.

## Limits and scientific interpretation

The retained stopping criterion discovers bins; it does not guarantee integral
convergence. Equal discrete offsets do not add Gaussian uncertainty integration.
The legacy H-bin clamping is preserved and its tails are not a normalizable
population model. Singularities near circular or planar coordinates require
additional robustness study. These are uncalibrated research scores.

The reported non-NEO reduction uses fitted thresholds and explicit original-score
fallbacks. It includes NEO losses and does not establish a safe operational
threshold. The exact counts, selection bias, missing-score fraction, and the two
distinct temporal comparisons are in [the results note](c-integration-results.md).

The implementation was motivated in part by Singh et al., *A Bayesian Approach
to Prioritizing* ([public preprint](https://arxiv.org/abs/2611.34790)). It uses
digest2's finite-endpoint adaptive search, not PNEO's separate numerical grid.

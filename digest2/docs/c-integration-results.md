# Density score: descriptive results and limitations

These are retrospective research comparisons, not evidence that a replacement
NEOCP threshold is ready for operations. The two comparisons below use different
cohorts and fitted operating points. Neither is an untouched final test.

## Data and selection

A local PostgreSQL archive (`neocp_prev_des`, `neocp_obs_archive`) supplied
129,963 observation records in 35,755 discovery tracklets. Among tracklets
carrying a discovery marker, the earliest received per designation was chosen;
all observations in that tracklet were retained. Only eligible, resolved
provisional asteroid identities with valid exports were included. Comets,
ambiguous identities, unresolved objects and invalid exports were excluded.
Aliases were resolved using an identification map and a frozen MPCORB snapshot.
Truth is NEO iff q=a(1-e)<1.3 AU; H is not used for labeling.

Twelve single-observation tracklets (five NEO, seven non-NEO) were not scored.
The scored cohort contains 24,630 NEO and 11,113 non-NEO tracklets. Archive
arrival dates span March 2019-June 2026; several imported observations are older.
Repeated tracklets can refer to the same catalog object. This is a resolved,
NEOCP-preselected archive, not an incoming survey sample. Lost or unresolved
NEOCP objects are absent, so their completeness and contamination are unknown.

The input observations and identification map are not released with this PR.
The selection/labeling and evaluation scripts are in `tools/`; they make the
procedure inspectable but do not make the private data independently available.
Population/catalog snapshots are not contemporaneous with every observation.
A public benchmark and independent later validation are still required.

## Missing evidence and the evaluation policy

The new scorer has no supported density result for 1,717/24,630 scored NEOs
(6.97%). Of these, 1,528 have no accepted orbit in the existing search; 189 have
accepted trials but no population support. All have original Raw=NoID=100.
One additional non-NEO has a numerical warning. The CLI writes missing scores
(blank plus status in the detailed CSV, `NA` in the compact CSV).

**Every comparison below retains those 1,718 cases using their own original
score, without consulting the label.** This is an evaluation policy, not a
computed density probability. Reported completeness includes those fallbacks;
it is not completeness of the supported density scorer alone. Discarding `NA`
would lose nearly 7% of the scored NEO sample before applying any cutoff.

## Full scored cohort: equal total NEO recovery

Thresholds were fitted on the full sample to retain 24,601/24,630 NEOs (99.882%).

| Method | Cutoff (>=) | NEO retained | Non-NEO retained |
| --- | ---: | ---: | ---: |
| Original rounded NoID | 65 | 24,601 | 10,807 |
| Density NoID | 1.530700184351806 | 24,601 | 9,293 |

This selects 1,514 fewer non-NEOs, a **14.0% relative reduction** in the selected
non-NEO count. It exchanges 23 originally retained NEOs for 23 different NEOs.
Equal counts therefore do not preserve the same individual NEOs. This comparison
credits recoveries below the original gate and is separate from the next one.
Earlier stored-kernel and terminal-quadrature controls are historical; they are
not included in the proposed implementation.

## Original rounded NoID >65 candidates only

The fixed input gate contains 24,593 NEOs and 10,720 non-NEOs. No recovery outside
it is credited. At a retrospective target of at least 99.9% NEO retention:

| Method | Cutoff (>=) | NEO lost | Non-NEO rejected |
| --- | ---: | ---: | ---: |
| Original NoID, native precision | 68.27964132 | 24 | 377 (3.52%) |
| Original Raw, native precision | 55.55400128 | 24 | 1,382 (12.89%) |
| Density NoID | 1.55344973 | 24 | 1,692 (15.78%) |
| Density Raw | 1.51750446 | 24 | 2,018 (18.82%) |

The density NoID row retains 24,569 NEOs and 9,028 non-NEOs. Its 15.78% rejection
of candidate non-NEOs costs **24 NEOs retained by the original admission gate**.
The percentage is different from the full-cohort 14.0% result above. Original
Raw already provides substantial discrimination and is included as a comparator.
Rounded original NoID >=68 instead loses 15 NEOs and rejects 241 non-NEOs;
rounding prevents an exact retention match at that point.

The displayed cutoffs are abbreviated. They are descriptive fitted values, not
recommended operational cuts. In particular, applying 65 to the new density
score would discard many NEOs because its numerical scale differs.

## Later-object diagnostics: additional NEO losses

For the candidate-only analysis, thresholds were fitted before 2024 at a 99.9%
NEO-retention target. Later candidates exclude catalog identities seen anywhere
in the earlier scored cohort, including below the gate. The later pool contains
8,570 NEO and 2,595 non-NEO tracklets:

| Method | NEO lost | NEO retention | Non-NEO rejected |
| --- | ---: | ---: | ---: |
| Original NoID, native precision | 8 | 99.9067% | 131 |
| Density NoID | 12 | 99.8600% | 533 |
| Original Raw, native precision | 10 | 99.8833% | 444 |
| Density Raw | 11 | 99.8716% | 547 |

A separate earlier full-cohort diagnostic used rounded original NoID >=65 as
its reference and fitted density cutoffs to the earlier-data completeness.
Its later pool contains 8,580 NEO and 2,687 non-NEO tracklets: original NoID loses
5 NEOs and rejects 70 non-NEOs; density NoID loses 19 and rejects 697. Those
**5/19 and 8/12 figures concern different gates and fitted comparison policies**;
they do not describe the same threshold applied to the same objects.

Both diagnostics show additional NEO losses. Neither establishes equal future
NEO retention. These later data have already been inspected during development
and are not an untouched holdout. A fresh evaluation must freeze population,
software, fallback policy and threshold before inspecting outcomes.

## Numerical scope and validation

Only the all-probe physical-range element-density integral is implemented.
It reuses the legacy adaptive trials and equal discrete astrometric offsets.
The search refines to find bins, not to bound quadrature error. The scores are
not calibrated probabilities; H clamping, model incompleteness, coordinate
singularities and astrometric/photometric assumptions remain limitations.

Pinned public synthetic scores, an independent six-dimensional Jacobian test,
conservative traversal checks, native/private-Python consistency and CLI
regressions check software correctness. They do not prove numerical convergence
or stability near a classification cutoff. Relative score changes far below a
cutoff are not evidence of classification failure, but near-cutoff perturbation
and refinement studies are still needed. No smoothing, singularity floor,
missing-score override or new operational selection policy is added here.

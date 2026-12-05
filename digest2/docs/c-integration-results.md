# C density integration: paired discovery-tracklet comparison

Analysis date: 2026-12-05. See `c-accumulation-experiment.md` for the mathematical measure and native CLI usage.

## Scope

Original digest2 tags each reached q/e/i/H cell and counts its stored contribution once. This change adds two positive spacing-weighted integrations on the same existing C trial solutions: (1) integration of the stored population kernel as a control, and (2) integration of element-space population density with the finite-endpoint coordinate measure. All-probe quadrature is the main reported result. Raw uses All population, NoID uses Unk. These are not two different orbit searches. No H smoothing, population replacement, astrometric likelihood change or operational threshold change is included.

## Data

The local PostgreSQL `mydb` archive tables `neocp_prev_des` and `neocp_obs_archive` supplied discovery tracklets. Among tracklets containing an MPC80 discovery marker in column 13, select the earliest received per original designation using the minimum archive arrival timestamp across that tracklet, then retain every observation in it. Provisional asteroid designations only; exclude comet forms, parenthesized numbered designations, ambiguous/reused identities and unresolved or invalid records. Identifications resolve aliases to principal MPCORB orbits. Truth is NEO iff q=a*(1-e)<1.3 AU, independently checked against the catalog and identification map. H is irrelevant to truth labeling.

The export contains 129,963 observation records in 35,755 tracklets (24,635 NEO; 11,120 non-NEO), representing 32,847 distinct catalog identities. Twelve single-observation tracklets are unscored. The scored cohort is 35,743 tracklets: 24,630 NEO and 11,113 non-NEO. Archive arrival dates span March 2019-June 2026; several imported observations are older. This is a resolved historical NEOCP sample, not an unbiased incoming survey population.

## Matched-recovery historical result

Full scored cohort, thresholds fitted retrospectively to retain 24,601/24,630 NEOs:

| Method (NoID) | Threshold | NEO selected | Non-NEO selected |
| --- | ---: | ---: | ---: |
| Original rounded | 65 | 24,601 | 10,807 |
| Stored-kernel integration | 62.343500586455306 | 24,601 | 10,502 |
| Element-density integration | 1.530700184351806 | 24,601 | 9,293 |

Density integration selects 1,514 fewer non-NEOs: 14.0% fewer than the original selected non-NEO count. This is a relative reduction, not a 14-percentage-point recovery improvement. It exchanges 23 retained NEOs for 23 different NEOs. It must not be used to claim preservation of every originally retained NEO.

## Candidate-only comparison

The operational analysis admits only tracklets with original rounded NoID >65: 24,593 NEOs and 10,720 non-NEOs. No recovery below that original gate is credited. At a retrospective target of at least 99.9% retention, continuous original and new scores each lose 24 NEOs:

| Method | Cutoff | NEO lost | Non-NEO rejected |
| --- | ---: | ---: | ---: |
| Original NoID, native precision | 68.27964132 | 24 | 377 (3.52%) |
| Original Raw, native precision | 55.55400128 | 24 | 1,382 (12.89%) |
| Density NoID | 1.55344973 | 24 | 1,692 (15.78%) |
| Density Raw | 1.51750446 | 24 | 2,018 (18.82%) |

Rounded original NoID >=68 instead loses 15 NEOs and rejects 241 non-NEOs; rounding prevents exact retention matching at that cutoff. New numerical cutoffs are descriptive and not operational recommendations.

For matched native-precision deltas (new minus original), median NoID change is 0 for NEOs and -70.55 points for non-NEOs; 18.0% of NEOs and 97.9% of non-NEOs decrease by more than one point. Large downward shifts alone are not evidence of improved classification; compare rejection at matched NEO retention.

## Temporal diagnostic and limits

Pre-2024 candidates fit thresholds; later candidates exclude any catalog identity appearing anywhere in the earlier scored cohort. Later candidate cohort: 8,570 NEO and 2,595 non-NEO tracklets. For a development target of 99.9%, original unrounded NoID loses 8 later NEOs and rejects 131 non-NEOs; density NoID loses 12 and rejects 533; original unrounded Raw loses 10 and rejects 444; density Raw loses 11 and rejects 547. Thus the exact retention target does not transfer perfectly. This later cohort has been inspected previously and is not an untouched final test.

Both full/gated analyses explicitly retain 1,717 no-support NEOs at their original score of 100, plus one numerically flagged non-NEO at its own original score. These are fallbacks, not computed density probabilities. Astrometric offsets retain their original discrete weights; uniform orbital-angle and model assumptions, H clamping, coordinate singularities and bin-search stopping criteria limit interpretation. These scores are not calibrated posterior probabilities. The fixed population snapshot also postdates many observations.

Use as a candidate-only secondary ranking/filter until independently validated. Original NoID >65 remains the admission gate; a tracklet originally at 50-60 cannot enter through a changed density score under that policy. No such operational filtering has been installed by this patch.

## Verification

The isolated clean C bundle reproduces all 35,743 original CLI output lines and every saved all-probe sidecar field exactly, including traversal fingerprints. A full rerun took 65.12 seconds on four cores (earlier run 68.47 seconds). The selected C/API/observation/trial tests pass: 62 tests including seven new measure, scaling, partition, trace and invariance checks. A broader local selection gave 171 passes and seven failures: five lack real S3M LFS content, and two use fixed expected scores for a different model snapshot. Those two failures also reproduce on the unchanged base with the same model. Do not describe this as a clean full-suite run.

## Command-line interface

Enable the separate calculated-score CSV with `--density-output FILE.csv`.
Original stdout is unchanged. The output includes `density_raw`, `density_noid`
and per-score status columns; unsupported or numerically flagged values are blank.
The compatibility environment variable remains supported, with CLI precedence.
Seven additional synthetic native CLI tests check opt-in behavior, score formulas,
missing support, file protection, configuration restrictions and compatibility.

The full CLI-enabled rerun processed 35,743 scored tracklets in 71.33 seconds on four cores. Original output lines and all pre-existing evidence fields match the saved reference. Each new score has 34,025 supported values, 1,717 no-support blanks and one numerical-failure blank. All 69 selected tests pass after adding the CLI option.

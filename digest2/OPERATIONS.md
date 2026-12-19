# Running the C density output

## Supported orbit class

**Density integration currently supports only NEO versus non-NEO, with NEO defined by q < 1.3 AU.** Both `density_raw` and `density_noid` are NEO scores. There are no density scores for the other orbit classes in `MPC.config`.

When `--density-output FILE.csv` or `--density-noid-output FILE.csv` is enabled, the configuration must request only the NEO class. A configuration requesting additional classes is rejected; the program does not silently omit those classes or change the configured search. The retired `DIGEST2_ACCUMULATION_OUTPUT` variable is ignored; only explicit CLI options enable density output. Other classes have not been implemented or validated for density integration.

Without a density output request, normal digest2 supports all configured classes and reports their original scores as before. To obtain ordinary multi-class results and density NEO results, make two separate runs with their respective configurations.

## Normal multi-class run

Use your existing configuration without a density option:

```bash
./digest2 input.obs -c MPC.config -m digest2.model -u 4 > original-scores.out
```

This produces ordinary digest2 output for the orbit classes in `MPC.config`.

## NEO-only density run

Make a separate configuration, preserving any observational-error settings needed for your comparison. A minimal NEO-only configuration is:

```text
repeatable
raw
noid
NEO
```

Save it as `MPC.neo.config`; do not overwrite your normal multi-class configuration. Run from a directory containing the unchanged runtime model and observatory table (or supply `-o` explicitly):

```bash
./digest2 input.obs -c MPC.neo.config -m digest2.model -u 4 \
  --density-output density-scores.csv > original-neo-scores.out
```

`density-scores.csv` must not already exist. Environment variables cannot enable this output. With no density output request, the extra integration is not enabled.

## Compact NoID-only output

Use `--density-noid-output FILE.csv` for exactly two CSV columns:

```bash
./digest2 input.obs -c MPC.neo.config -m digest2.model -u 4 \
  --density-noid-output density-noid.csv > /dev/null
```

```csv
trksub,density_noid
"D000001",97.3
"D000002",NA
```

The numbers above illustrate the format. `trksub` is the input tracklet designation with MPC field padding removed.
For numbered MPC objects it is the original five-character primary identifier,
not the legacy display buffer. CSV quoting is applied to identifiers. Scores retain the same full
precision and value as `density_noid` in the detailed output. Headers occur once;
rows can arrive in worker completion order. This option still requires a
NEO-only configuration. The output filename must not already exist.

`NA` means the new score is unavailable: no population support, a numerical
warning, invalid evidence, or a recognized tracklet skipped before scoring
(for example, a single observation, no motion, or reversed observation times).
This is not a NEO probability of zero. Genuine zero scores are written as `0`.
Do not discard `NA` candidates as non-NEOs; retain them for review or apply an
explicitly stated original-score fallback. Rows without a recognized nonempty designation are omitted; an empty key
cannot be associated with an object.

Normal stdout still contains original digest2 results; `> /dev/null` above
suppresses that stream if only the compact file is wanted. Either output option
can be used alone, or both can be supplied with different filenames to retain
the detailed diagnostics alongside the compact results. The compact file uses
`NA` while missing scores in the detailed file remain blank with a status field.
Existing `--limit` filtering affects original stdout, not either CSV.

## Which output is which?

| Output | Meaning |
| --- | --- |
| Standard output / `original-neo-scores.out` | Original digest2 Raw and NoID NEO scores, according to configuration |
| CSV `legacy_raw`, `legacy_noid` | Original NEO scores at native precision |
| CSV `density_raw` | New NEO score from All-population element-density integration |
| CSV `density_noid` | New NEO score from Unk-population element-density integration |
| CSV `density_raw_status`, `density_noid_status` | Whether the corresponding new score is valid |

Scores range from 0 to 100. `ok` means a new score was computed. `no_support`, `numerical_failure` or `invalid_evidence` means the new score is blank. The CLI does not silently substitute an original score for a missing new score. The comparative analysis in the accompanying report explicitly applies a declared original-score fallback; that is an evaluation policy, not a calculated density score.

The CSV also includes the evidence and traversal diagnostics. Use `new_desig` to match rows; identifiers are normalized from the input before legacy display rewriting. Thread completion order can vary.

## Thresholds and filtering

The new scores have a different scale. Do not apply the original threshold of 65 directly to `density_noid`. The report compares rejection at matched NEO retention within the original candidate pool; its fitted cutoffs are descriptive and need independent validation.

The CLI's existing `--limit` option still operates on original digest2 scores. It does not filter on density scores. The sidecar is written for scored tracklets independently of the standard-output score filter; apply any new-score selection explicitly after reading the CSV. Single-observation/unscored tracklets do not acquire a density score; recognized skipped tracklets appear as `NA` in the compact output.

See [the method guide](docs/c-accumulation-experiment.md) and [the paired results](docs/c-integration-results.md) for the numerical measure, fallbacks and validation limitations. No H smoothing or population replacement is included in this implementation.

## Research use and interpretation

The fitted threshold near 1.55 is not an operational recommendation. In the
candidate-only retrospective comparison, 1,692 rejected non-NEOs came with 24
lost NEOs, and nearly 7% of scored NEOs had no density support. The reported
completeness depends on retaining missing cases using the original-score policy.
The CLI itself leaves them missing. The later diagnostic also lost more NEOs.
See the [results note](docs/c-integration-results.md) before interpreting a cut.

Detailed output contains only the retained all-probe density evidence, statuses,
and traversal/partition diagnostics; earlier kernel and terminal-control columns
have been removed. The compact format remains `trksub,density_noid`. Original
Raw/NoID thresholds and `--limit` do not become density thresholds.

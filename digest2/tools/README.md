# Density verification and evaluation tools

These are developer/research utilities, not installed `digest2` modules or a
supported high-level scoring API. Install the project first and run commands
from its `digest2/` project root. Observations, truth tables, the identification
map and private scores are not included. Do not publish generated object-level
outputs without checking their data permissions.

## Archive selection and labels

`make_labels.py --workdir DIR --identifications mpc_ids.json --catalog MPCORB.DAT`
expects `DIR/iau_designations.csv` with column `iau_desig`. Eligible identifiers
can be exported from `neocp_prev_des` using nonempty provisional asteroid
designations; numbered/comet/ambiguous entries are excluded by the selection SQL.
It resolves aliases, reads q=a(1-e), and produces `orbit_labels.csv` with
`iau_desig,is_neo,q_au,catalog_id`. NEO means q<1.3 AU.

Run `export_discovery.sql` using `psql mydb -f /path/to/export_discovery.sql`
from a private working directory containing `orbit_labels.csv`. It uses the
archive schema documented in the results note, reads permanent tables, and
rolls back temporary work. It exports discovery observations and audit tables.
It excludes unresolved/lost objects; that selection limitation is not fixed by
these scripts. Record catalog/map hashes and verify identities independently.

## Native paired scores

Use the native CLI and NEO-only repeatable configuration described in
`OPERATIONS.md`. The detailed CSV is the authoritative input to the evaluation
script. Produce a baseline/label CSV with these columns:

```
new_desig,status,is_neo,raw_neo,noid_neo,first_received,catalog_id,n_obs
```

`new_desig` must be unique after stripping MPC padding. `status` is `ok` for
scored inputs; `is_neo` is `0` or `1`; `raw_neo` and `noid_neo` are original
rounded CLI scores. `first_received` is an ISO date/time; `catalog_id` groups
aliases of the same orbit. `n_obs` is required only by the diagnostic runner.
These labels are joined after inference and do not enter the native scorer.

## Reproduce descriptive operating points

```bash
python tools/analyze_density.py --baseline labels-and-baseline.csv \
  --density native-density.csv --cohort candidates --target .999 \
  --output candidate-counts.json

python tools/analyze_density.py --baseline labels-and-baseline.csv \
  --density native-density.csv --cohort all --retained-neos 24601 \
  --output full-cohort-counts.json

python tools/analyze_density.py --baseline labels-and-baseline.csv \
  --density native-density.csv --cohort candidates --target .999 \
  --split-date 2024-01-01 --output later-candidate-counts.json
```

The candidate gate is original rounded NoID >65. Threshold ties are retained
as a group. Missing density values fall back to their own original rounded
score, without using the truth label. Reports include fallback counts and input
hashes. The full-cohort command above uses the recorded study's target count;
change it for another sample. The later command fits earlier candidates and
excludes every earlier catalog identity from later evaluation, including earlier
objects below the gate. Its historical later cohort was already examined.
Thresholds fitted this way are descriptive, not deployment recommendations.

## Private library diagnostic runner

```bash
python tools/c_accumulation.py --input discovery.obs \
  --baseline labels-and-baseline.csv --model digest2.model.csv \
  --obscodes digest2.obscodes --config MPC.neo.config \
  --workers 4 --verify-passive --output diagnostic.csv
```

This uses the Python observation parser and a private C binding. It obtains
scores and validity flags from the same C function as the CLI. Parser rounding
can cause differences from native inputs; mismatches against the baseline are
reported as failures. Optional `--limit 2 --trace-dir NEW_DIR` produces developer
traces. Avoid tracing a full archive. Only all-probe element-density evidence is
returned; no kernel/terminal integration alternatives remain.

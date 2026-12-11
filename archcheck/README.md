# archcheck

archcheck checks that observations submitted to the Minor Planet Center (MPC)
exist in the archive they claim to come from.

**Status: first pass (0.1.0.dev0), Part A only, not yet run against a live archive.**

Part A asks one question. Does the official archive for this observatory code
(obscode) hold an exposure that covers the reported position, with a UTC
mid-time that matches the reported time? Part B will come later. It will ask
whether there is a measured source at that position.

Some sources answer both parts at once. A detection source looks up the
detection that the submitter quotes by ID (ADES `obsSubID`). If the
detection is there, at the reported position and mid-time, then both the
exposure and the measured source exist. The Rubin PPDB adapter
(`rubin_ppdb`) works this way.

## Decisions

| Decision | Reason | When |
| --- | --- | --- |
| PASS | MID_MATCH | An exposure covers the position and its UTC mid-time matches the reported time |
| REJECT | START_TIME, END_TIME | An exposure covers the position, but the reported time is its start or end |
| REJECT | TIME_MISMATCH | An exposure covers the position and was open at the reported time, but not at mid-time. For a detection source: the detection matches, but its mid-time does not |
| REJECT | NO_EXPOSURE | The official archive answered and has no covering exposure at that time |
| REJECT | NO_DETECTION | A detection source answered, but has no usable detection with the quoted ID at the reported position (not found, withdrawn, or too far away; the hint says which) |
| NOT_ACCEPTED | NOT_ACCEPTED | No routing rule accepts this obscode, program code and date, or no public archive with an archcheck adapter covers it |
| EXEMPT | EXEMPT | A routing rule exempts it from archive checking (for example a survey's own live submissions) |
| UNVERIFIED | SOURCE_DOWN, API_ERROR, CREDENTIAL_FAILED | The official archive could not be asked, and no fallback confirmed |

A tracklet is a short series of observations of one object. A tracklet
passes only if every observation in it passes (or is exempt). It is rejected
if any observation is rejected. Every result records the routing rule that
matched, in `route`.

## Routing

Routing decides which archive to check, or whether to check at all. It
depends on the obscode, the program code and the observation date, not on the
obscode alone.

The rules are in `archcheck/registry/obscodes.toml`. Each obscode has an
ordered list of `[[route]]` entries, and the first rule that matches wins. A
rule can match on:

- program codes (`"*"` means any code);
- an optional window of observation dates (`obs_date_from`, `obs_date_to`);
- an optional age at receipt (`min_age_days`, `max_age_days`). This is the
  "archive horizon".

A rule has one action:

- `check`: check against the named `sources`, or against all the sources of
  the obscode;
- `exempt`;
- `not_accepted`, optionally with `resubmit_after_age_days`.

The file has commented examples in the style of ATLAS and of Rubin, and
`tests/unit/test_routing.py` runs them.

Submitters state their own program codes in each submission. So an
`exempt` rule is only as safe as the link that the MPC makes between program
codes and authenticated submitters.

## Use

```python
from archcheck import Checker, make_tracklet

checker = Checker()

# one observation
# program_code (ADES "prog") is optional; routing rules may depend on it
r = checker.check_observation("W84", "2019-03-05T03:13:15.1", 150.1234, -12.3456)
print(r.decision, r.reason, r.route, r.match)

# one tracklet, or many (one archive call per night and field)
trk = make_tracklet(
    "W84", times_utc, ra_deg, dec_deg, tracklet_id="trk1", submission_id="sub1"
)
# received is the receipt time, used by age rules
batch = checker.check_batch([trk, ...], received=received_at)
print(batch.counts, batch.n_archive_calls)
```

Results are pydantic models. `result.model_dump_json()` gives the record to store.

## Archives

| Obscode | Archive | Role | Footprint |
| --- | --- | --- | --- |
| W84 (DECam) | NOIRLab Astro Data Archive | authoritative | exposure (field circle) |
| W84 (DECam) | Data Lab NSC DR2, through TAP | fallback 1 (confirms only while the official archive is down) | each CCD's four corners |
| W84 (DECam) | CADC SSOIS | fallback 2 (confirms only while the official archive is down) | none: SSOIS tests containment itself |

[ARCHIVES.md](ARCHIVES.md) has the full list, the order in which archives are
asked, and the archives we would like adapters for.

## Development

```bash
cd archcheck
uv sync --all-groups --locked
uv run pytest -m "not integration and not credentialed"   # offline
uv run pytest -m integration                               # live archives
uv run ruff check . && uv run ruff format --check . && uv run mypy archcheck
```

Some archives need a credential. It comes from `ARCHCHECK_<ADAPTER>_TOKEN`
or from `~/.config/archcheck/credentials.toml`, never from the repository.

To add an archive, start from `templates/adapter_template.py` and read `CLAUDE.md`.

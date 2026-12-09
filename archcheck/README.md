# archcheck

Checks that observations submitted to the Minor Planet Center exist in the
archive they claim to come from.

**Status: first pass (0.1.0.dev0), Part A only, not yet run against a live archive.**

Part A asks: does the official archive for this observatory code hold an
exposure that covers the reported position, with a UTC mid-time that matches
the reported time? Part B (is there a measured source at that position) comes
later.

## Decisions

| Decision | Reason | When |
| --- | --- | --- |
| PASS | MID_MATCH | An exposure covers the position and its UTC mid-time matches the reported time |
| REJECT | START_TIME, END_TIME | An exposure covers the position, but the reported time is its start or end |
| REJECT | TIME_MISMATCH | An exposure covers the position and was open at the reported time, but not at mid-time |
| REJECT | NO_EXPOSURE | The official archive answered and has no covering exposure at that time |
| NOT_ACCEPTED | NOT_ACCEPTED | No public archive with an archcheck adapter is registered for this code and date |
| UNVERIFIED | SOURCE_DOWN, API_ERROR, CREDENTIAL_FAILED | The official archive could not be asked, and no fallback confirmed |

A tracklet passes only if every observation passes, and is rejected if any is.

## Use

```python
from archcheck import Checker, make_tracklet

checker = Checker()

# one observation
r = checker.check_observation("W84", "2019-03-05T03:13:15.1", 150.1234, -12.3456)
print(r.decision, r.reason, r.match)

# one tracklet, or many (one archive call per night and field)
trk = make_tracklet(
    "W84", times_utc, ra_deg, dec_deg, tracklet_id="trk1", submission_id="sub1"
)
batch = checker.check_batch([trk, ...])
print(batch.counts, batch.n_archive_calls)
```

Results are pydantic models: `result.model_dump_json()` gives the record to store.

## Archives

| Obscode | Archive | Role | Footprint |
| --- | --- | --- | --- |
| W84 (DECam) | NOIRLab Astro Data Archive | authoritative | exposure (field circle) |
| W84 (DECam) | Data Lab NSC DR2 SIA | fallback (confirms only while the official archive is down) | CCD box |

## Development

```bash
cd archcheck
uv sync --all-groups --locked
uv run pytest -m "not integration and not credentialed"   # offline
uv run pytest -m integration                               # live archives
uv run ruff check . && uv run ruff format --check . && uv run mypy archcheck
```

Credentials, where an archive needs one, come from `ARCHCHECK_<ADAPTER>_TOKEN`
or `~/.config/archcheck/credentials.toml`, never from the repository.

To add an archive, start from `templates/adapter_template.py` and read `CLAUDE.md`.

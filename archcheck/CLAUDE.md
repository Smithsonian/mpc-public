# archcheck: instructions for coding agents

archcheck checks MPC submissions against official archives. Its results reject
real people's data, so correctness and restraint matter more than features.
Read `HANDOFF.md` first for the design, the decided rules and what is next.

## Commands (run from `archcheck/`)

```bash
uv sync --all-groups --locked
uv run pytest -m "not integration and not credentialed"
uv run ruff check . && uv run ruff format --check . && uv run mypy archcheck
```

## Layout

- `archcheck/models.py`: pydantic records and the Decision / Reason enums.
- `archcheck/timing.py`: the only place times are converted (native scale and convention to UTC start and mid).
- `archcheck/footprint.py`: containment with an edge margin.
- `archcheck/registry/`: `obscodes.toml` (sources, plus `[[route]]` rules on obscode + program code + date) and its loader.
- `archcheck/planner.py`: groups observations into bounded queries (obscode, night, field).
- `archcheck/executor.py`: asks the authoritative source, and fallbacks only if it failed.
- `archcheck/verdicts.py`: the decision rules and roll-ups (MPC policy).
- `archcheck/api.py`: `Checker.check_observation / check_tracklet / check_batch`.
- `archcheck/adapters/`: one file per archive; `base.py` has the shared HTTP client and errors.

## Hard rules for adapters

1. Adapters report; the core decides. Never return verdicts or booleans meaning "found"; never import `archcheck.verdicts`.
2. Never convert times in an adapter. Return the native value and declare `time_scale` and `time_convention`.
3. Return every exposure that meets the window and region. No "best match" filtering, no tolerances.
4. Raise on failure: `SourceUnavailable` (timeouts, 5xx, 429), `CredentialError` (401/403), `ArchiveAPIError` (bad body, schema change), `ResultTruncated` (row limit hit). An empty list means only "the archive answered and has nothing", which rejects data.
5. Never drop a row silently; raise instead.
6. All HTTP goes through `self.http`. No `requests`, `httpx`, `urllib`, sockets, threads or sleeps in adapters.
7. Every query is bounded by a time window, a sky region and a row limit.
8. Credentials only via `self.credential()`. Never read `os.environ`, never log or commit a secret.
9. No new dependencies without asking.
10. Fixtures must be real exposures checked against the live archive. Never invent them.

## Rules for the core

- Changes to `verdicts.py`, `executor.py` or `timing.py` change MPC policy: keep them small, test them, and say so in the commit message.
- Keep the MPC-internal runbook and any secrets out of this repository.

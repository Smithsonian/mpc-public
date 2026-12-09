# archcheck: instructions for coding agents

archcheck checks MPC submissions against official archives. Its results reject
real people's data. So correctness and caution matter more than new features.
Read `HANDOFF.md` first. It has the design, the decided rules and the next steps.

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

1. Adapters report. The core decides. Never return verdicts or booleans that mean "found". Never import `archcheck.verdicts`.
2. Never convert times in an adapter. Return the native value and declare `time_scale` and `time_convention`.
3. Return every exposure that meets the window and region. Do not filter for a "best match". Do not apply tolerances.
4. Raise an error on failure: `SourceUnavailable` (timeouts, 5xx, 429), `CredentialError` (401/403), `ArchiveAPIError` (bad body, schema change), `ResultTruncated` (row limit reached). An empty list means only "the archive answered and has nothing". This rejects data.
5. Never drop a row without telling anyone. Raise an error instead.
6. All HTTP goes through `self.http`. No `requests`, `httpx`, `urllib`, sockets, threads or sleeps in adapters.
7. Every query is bounded by a time window, a sky region and a row limit.
8. Get credentials only through `self.credential()`. Never read `os.environ`. Never log or commit a secret.
9. No new dependencies without asking.
10. Fixtures must be real exposures checked against the live archive. Never invent them.

## Rules for the core

- Changes to `verdicts.py`, `executor.py` or `timing.py` change MPC policy. Keep these changes small, test them, and say so in the commit message.
- Keep the MPC-internal runbook and any secrets out of this repository.

## Writing style

Many readers are undergraduates whose first language is not English. Write all
human-readable text for them. This includes comments, docstrings, commit
messages, error messages and documentation.

- Use short sentences with a simple structure. Put one idea in each sentence.
- Avoid long chains of clauses, many semicolons, and brackets inside brackets.
- Use common, simple words where you can.
- Use the correct technical term when it is the right word, for example
  "exposure", "footprint", "UTC", "TAI", "MJD", "TAP", "ADQL", "VOTable",
  "adapter", "fallback", "authoritative archive", "program code" and
  "obscode". If a newcomer may not know a term, explain it briefly the first
  time you use it.
- Do not use slang, idioms, jokes or metaphors. For example, do not write
  "under the hood", "gotcha", "out of the box", "sanity check" or "kick in".
- In sentences, prefer "for example" and "that is" to "e.g." and "i.e.".
- When you simplify text, keep the meaning. Keep every fact, number, date,
  URL, file name and code name exactly.

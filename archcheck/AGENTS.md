# archcheck: instructions for contributors and coding agents

archcheck checks MPC submissions against official archives. Its results reject
real people's data. So correctness and caution matter more than new features.
Read [README.md](README.md) first: it has the rules, and how to run the tests.
[TODO.md](TODO.md) is the running list of loose ends, open questions and
temporary measures. When you finish an item or find a new loose end, update
`TODO.md` in the same change.

## Commands (run from `archcheck/`)

```bash
uv sync --all-groups --locked
uv run pytest -m "not integration and not credentialed"
uv run ruff check . && uv run ruff format --check . && uv run mypy archcheck
```

## Where things are

| Module | Its one job |
| --- | --- |
| `archcheck/api.py` | `Checker`: plan, then execute, then decide. Checks the set-up when it starts. |
| `archcheck/planner.py` | Groups observations into bounded queries: the padded time window and sky region. |
| `archcheck/executor.py` | Asks the sources, splits queries, records failures. |
| `archcheck/verdicts.py` | The decision rules, and the tracklet and batch results. |
| `archcheck/timing.py` | The only place where times are converted. |
| `archcheck/footprint.py` | Footprint geometry: containment with the edge margin, and unusable shapes. |
| `archcheck/models.py` | The records, and the Decision and Reason values. |
| `archcheck/config.py` | `Settings` (tolerances) and credential lookup. |
| `archcheck/registry/` | `obscodes.toml` (which archive serves each obscode) and its loader. |
| `archcheck/adapters/base.py` | The HTTP client, the errors, and the steps every adapter shares. |
| `archcheck/tracklets.py` | `make_tracklet`: builds a Tracklet from arrays. |

## Hard rules for adapters

1. Adapters report. The core decides. Never return verdicts or booleans that mean "found". Never import `archcheck.verdicts`.
2. Never convert exposure times in an adapter. Declare `time_scale`, `time_convention` and `time_format`, and
   build each Exposure with `self.exposure(...)`, which copies them in. Return the native time value. To send a
   query window to an archive that takes ISO times, use `self.utc_isot()`. See rule 3 for the window.
   Adapters never import `astropy.time` or `archcheck.timing`. If the archive cuts its times (for example
   to whole seconds), set `time_resolution_s`. Only a fallback may do this.
   Declare the adapter's `route` (`models.Route`), and give each Exposure the records of that route:
   `coverage=self.area(footprint, level=...)` for an exposure search, `coverage=self.point(ra, dec,
   level=...)` for a position lookup, and also `detection=Detection(...)` for a detection source. The base
   class refuses an answer whose records do not fit the route. Set `level="detector"` when the footprint
   is one CCD, or when the archive itself tests the position. Leave the default `"field"` for a whole
   field of view.
3. Return every row that meets the window and region: every exposure whose time lies in the window and whose
   footprint comes within `region.radius_deg` of the region's centre. Do not filter for a "best match". Do
   not apply tolerances. (The core has already padded the region by the edge margin.)
   Send the window that `_query` receives to the archive as it is, compared with the archive's own time column.
   It ends late enough for any time scale or convention. The base class then keeps only the exposures that start
   in the planned window. If the archive cannot select on time at all, ignore the window.
4. Raise an error on failure: `SourceUnavailable` (timeouts, 5xx, 429), `CredentialError` (401/403), `ArchiveAPIError` (bad body, schema change), `ResultTruncated` (row limit reached). An empty list means only "the archive answered and has nothing". This rejects data.
5. Never drop a row without telling anyone. Raise an error instead.
6. All HTTP goes through `self.http`. No `requests`, `httpx`, `urllib`, sockets, threads or sleeps in adapters.
7. Every query is bounded by a time window, a sky region and a row limit. A detection source
   (`route = "detection_id"`) is bounded instead by its list of IDs and a row limit. Send the row limit to the
   archive explicitly (for TAP, `MAXREC`). Many services also stop at a lower limit of their own, and
   their answer then looks complete. So detect every sign of a cut-off answer (for TAP, `QUERY_STATUS`
   `OVERFLOW`) and raise `ResultTruncated`. Missing rows reject real data.
8. Get credentials only through `self.credential()`. Never read `os.environ`. Never log or commit a secret.
9. No new dependencies without asking.
10. Fixtures must be real exposures checked against the live archive. Never invent them. There are two
    exceptions. A cassette may be synthetic when the real data may not be published (for example Rubin
    data), or when a test needs an answer that a live archive cannot give (for example a changed
    schema). The cassette README must say which parts are invented and why.

## Lessons from the archives (read before you add or change an adapter)

Each of these would have rejected real data. The first five were found only by
running published observations through the adapter. Offline tests did not show
them.

- An official archive's start time can be wrong. Compare it with the raw header,
  for several years.
- An archive may not show every exposure. "Not listed" is then not the same as
  "does not exist". Look for a second list, for example from the observatory.
- An outline can be missing or much too small. A search by position does not
  find these rows, and gives no error. Ask for them in the query.
- An archive's metadata can lack a camera, or give one row for several exposures.
- Test with published observations from every camera and every period, and explain
  every one that does not pass.
- Write down what you searched and what you did not find, with the date. For
  CFHT, this is in [docs/cfht/README.md](docs/cfht/README.md). Read it before you
  search again.

## Rules for the core

- Changes to `verdicts.py`, `executor.py`, `timing.py`, `planner.py`, `footprint.py`, `config.py` or the
  registry change MPC policy, because they can change a decision. Keep these changes small, test them, and
  say so in the commit message.
- A bug or an outage must never give REJECT. It gives UNVERIFIED.
- A REJECT needs a successful, complete answer from the official archive, with usable rows and exact
  times. Any doubt about the answer gives UNVERIFIED.
- An observation gets the same decision when it is checked alone, in a batch, and in any order, and
  whatever the order of the archive's rows. Tests: `tests/unit/test_checker.py`.
- An archive's answer for one position is never used as evidence for another position, unless the answer
  gives a footprint that covers both.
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

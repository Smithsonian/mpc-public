# archcheck handoff (2026-12-09)

This file lets a fresh coding session pick up archcheck cold. It records what
was decided, what is built, what is unverified and what comes next. Work was
done in a cloud sandbox without push access to Smithsonian/mpc-public, so it
arrives as a git bundle on branch `archcheck/part-a`.

## Background documents

These are Claude documents owned by Matt Payne (MPC). Open them for the full
reasoning; this file summarises the parts that drive the code.

- Research report, "Verifying MPC submissions against their source archives": https://claude.ai/artifact/Mh8gjPmbgG6s7b3cnNo9Fr
- Module design, "Archive-check module design for mpc-public": https://claude.ai/artifact/FU9pe8fhy8sicfgFqVEDKT
- Contribution kit (CONTRIBUTING, agent rules, adapter template, registry and fixture schemas, PR template, review rubric, CI conformance checks, validation plan): https://claude.ai/artifact/88K9FS6e9zfc72AbHKRgWt

A fourth, MPC-internal runbook exists. Keep its contents out of this public repository.

## Goal and staging

The MPC wants to vet high-volume (often AI-agent-generated) submissions that
claim to be measured from public archive images.

- **Part A (this code):** does the claimed exposure exist at that time and position?
- **Part B (later):** is there a measured single-exposure source at that RA/Dec?
- Astrometric accuracy is a later stage. Duplicate checks are out of scope (the MPC already does them).
- Matt's style: small stages, ship working functionality fast, archive by archive.

## Decided rules (do not change without Matt)

1. **Verdicts.** PASS, REJECT, UNVERIFIED, NOT_ACCEPTED, EXEMPT, each with a reason code (see README).
2. **REJECT rule.** If the official (authoritative) archive answers and the exposure is not there at check time, REJECT. No ingest-lag allowance: data not yet in the official archive cannot have come from it.
3. **UNVERIFIED** only when the official archive cannot be asked: unreachable, API failure, or credential failure. It carries a retry-after time. Outages never reject.
4. **Fallbacks** (derived copies and catalogues such as NSC, SSOIS, CATCH, ADAM) are consulted only while the official archive is down, and only to confirm (a MID match gives PASS). A fallback miss never counts.
5. **NOT_ACCEPTED** when no public source with an adapter is registered for the obscode and date. Non-public data are ignored; the onus is on submitters, who can contribute adapters. Quasi-public data (for example a Rubin release mined by several teams) are acceptable only if the owner gives the MPC a credential and a working adapter. Rejection is never final: data can be resubmitted after a new adapter lands.
6. **Mid-time.** MPC times must be the UTC mid-time of the exposure. Archives give start (or mid) in their own scale: PS1 uses TAI, Roman's is TBD. The core converts once (`timing.py`) and flags times matching the exposure start (START_TIME, a common new-submitter mistake) or end, and hints when an offset looks like TAI or TT.
7. **Edge margin.** A position within a small margin of a footprint edge counts as covered (default 10 arcsec, `Settings.edge_margin_deg`).
8. **Batching and courtesy.** A submission can hold thousands of observations from one obscode. Group by obscode, then night, then field; one bounded query per group; cache answers; split on truncation. Thousands of single requests are a last resort.
9. **Adapters report, never decide.** They raise on failure rather than return empty, run bounded and rate-limited through the shared client, and never touch secrets except via `self.credential()`.
10. **Secrets** come from the environment (`ARCHCHECK_<ADAPTER>_TOKEN`) or a credentials file outside the repo, never the repository. The code is public; MPC secrets live elsewhere.
11. **Repository model.** Public code in Smithsonian/mpc-public, laid out like `wis`. Outsiders fork and open PRs; only MPC staff merge; external code gets AI plus human review. The package name `archcheck` is a placeholder.
12. **Routing (Matt, Dec 9).** Which archive to check, or whether to check at all, keys on obscode + program code + observation date, not obscode alone. Examples: ATLAS's own live submissions are exempt (they cannot be in the archive yet) while anyone submitting ATLAS archive data is checked, and anything older than an archive horizon must be in the archive; Rubin program code 1 may be checked against archive 1 and program code 2 against archive 2. Built as ordered `[[route]]` rules in `obscodes.toml` (first match wins; actions `check`, `exempt`, `not_accepted`; absolute date window and age-at-receipt window). Every result records the matched rule in `route`. Only W84 is populated (`W84:all`, check everything); the ATLAS and Rubin cases are commented examples in the TOML and run as tests in `tests/unit/test_routing.py` with placeholder codes. This replaces the earlier pinned "archive-first versus date-split" idea.

## What is built (this branch)

| Piece | File | Notes |
| --- | --- | --- |
| Types, decisions, reasons | `archcheck/models.py` | pydantic v2, JSON round-trip |
| Mid-time and time scales | `archcheck/timing.py` | TAI arithmetic, leap-second safe |
| Footprint containment | `archcheck/footprint.py` | polygon (RA-wrap safe) and circle, signed edge distance |
| Registry and routing | `archcheck/registry/` | `obscodes.toml`: sources, plus ordered `[[route]]` rules on obscode, program code, date and age at receipt; one authoritative source per rule and date range, validated |
| Planner | `archcheck/planner.py` | obscode, then time runs, then sky clusters; windows padded for start-time search |
| Executor | `archcheck/executor.py` | authoritative first; fallbacks only on failure; cache; truncation split |
| Verdicts and roll-ups | `archcheck/verdicts.py` | rules above |
| Public API | `archcheck/api.py` | `Checker.check_observation / check_tracklet / check_batch`, `make_tracklet` |
| Adapter base and HTTP | `archcheck/adapters/base.py` | rate limit, retries with Retry-After, timeouts, User-Agent, error mapping |
| DECam adapter (authoritative) | `archcheck/adapters/noirlab_archive.py` | W84, NOIRLab Astro Data Archive `adv_search/find`, raw exposures |
| DECam fallback | `archcheck/adapters/datalab_nsc.py` | W84, Data Lab NSC DR2 SIA; CCD boxes; keeps the cutout URL for Part B; added with Matt's approval |
| Adapter template | `templates/adapter_template.py` | starting point for contributors |
| Tests | `tests/` | 111 offline tests; one live fixture test (`-m integration`) |
| CI | `../.github/workflows/archcheck_pytest.yml` | path-filtered, no network, no secrets |

## What is NOT verified yet (do this first)

The sandbox could not reach `astroarchive.noirlab.edu` or `datalab.noirlab.edu`
(egress blocked). The NSC fallback is tested on a **real** SIA response recorded
by the Asteroid Institute (BSD-3, credited in its cassette README). The
authoritative DECam adapter has only been tested against **synthetic**
responses whose shape comes from astroquery's recorded NOIRLab payloads. The
fixture `tests/fixtures/noirlab_archive.toml` is a real exposure taken from the
NSC recording; `uv run pytest -m integration` checks it against the live
archive and currently fails here only because the host is blocked (it returns
UNVERIFIED, as it should). Before trusting any REJECT:

1. Run one live query and look at the raw JSON:
   ```bash
   curl -s -X POST 'https://astroarchive.noirlab.edu/api/adv_search/find/?rectype=file&limit=5&format=json' \
     -H 'Content-Type: application/json' \
     -d '{"outfields":["md5sum","archive_filename","proc_type","obs_type","dateobs_min","dateobs_max","exposure","ra_center","dec_center","release_date"],
          "search":[["instrument","decam"],["proc_type","raw"],["caldat","2019-03-04","2019-03-05"]]}'
   ```
2. Confirm: (a) the response keys (prefixed `file:` or not; the parser accepts both); (b) that `dateobs_min` of a raw file equals the header DATE-OBS, the shutter-open time in UTC, and not a mid-time; (c) the format of `dateobs_min` (timezone suffix handling is in `_strip_utc_suffix`); (d) that `exposure` is seconds; (e) that `obs_type` for science frames is `object`; (f) that range searches like `["dateobs_min", t0, t1]` and `["ra_center", lo, hi]` work as assumed.
3. Download one raw file header and compare DATE-OBS, EXPTIME, TIMESYS with the API values.
4. Fill in the raw file name in `tests/fixtures/noirlab_archive.toml`, and re-record the cassettes in `tests/adapters/cassettes/noirlab_archive/` from live answers (scrub nothing secret; there is none for this public archive).
5. Run `uv run pytest -m integration`.

## Known limitations of this first pass

- **Footprint is exposure-level:** a 1.1 degree circle round the pointing centre. It ignores chip gaps and the hexagonal outline, so it can PASS a position in a chip gap or just outside a corner. It will not wrongly REJECT inside the field. Next step: CCD footprints from HDU records (`rectype=hdu`, `ra_min/ra_max/dec_min/dec_max` per HDU, which may exist only for processed `instcal` products).
- **RA wrap:** regions crossing RA 0/360 drop the RA constraint (still bounded by time, dec and row limit).
- **Proprietary data:** archive metadata may list exposures still in their proprietary period. Part A treats them as existing; `release_date` is kept in `Exposure.extra` for policy later.
- **NSC fallback footprint** is a box round the CCD centre, slightly smaller than a DECam CCD and aligned with RA/Dec (the service gives no corners). That is deliberately conservative, since a fallback can only confirm. SIA v1 has no time filter, so its queries are small sky boxes (0.1 degree) and the executor splits wide groups into several of them, only while the official archive is down.
- **Cache** is in-memory only.
- **No ADES/MPC80 readers yet:** build `Tracklet`s with `make_tracklet`.
- Defaults (1 s time tolerance, 10 arcsec margin, 6 h retry-after) are starting points for the MPC to tune in `config.Settings`.

## Open items (decisions for the MPC, not built)

- **Program codes are self-asserted.** A submitter can type any program code, so an `exempt` rule (or a rule that routes a program to a laxer archive) is only safe once the MPC binds program codes to authenticated submitter accounts. Until then, treat `exempt` rules as trust in whoever can claim that code.
- **Real routing data.** Actual ATLAS obscodes, the ATLAS team program code(s), the archive horizon per survey, and Rubin program-code-to-archive assignments are needed from the MPC before those rules go live.
- **Recent data from others.** For data younger than the archive horizon and not from the survey team, the example uses NOT_ACCEPTED with a resubmit date. The MPC may prefer a different action.
- **Receipt time.** Age rules use `received` (the submission's receipt time), which the caller passes; it defaults to the check time.

## Next steps, in order

1. Live verification of the DECam adapter (above); fix conventions if needed.
2. CCD-level footprints for DECam.
3. ADES PSV/XML and 80-column readers (`io/`, via the `iau-ades` package the repo already uses), and an annotated-ADES writer.
4. Live-check the NSC fallback, and consider CADC SSOIS as a second W84 fallback.
5. Next authoritative adapters, archive by archive (candidates from the research: SBN CATCH for CSS/ATLAS/PS1 DR2, IRSA for ZTF, MAST for PS1 and Roman).
6. Contribution kit files (CONTRIBUTING.md, registry and fixture JSON schemas, PR template, REVIEWING.md, conformance CI) from the contribution-kit document.
7. Part B (signal check), then the holdout and validation tooling.

## Running

```bash
cd archcheck
uv sync --all-groups --locked
uv run pytest -m "not integration and not credentialed"    # 111 pass
uv run pytest -m integration                                # live; needs network
uv run ruff check . && uv run ruff format --check . && uv run mypy archcheck
```

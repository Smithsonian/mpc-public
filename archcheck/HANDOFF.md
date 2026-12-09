# archcheck handoff (2026-12-09)

This file lets a new coding session start work on archcheck with no other
context. It records what was decided, what is built, what is not yet verified
and what comes next. The work was done in a cloud sandbox without push access
to Smithsonian/mpc-public. So it arrives as a git bundle on branch
`archcheck/part-a`.

## Background documents

These are Claude documents owned by Matt Payne (MPC). Open them for the full
reasoning. This file summarises the parts that shape the code.

- Research report, "Verifying MPC submissions against their source archives": https://claude.ai/artifact/Mh8gjPmbgG6s7b3cnNo9Fr
- Module design, "Archive-check module design for mpc-public": https://claude.ai/artifact/FU9pe8fhy8sicfgFqVEDKT
- Contribution kit (CONTRIBUTING, agent rules, adapter template, registry and fixture schemas, PR template, review rubric, CI conformance checks, validation plan): https://claude.ai/artifact/88K9FS6e9zfc72AbHKRgWt

There is also a fourth document: an MPC-internal runbook. Keep its contents out of this public repository.

## Goal and staging

The MPC wants to check large submissions that claim to be measured from public
archive images. AI agents often generate these submissions.

- **Part A (this code):** does the claimed exposure exist at that time and position?
- **Part B (later):** is there a source measured in a single exposure at that RA/Dec?
- Astrometric accuracy is a later stage. Duplicate checks are out of scope, because the MPC already does them.
- Matt's way of working: small stages, deliver working functions quickly, one archive at a time.

## Decided rules (do not change without Matt)

1. **Verdicts.** PASS, REJECT, UNVERIFIED, NOT_ACCEPTED, EXEMPT, each with a reason code (see README).
2. **REJECT rule.** The official (authoritative) archive is the primary archive that holds the data. If it answers and the exposure is not there at check time, the result is REJECT. There is no allowance for ingest lag (the delay before new data appear in the archive). Data that are not yet in the official archive cannot have come from it.
3. **UNVERIFIED** is used only when the official archive cannot be asked. This means it is unreachable, the API fails, or the credential fails. The result carries a retry-after time. Outages never reject.
4. **Fallbacks** are copies and catalogues made from the archive, such as NSC, SSOIS, CATCH and ADAM. They are asked only while the official archive is down, and only to confirm. A MID match gives PASS. If a fallback finds nothing, this never counts.
5. **NOT_ACCEPTED** is used when no public source with an adapter is registered for the obscode and date. Data that are not public are ignored. The responsibility is on submitters, who can contribute adapters. Some data are partly public, for example a Rubin release that several teams search. These are acceptable only if the owner gives the MPC a credential and a working adapter. Rejection is never final: data can be submitted again after a new adapter is added.
6. **Mid-time.** MPC times must be the UTC mid-time of the exposure. Archives give the start (or the mid-time) in their own time scale. PS1 uses TAI. Roman's scale is TBD (to be decided). The core converts times in one place only (`timing.py`). It flags times that match the exposure start (START_TIME, a common mistake of new submitters) or the end. It also gives a hint when an offset looks like TAI or TT.
7. **Edge margin.** A position within a small margin of a footprint edge counts as covered. The default is 10 arcsec (`Settings.edge_margin_deg`).
8. **Batching, and polite use of archives.** A submission can hold thousands of observations from one obscode. Group them by obscode, then night, then field. Send one bounded query per group. Cache the answers. Split a query when its result is truncated. Thousands of single requests are a last resort.
9. **Adapters report, they never decide.** On failure they raise an error rather than return an empty result. They run bounded and rate-limited through the shared client. They never touch secrets except through `self.credential()`.
10. **Secrets** come from the environment (`ARCHCHECK_<ADAPTER>_TOKEN`) or from a credentials file outside the repo, never from the repository. The code is public. MPC secrets are kept elsewhere.
11. **Repository model.** Public code in Smithsonian/mpc-public, with the same layout as `wis`. Outside contributors fork and open PRs. Only MPC staff merge. External code gets review by AI and by a human. The package name `archcheck` is a placeholder.
12. **Routing (Matt, Dec 9).** The choice of archive, or whether to check at all, depends on obscode + program code + observation date, not on the obscode alone. Examples:
    - ATLAS's own live submissions are exempt, because they cannot be in the archive yet. But anyone who submits ATLAS archive data is checked. Anything older than an archive horizon must be in the archive.
    - Rubin program code 1 may be checked against archive 1, and program code 2 against archive 2.

    This is built as ordered `[[route]]` rules in `obscodes.toml`. The first match wins. The actions are `check`, `exempt` and `not_accepted`. A rule can have an absolute date window and a window on age at receipt. Every result records the matched rule in `route`. Only W84 has rules (`W84:all`, check everything). The ATLAS and Rubin cases are commented examples in the TOML. They run as tests in `tests/unit/test_routing.py` with placeholder codes. This replaces the earlier pinned idea of "archive-first versus date-split".

## What is built (this branch)

| Piece | File | Notes |
| --- | --- | --- |
| Types, decisions, reasons | `archcheck/models.py` | pydantic v2; records convert to JSON and back without loss |
| Mid-time and time scales | `archcheck/timing.py` | TAI arithmetic, leap-second safe |
| Footprint containment | `archcheck/footprint.py` | polygon (safe when RA wraps past 0/360) and circle, signed distance to the edge |
| Registry and routing | `archcheck/registry/` | `obscodes.toml`: sources, plus ordered `[[route]]` rules on obscode, program code, date and age at receipt. Validation checks that there is one authoritative source per rule and date range. |
| Planner | `archcheck/planner.py` | groups by obscode, then runs of times, then sky clusters. Windows are padded for the start-time search. |
| Executor | `archcheck/executor.py` | authoritative source first. Fallbacks only on failure. Cache. Splits a query when the result is truncated. |
| Verdicts and roll-ups | `archcheck/verdicts.py` | rules above |
| Public API | `archcheck/api.py` | `Checker.check_observation / check_tracklet / check_batch`, `make_tracklet` |
| Adapter base and HTTP | `archcheck/adapters/base.py` | rate limit, retries with Retry-After, timeouts, User-Agent, error mapping |
| DECam adapter (authoritative) | `archcheck/adapters/noirlab_archive.py` | W84, NOIRLab Astro Data Archive `adv_search/find`, raw exposures |
| DECam fallback 1 | `archcheck/adapters/datalab_nsc.py` | W84, NSC DR2 image table through Data Lab TAP. Real CCD corners. Keeps the cutout URL for Part B. Added with Matt's approval. |
| DECam fallback 2 | `archcheck/adapters/cadc_ssois.py` | W84, CADC SSOIS fixed-position search. SSOIS tests containment itself. Added with Matt's approval (2026-12-09). |
| Adapter template | `templates/adapter_template.py` | starting point for contributors |
| Tests | `tests/` | 134 offline tests; live tests for the fixture and both fallbacks (`-m integration`) |
| CI | `../.github/workflows/archcheck_pytest.yml` | path-filtered, no network, no secrets |

## Live verification (2026-12-09, local session)

Both services were queried live. `uv run pytest -m integration` now passes
for the DECam fixture (the MID_MATCH, START_TIME and NO_EXPOSURE cases).
END_TIME was checked by hand. The findings are below. The cassette READMEs
have the details.

- **NOIRLab Astro Data Archive.** Some assumptions were correct:
  the response shape, `Z`-suffixed `dateobs_min`, seconds in `exposure`, and
  `obs_type` `object`. Also, `dateobs_min` equals the raw header DATE-OBS
  (TIMESYS UTC). This was checked on the fixture's raw file. Two assumptions
  were wrong, and they are now fixed:
  1. The archive refuses a range on `dateobs_min` (HTTP 400, because it
     searches the field as a string). The adapter now searches a range on
     `dateobs_center` instead. This is the mid-time, and it is a real datetime
     field. The adapter uses a larger window that contains the requested one.
     It then keeps only the rows whose start lies in the requested window.
  2. A timestamp sent without a time zone is read as UTC-7. The archive then
     answers with the wrong rows or with no rows. This would have caused wrong
     REJECTs. Every timestamp is now sent with `Z`.

  The fixture now names its raw file. The adapter cassettes were recorded
  again live, except for the two synthetic ones that the core tests need (see
  the README).
- **NSC DR2 fallback, moved from SIA to TAP.** The SIA endpoint matched only
  CCDs whose centre lay within about SIZE/2 of the position. So the 20-arcsec
  box found nothing. Then, for hours, it answered "Cannot connect to
  database". This happened from two networks and for every SIA collection.
  TAP on the same table kept answering. The adapter now runs one ADQL query.
  (ADQL is the SQL-like query language used by TAP services.) The query is
  bounded by start time (`mjd_obs`), a sky box and MAXREC. The adapter uses
  each CCD's real corners as its footprint. TAP errors arrive as HTTP 200
  VOTables. A database outage raises SourceUnavailable.
- **CADC SSOIS was added as the second W84 fallback.** It is the third source,
  in the order the design gave: NOIRLab, NSC, SSOIS. ADAM needs an orbit, so it
  cannot answer a query for one point. The adapter uses the fixed-position
  search behind SSOIS's "Comparison Images" links, filtered to DECam. That
  search ignores dates, so the adapter applies the time window itself. SSOIS
  also tests containment itself. So each image is reported as a footprint of
  zero radius at the queried point, and groups are kept inside the 10-arcsec
  margin. Its time is the mid-time truncated to whole seconds. Its DECam index
  is behind NOIRLab (at COSMOS it ended 2026-01-05).
- **End to end, live, with NOIRLab simulated as down:** the fixture mid-time
  gives PASS through NSC (CCD 26, offset 0 s). With NSC absent, it gives PASS
  through SSOIS (raw file, offset 0.43 s from truncation). The start-time and
  off-footprint cases give UNVERIFIED, never REJECT.

Still to do:

1. Consider telling three groups about problems we found:
   - NOIRLab: timestamps without a time zone are read as UTC-7;
   - Data Lab: the SIA behaviour;
   - CADC: the missing `userephem` format. It would let SSOIS queries carry a
     time window.
2. SSOIS cost: while NOIRLab is down, there is one query per observation
   position. This can be up to about 7 MB for a deep field. Agree a usage
   pattern with CADC before heavy use.

## Known limitations of this first pass

- **The footprint is at exposure level:** a 1.1 degree circle around the pointing centre. It ignores chip gaps and the hexagonal outline. So it can PASS a position in a chip gap or just outside a corner. It will not wrongly REJECT inside the field. Next step: CCD footprints from HDU records (`rectype=hdu`, `ra_min/ra_max/dec_min/dec_max` per HDU). These may exist only for processed `instcal` products.
- **RA wrap:** for regions that cross RA 0/360, the query drops the RA limit. The query is still bounded by time, dec and row limit.
- **Proprietary data:** archive metadata may list exposures that are still in their proprietary period. Part A treats them as existing. `release_date` is kept in `Exposure.extra`, for a policy decision later.
- **NSC fallback footprint** is the CCD's four corners from the NSC table, joined by straight lines in RA/Dec.
- **SSOIS fallback** answers for one point and gives no footprint. So it confirms only within the edge margin of the queried position. Its mid-time is truncated, so it can miss the 1 s tolerance. This loses a confirmation, but it never causes a rejection. SSOIS says that only MegaCam images are resolved to a CCD. So for DECam, a position in a chip gap may still be reported as covered by the whole exposure.
- **The cache** is in memory only.
- **There are no ADES/MPC80 readers yet.** Build `Tracklet`s with `make_tracklet`.
- The defaults (1 s time tolerance, 10 arcsec margin, 6 h retry-after) are starting values. The MPC can tune them in `config.Settings`.

## Open items (decisions for the MPC, not built)

- **Submitters state their own program codes.** A submitter can type any program code. So an `exempt` rule is only safe once the MPC links program codes to authenticated submitter accounts. The same is true for a rule that routes a program to a less strict archive. Until then, an `exempt` rule means trust in anyone who can claim that code.
- **Real routing data.** The MPC must supply some data before those rules go live: the actual ATLAS obscodes, the ATLAS team program code(s), the archive horizon for each survey, and which archive each Rubin program code uses.
- **Recent data from others.** Some data are younger than the archive horizon and do not come from the survey team. For these, the example uses NOT_ACCEPTED with a resubmit date. The MPC may prefer a different action.
- **Receipt time.** Age rules use `received`, the time the submission was received. The caller passes it. By default it is the check time.

## Next steps, in order

1. Live verification of the DECam adapter (see above). Fix conventions if needed.
2. CCD-level footprints for DECam.
3. ADES PSV/XML and 80-column readers (`io/`, via the `iau-ades` package the repo already uses), and an annotated-ADES writer.
4. Done 2026-12-09: NSC fallback checked live (now through TAP), and CADC SSOIS added as a second W84 fallback.
5. Next authoritative adapters, one archive at a time. Candidates from the research: SBN CATCH for CSS/ATLAS/PS1 DR2, IRSA for ZTF, MAST for PS1 and Roman.
6. Contribution kit files (CONTRIBUTING.md, registry and fixture JSON schemas, PR template, REVIEWING.md, conformance CI) from the contribution-kit document.
7. Part B (signal check), then the holdout and validation tooling.

## Running

```bash
cd archcheck
uv sync --all-groups --locked
uv run pytest -m "not integration and not credentialed"    # 134 pass
uv run pytest -m integration                                # live; needs network
uv run ruff check . && uv run ruff format --check . && uv run mypy archcheck
```

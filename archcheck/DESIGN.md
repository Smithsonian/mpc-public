# archcheck design

This file states what archcheck does, the rules it follows, and how the code is
organised. Read it before changing the code. The rules in "Decided rules" are
MPC policy: do not change them without MPC approval.

The running list of loose ends is `TODO.md`.

How each archive behaves (time conventions, query quirks, what was checked
live) is written in each adapter's docstring and in the README of its test
cassettes, `tests/adapters/cassettes/<adapter>/README.md`. `ARCHIVES.md` lists
the registered archives in plain language.

## Goal and stages

The MPC wants to check large submissions that claim to be measured from public
archive images. AI agents often generate these submissions.

- **Part A (this code):** does the claimed exposure exist at that time and position?
- **Part B (later):** is there a source measured in a single exposure at that RA/Dec?
- Where an archive lets us look up each detection by the ID that the
  submitter quotes (ADES `obsSubID`), one lookup answers Parts A and B
  together. Such an adapter is a **detection source** (`lookup = "id"`).
  The first one is `rubin_ppdb`. See rule 14.
- Astrometric accuracy is a later stage. Duplicate checks are out of scope,
  because the MPC already does them.
- Linkage checks (number of nights, orbit fit) are not part of archcheck. The
  MPC runs them separately.

## Decided rules

1. **Verdicts.** PASS, REJECT, UNVERIFIED, NOT_ACCEPTED, EXEMPT, each with a
   reason code (see README).
2. **REJECT rule.** The official (authoritative) archive is the primary archive
   that holds the data. If it answers and the exposure is not there at check
   time, the result is REJECT. There is no allowance for ingest lag (the delay
   before new data appear in the archive). Data that are not yet in the
   official archive cannot have come from it.
3. **UNVERIFIED** is used only when the official archive cannot be asked. This
   means it is unreachable, the API fails, the credential fails, or the adapter
   fails in an unexpected way. The result carries a retry-after time. Outages
   never reject.
4. **Fallbacks** are copies and catalogues made from the archive, such as NSC,
   SSOIS, CATCH and ADAM. They are asked only while the official archive is
   down, and only to confirm. A MID match gives PASS. If a fallback finds
   nothing, this never counts. A fallback can only be wrong by giving a false
   PASS, so each fallback adapter must keep that risk small.
5. **NOT_ACCEPTED** is used when no public source with an adapter is registered
   for the obscode and date. Data that are not public are ignored. The
   responsibility is on submitters, who can contribute adapters. Some data are
   partly public, for example a Rubin release that several teams search. These
   are acceptable only if the owner gives the MPC a credential and a working
   adapter. Rejection is never final: data can be submitted again after a new
   adapter is added.
6. **Mid-time.** MPC times must be the UTC mid-time of the exposure. Archives
   give the start (or the mid-time) in their own time scale. For example, PS1
   and Rubin use TAI. The core converts times in one place only
   (`timing.py`). It flags times that match the exposure start (START_TIME, a
   common mistake of new submitters) or the end. It also gives a hint when an
   offset looks like TAI or TT.
7. **Edge margin.** A position within a small margin of a footprint edge counts
   as covered. The default is 10 arcsec (`Settings.edge_margin_deg`). It is
   the same for every obscode, because it is about how exact a footprint's
   edge is.
8. **Batching, and polite use of archives.** A submission can hold thousands of
   observations from one obscode. Group them by obscode, then night, then
   field. Send one bounded query per group. Split a query when its result is
   truncated. Thousands of single requests are a last resort.
9. **Adapters report, they never decide.** On failure they raise an error
   rather than return an empty result. They run bounded and rate-limited
   through the shared client, and only to their own `allowed_hosts`. They
   never touch secrets except through `self.credential()`.
10. **Secrets** come from the environment (`ARCHCHECK_<ADAPTER>_TOKEN`) or from
    a credentials file outside the repository, never from the repository. The
    code is public.
11. **Repository model.** Public code in Smithsonian/mpc-public, with the same
    layout as `wis`. Outside contributors fork and open pull requests. Only MPC
    staff merge. External code gets review by AI and by a human. The package
    name `archcheck` is a placeholder.
12. **Routing.** The choice of archive, or whether to check at all, depends on
    obscode + program code + observation date, not on the obscode alone.
    Examples:
    - ATLAS's own live submissions are exempt, because they cannot be in the
      archive yet. But anyone who submits ATLAS archive data is checked.
      Anything older than an archive horizon must be in the archive.
    - Rubin program code 1 may be checked against archive 1, and program code
      2 against archive 2.

    This is built as ordered `[[route]]` rules in `obscodes.toml`. The first
    match wins. The actions are `check`, `exempt` and `not_accepted`. A rule can
    have an absolute date window and a window on age at receipt. Every result
    records the matched rule in `route`. The ATLAS and Rubin cases are
    commented examples in the TOML, and they run as tests in
    `tests/unit/test_routing.py` with placeholder codes.
13. **No cache in the core.** The executor never reuses an answer between
    checks. An archive can add an exposure to a past window later, so an old
    empty answer could wrongly reject a resubmission. A fallback adapter may
    cache its own answers (SSOIS does), because a fallback can only confirm.
14. **Detection sources.** A detection source is asked for the detections
    whose IDs the submitters quote, in groups of IDs (200 for the PPDB), not
    by time and sky. Only the detection with the quoted ID can match an
    observation. It matches if the archive has not withdrawn it, its mid-time
    matches within the obscode's time tolerance, and the reported position
    lies within the obscode's detection tolerance of the archive's position
    (rule 15). If
    the detection source is authoritative and answers, no match gives
    REJECT / NO_DETECTION, and a match at the wrong time gives REJECT /
    TIME_MISMATCH. Routing rules can select observations by the start of
    their whole `obsSubID` (`sub_id_pattern`, a regular expression), so only
    IDs that the source can look up are sent to it. Rows of a trailed Rubin
    source (`obsSubID` ending in `-A` or `-B`) get NOT_ACCEPTED (rule
    `X05:ppdb-trailed`) until we know how to check them.
15. **Tolerances depend on the obscode** (decided 2026-12-10). Data from
    different telescopes differ greatly in precision, so one tolerance cannot
    fit all of them. `STATION_TOLERANCES` in `archcheck/config.py` gives, for
    each listed obscode, the time tolerance and the detection position
    tolerance. Any other obscode uses the defaults in `Settings` (1 s and
    1 arcsec). The first entry is Rubin LSSTCam (X05): **0.3 s and
    0.1 arcsec**. The 0.3 s is temporary (rule 16); the aim is 0.1 s. We expect to keep this as a standard lookup table that the
    MPC maintains, with one row for each obscode (and perhaps for each
    archive or data release). It will likely move out of the code into a
    versioned data file next to the registry.
16. **Rubin's reported time** (decided 2026-12-10). Submitters must report the
    correct time, and a time outside the tolerance is rejected. For Rubin
    detections the correct time that a submitter can get, and that the MPC
    can check, is `DiaSource.midpointMjdTai` converted from TAI to UTC. This
    is also what Rubin's own guidance for submitters requires
    (`lsst-ssp/sarc-guidance`, `RULES.md`). See "Open decisions" for Rubin's
    own submissions, which seem to use a different time.

    **TEMPORARY: the X05 time tolerance is 0.3 s, not 0.1 s** (decided
    2026-12-10, to make quicker progress). Rubin's own submissions seem to use
    a shutter-corrected time that differs from the visit mid-time by up to
    about 0.24 s. With 0.1 s, many of them would be rejected. With 0.3 s, both
    Rubin's own submissions and outside submissions that follow Rubin's
    guidance pass. What this costs:
    - a time that is wrong by up to 0.3 s also passes, so the check does not
      enforce the correct time to the precision the MPC wants;
    - a submitter who reports the visit mid-time and one who reports the
      corrected time both pass, so the MPC holds two kinds of time for X05.

    To remove this, return the X05 entry in `STATION_TOLERANCES` to 0.1 s once
    every submitter reports the same time, and check against that time. Most
    likely: Rubin publishes the corrected time for every detection (or its
    shutter model), Rubin's guidance asks every submitter for it, and the
    `rubin_ppdb` adapter reads it. The test
    `test_x05_uses_its_own_tolerances` must change with it.

## Components

| Piece | File | Notes |
| --- | --- | --- |
| Types, decisions, reasons | `archcheck/models.py` | pydantic v2. Records convert to JSON and back without loss. `Observation` checks RA, Dec and that its two times agree. |
| Mid-time and time scales | `archcheck/timing.py` | TAI arithmetic, leap-second safe. Converts many times in one call. |
| Footprint containment | `archcheck/footprint.py` | polygon (edges are great circles; safe when RA wraps past 0/360) and circle, signed distance to the edge |
| Registry and routing | `archcheck/registry/` | `obscodes.toml`: sources, plus ordered `[[route]]` rules. Validation checks that there is one authoritative source per rule and date range. |
| Planner | `archcheck/planner.py` | groups by obscode, then runs of times, then sky clusters. Windows are padded for the start-time search. |
| Executor | `archcheck/executor.py` | authoritative source first, fallbacks only on failure. Splits a query when the result is truncated. Any failure of a source gives UNVERIFIED. |
| Verdicts and roll-ups | `archcheck/verdicts.py` | the rules above |
| Public API | `archcheck/api.py`, `archcheck/tracklets.py` | `Checker.check_observation / check_tracklet / check_batch`; `make_tracklet` |
| Submission reader | `archcheck/submissions.py`, `archcheck/__main__.py` | reads ADES PSV, ADES XML and MPC 80-column files. `python -m archcheck FILE` checks a file. |
| Adapter base and HTTP | `archcheck/adapters/base.py` | rate limit, retries with Retry-After, timeouts, User-Agent, allowed hosts, error mapping, and the steps every adapter shares |
| TAP services | `archcheck/adapters/tap.py` | sends ADQL through the shared client; reads the VOTable answer with pyvo. Every TAP adapter asks for VOTable, so a full answer is reported by the service (OVERFLOW). |
| Adapters | `archcheck/adapters/*.py` | see the table below |
| Adapter template | `templates/adapter_template.py` | starting point for contributors |
| Tests | `tests/` | offline tests on recorded answers; `tests/adapters/test_common.py` runs the shared checks on every adapter. Live tests: `-m integration` (public archives) and `-m credentialed` (Rubin). |
| CI | `../.github/workflows/archcheck_pytest.yml` | path-filtered, no network, no secrets |

| Adapter | Obscode | Role | Status |
| --- | --- | --- | --- |
| `noirlab_archive` | W84 (DECam) | authoritative | active |
| `datalab_nsc` | W84 | fallback 1 | active |
| `cadc_ssois` | W84, 568 | fallback 2 (W84), fallback 1 (568) | active (W84), shadow (568) |
| `cadc_cfht` | 568 (CFHT MegaCam) | authoritative | shadow |
| `rubin_dp2` | X05 (Rubin LSSTCam, DP2 only) | authoritative | shadow |
| `rubin_ppdb` | X05 (Rubin LSSTCam, `LSST-AP-DS` detections) | authoritative detection source | shadow |

A source in `shadow` is not used. Its observations are NOT_ACCEPTED, so
nothing can be wrongly rejected.

## Before a shadow source becomes active

**CFHT MegaCam (568), `cadc_cfht` and `cadc_ssois`:**

1. Check `time_bounds_lower` against raw MegaCam headers (DATE-OBS, UTC-OBS,
   MJD-OBS, shutter keywords) for a few exposures, for example 1605920o,
   1605921o and 1605958o:
   `https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/data/pub/CFHT/<id>?fhead=true`.
2. Explain the 0.3 to 2.0 s differences between SSOIS mid-times and CADC
   start + exptime/2 for those exposures. Whole-second truncation explains at
   most 1 s.
3. Decide the time tolerance (MPC policy). Some CADC start times have only five
   decimals of a day (0.86 s), close to the 1 s tolerance. A per-source
   precision added to the tolerance would change `timing.py` and
   `verdicts.py`.

**Rubin DP2 (X05), `rubin_dp2`:**

1. The MPC issues a program code for DP2 data, and the `X05:dp2` rule is added
   to the registry (a commented example is there). Until then the rule
   `X05:other` makes every X05 observation NOT_ACCEPTED. Without an explicit
   rule, every X05 observation would be checked against DP2, and data from
   outside DP2 would be rejected.
2. The MPC gets a service token from Rubin.
3. The MPC decides how a program code tied to one team is protected (see
   "Open decisions").

**Rubin PPDB (X05), `rubin_ppdb`:**

1. The MPC gets a service token from Rubin (the same as for DP2).
2. The MPC tells Rubin submitters that every X05 observation must carry an
   `obsSubID`. Until then, an X05 observation without one, or with an ID of
   another kind, is NOT_ACCEPTED by the rule `X05:other`.
3. The MPC decides how to check Rubin's own submissions (see "Open
   decisions").

Real DP2 and PPDB rows are restricted, so the repository keeps only empty and
error answers and one synthetic answer for each. Tests on real rows read a private cassette
folder outside the repository and are skipped where it is absent.

## Known limitations

- **DECam footprint** is at exposure level: a 1.1 degree circle around the
  pointing centre. It ignores chip gaps and the hexagonal outline. So it can
  PASS a position in a chip gap or just outside a corner. It will not wrongly
  REJECT inside the field. Next step: CCD footprints from HDU records
  (`rectype=hdu`), which may exist only for processed `instcal` products.
- **RA wrap at NOIRLab:** the NOIRLab search takes one RA range. For regions
  that cross RA 0/360 the query has no RA limit. It is still bounded by time,
  Dec and the row limit.
- **Proprietary data:** archive metadata may list exposures that are still in
  their proprietary period. Part A treats them as existing. `release_date` is
  kept in `Exposure.extra`, for a policy decision later.
- **SSOIS fallback** answers for one point and gives no footprint. It gets one
  query for each reported position, so it confirms only the position it was
  asked about. Its mid-time is truncated to whole seconds, so it can miss the
  1 s tolerance. This loses a confirmation, but never causes a rejection. For
  DECam, SSOIS does not resolve images to a CCD, so a position in a chip gap
  may be reported as covered. While NOIRLab is down, an SSOIS answer can be
  large (about 7 MB for a deep field); agree a usage pattern with CADC before
  heavy use.
- **Program codes in 80-column files:** column 14 holds either a note or a
  program code. The reader treats it as the program code, so routing rules
  that name program codes should only be trusted for ADES input.
- There is no writer for annotated ADES yet.
- The defaults (1 s time tolerance, 10 arcsec margin, 6 h retry-after) are
  starting values. The MPC can tune them in `config.Settings`, and set
  them for each obscode in `config.STATION_TOLERANCES` (rule 15).

## Open decisions for the MPC

- **Submitters state their own program codes.** A submitter can type any
  program code. So an `exempt` rule is only safe once the MPC links program
  codes to authenticated submitter accounts. The same is true for a rule that
  routes a program to a less strict archive.
- **Real routing data.** Before the ATLAS and Rubin rules go live, the MPC must
  supply the actual ATLAS obscodes, the ATLAS team program code(s), the
  archive horizon for each survey, and which archive each Rubin program code
  uses.
- **Recent data from others.** Some data are younger than the archive horizon
  and do not come from the survey team. The example uses NOT_ACCEPTED with a
  resubmit date. The MPC may prefer a different action.
- **Rubin's own submissions use a different time.** `ppdb.SSObservation`
  holds the Rubin observations the MPC accepted. Its `midpointMjdTai` is
  corrected for the motion of the shutter across the focal plane, and differs
  from the visit mid-time by up to about 0.24 s. Rubin computes this in its own
  Solar System Processing (internal `ssp.*` tables, not offered through the
  PPDB TAP service). The PPDB `DiaSource` table, which outside submitters use
  and archcheck checks against, has only the visit mid-time. So with the
  0.1 s tolerance, many of Rubin's own submissions would be rejected as
  TIME_MISMATCH, and two submissions of one detection could carry different
  times. For now the X05 time tolerance is 0.3 s, so both pass (rule 16).
  This is a temporary measure. Possible ways forward: Rubin publishes the corrected time for every
  detection (or its shutter model), and both Rubin and outside submitters use
  it; or Rubin's own submissions are checked against the corrected time by a
  separate route. A route chosen by program code is only safe once program
  codes are tied to authenticated submitters (see above). This question is in
  the draft reply to Rubin.
- **Receipt time.** Age rules use `received`, the time the submission was
  received. The caller passes it. By default it is the check time.

## Next steps

The working list of tasks, open questions for outside groups and temporary
measures is `TODO.md`.

## Running

```bash
cd archcheck
uv sync --all-groups --locked
uv run pytest -m "not integration and not credentialed"    # offline
uv run pytest -m integration                                # live; needs network
uv run pytest -m credentialed                               # Rubin; needs a token
uv run ruff check . && uv run ruff format --check . && uv run mypy archcheck
```

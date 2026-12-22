# archcheck

archcheck checks observations submitted to the Minor Planet Center (MPC)
against the official archive for their observatory code (obscode).

**Status: first pass (0.1.0.dev0), Part A only. Every registered archive is
`testing`, so no observation is checked yet.**

For TESS, see the [research report](docs/tess-research.md), [validation plan](docs/tess-plan.md),
[working examples](docs/tess-usage.md), the [independent review](docs/tess-review.md) and the [validation record](docs/tess-validation.md). The C57 trial can only confirm a match, except that it rejects a positively identified wrong time (rule 17).
A separate experimental [single-image measurement](docs/tess-usage.md#measure-a-single-point-source)
returns fit diagnostics for review. It has no effect on decisions.

For Hubble (250), see the [image-check plan](docs/hst-image-plan.md). An
experimental trail measurement (`archcheck.imaging.measure_flc`) reads a
stamp from one `_flc` file at MAST and reports the best-fitting trail. It
also has no effect on decisions.

## What archcheck checks

For each reported observation, archcheck asks four questions.

1. **Exposure.** Does the official archive hold an exposure at the reported
   UTC mid-time?
2. **Coverage.** Does that exposure cover the reported position?
3. **Signal.** Is there a source at that position in that exposure?
4. **Transient.** Is that signal absent at the same position at other
   times? A star or galaxy is always there; a moving object is not.

archcheck must work in the same way for known objects and for new ones. A
new object has no orbit and no ephemeris, so no question may depend on
them: each uses only what was reported (the time, the position, and the
submitter's own tracklet, if there is one), and the archive.

Questions 1 and 2 are Part A. Question 3 is Part B. Question 4 is Part C.
Part C is needed only when Part B measured the image itself. A detection
catalogue made from difference images (for example the Rubin PPDB, whose
DiaSources are found after the static sky is subtracted) already answers
it. A catalogue of every source in single images does not. Like every
question, Part C never assumes which object it is, or how fast it moves:
a slow object, such as a distant TNO, can stay in one pixel for days, and
then looks static. So "not shown to be transient" is never evidence
against an observation. This version answers Part A only. A PASS from Part A shows that a matching exposure exists. It
does not show that the object was detected.

### What is built, and what is only planned

| Capability | Status |
| --- | --- |
| Exposure exists at the reported mid-time (question 1) | Built |
| Exposure covers the position: the whole field of view | Built |
| Exposure covers the position: one CCD (detector) | Built in the core. Some adapters give CCD footprints |
| Signal at the position (question 3) | Planned (Part B) |
| Stacked and trailed observations | Planned |

The planned policy for the planned parts is below. None of it is in the code
yet.

- **Stacked and trailed data.** archcheck checks measurements made on one
  exposure, where the source can be seen in that exposure. The submitter
  will label stacked or trailed data, and a labelled observation will get
  NOT_CHECKABLE. An observation that is not labelled is checked like any
  other, and can be rejected. Labelling it is the submitter's
  responsibility. Today an `Observation` has no such label, so every
  observation is checked.
- **A source that is too faint.** If the signal check finds no source, by a
  criterion that is written in the code and listed here, the result will be
  REJECT. No criterion is defined yet.

### How the questions can be answered

Archives differ, so any of these routes is acceptable. More can be added.
Where an archive offers more than one route, the cheaper one is preferred.
A catalogue lookup is cheaper than a cutout.

| Route | Answers | Status |
| --- | --- | --- |
| Exposure search (`exposure_search`). The archive returns exposures with footprints. | 1, 2 | In the core. First adapter: DECam (#122). |
| Position lookup (`position_lookup`). The archive lists the images that contain a position. | 1, 2 | First adapter: SSOIS (#122), fallback only. |
| Detection catalogue, asked by the ID that the submitter quotes (`detection_id`). | 1, 2, 3 | First adapter: Rubin PPDB (#119). |
| Detection catalogue, asked by position and time. | 3 | Planned. |
| Cutout of the image, then a measured peak. | 3 | Planned. |

Some sources answer both parts at once. A detection source looks up the
detection that the submitter quotes by ID (ADES `obsSubID`). If the
detection is there, at the reported position and mid-time, then both the
exposure and the measured source exist. The Rubin PPDB adapter
(`rubin_ppdb`) works this way.

## How one observation is checked

```mermaid
flowchart TD
    M[MPC processing, outside archcheck:<br/>decides whether to check the observation] -.-> A
    A[Observation:<br/>obscode, UTC mid-time, RA/Dec] --> R{Registry: an active official archive<br/>for this obscode and date?}
    R -- no --> NC([NOT_CHECKABLE: NO_ADAPTER / OUT_OF_COVERAGE /<br/>NOT_VALIDATED / UNSUPPORTED_ID])
    R -- yes --> AUTH[Ask the official archive]
    AUTH -- answered --> DEC{Exposure covering the position<br/>at the reported time?}
    DEC -- yes, at mid-time --> PASS([PASS: MID_MATCH])
    DEC -- yes, but the time is the<br/>start, the end, or another instant --> ALL1{Archive holds every<br/>telescope at this obscode?}
    DEC -- no --> ALL2{Archive holds every<br/>telescope at this obscode?}
    ALL1 -- yes --> REJ1([REJECT: START_TIME / END_TIME /<br/>TIME_MISMATCH])
    ALL2 -- yes --> REJ2([REJECT: NO_EXPOSURE])
    ALL1 -- no --> INC([UNVERIFIED: INCONCLUSIVE])
    ALL2 -- no --> INC
    AUTH -- unreachable, API error<br/>or credential failure --> FB[Ask every fallback, in priority order]
    FB --> FBD{Any fallback shows an exposure<br/>covering the position at mid-time?}
    FBD -- yes --> PASS2([PASS: MID_MATCH<br/>decided_by = first such fallback])
    FBD -- no --> UV([UNVERIFIED: SOURCE_DOWN /<br/>API_ERROR / CREDENTIAL_FAILED])
    style M stroke-dasharray: 5 5
```

The dashed box is the MPC's own processing. For an archive with
`can_reject=False`, both rejection paths give UNVERIFIED / INCONCLUSIVE,
except for a positively identified wrong time, which is still rejected
(rule 17).

## Decisions

| Decision | Reason | When |
| --- | --- | --- |
| PASS | MID_MATCH | An exposure covers the position and its UTC mid-time matches the reported time |
| REJECT | START_TIME, END_TIME | An exposure covers the position, but the reported time is its start or end |
| REJECT | TIME_MISMATCH | An exposure covers the position and was open at the reported time, but not at mid-time. For a detection source: the detection matches, but its mid-time does not |
| REJECT | NO_EXPOSURE | The official archive answered and has no covering exposure at that time |
| REJECT | NO_DETECTION | A detection source answered, but has no usable detection with the quoted ID at the reported position (not found, withdrawn, or too far away; the hint says which) |
| REJECT | SUPERSEDED_TIME | The reported time matches an earlier data release whose times the archive has since corrected. The hint (and `corrected_mid_utc`) give the correct time. See rule 17 |
| UNVERIFIED | INCONCLUSIVE | A search that can only confirm a match gave no confirmation, and found no positive evidence of a wrong time (rule 17); or the reported time falls within an image whose coverage is unknown (rule 18) |
| UNVERIFIED | SOURCE_DOWN, API_ERROR, CREDENTIAL_FAILED | The official archive could not be asked, and no fallback confirmed |
| UNVERIFIED | INCONCLUSIVE | The official archive does not hold every telescope at the site, and did not confirm (rule 2) |
| NOT_CHECKABLE | NO_ADAPTER | archcheck has no adapter for this obscode's archive yet. See [Contributing](#contributing). |
| NOT_CHECKABLE | OUT_OF_COVERAGE | The observation date is outside the dates the archive covers |
| NOT_CHECKABLE | NOT_VALIDATED | The adapter is built but not yet validated (status `testing`) |
| NOT_CHECKABLE | UNSUPPORTED_ID | The archive can look up only some forms of `obsSubID`, and this one is not supported (for example a Rubin trailed-source row) |

A REJECT gets a hint when the time offset looks like TAI or TT instead of
UTC. A tracklet (a short series of observations of one object) passes only
if every observation in it passes. It is rejected if any observation is
rejected. Otherwise it is UNVERIFIED if any observation is UNVERIFIED, so
that the retry is not lost, and NOT_CHECKABLE if not.

## Rules

These rules are MPC policy. Do not change them without MPC approval. The
code that applies them is `archcheck/verdicts.py`.

1. **Decisions.** archcheck gives only the four decisions above.
2. **Only the official archive rejects.** The official (authoritative)
   archive is the primary archive that holds the data. If it answers and has
   no matching exposure, the result is REJECT unless the adapter can
   only confirm matches. The TESS index can miss releases, so that
   trial gives UNVERIFIED in this case. There is no allowance for
   ingest lag (the delay before new data appear in the archive). A REJECT
   needs an answer that is complete, has only usable rows, and gives exact
   times. Any doubt about the answer gives UNVERIFIED instead (rule 3).
   An archive rejects only if its registry entry says that it holds every
   telescope that reports under the obscode (`covers_all_telescopes`). At a
   shared site, such as 568 (Maunakea), it does not. Then a result that would
   be REJECT is UNVERIFIED / INCONCLUSIVE, with the same hint.
3. **Outages never reject.** UNVERIFIED is used when the official archive
   cannot be asked, or the adapter fails in any way. This includes a
   bad row in an answer, and two rows for the same exposure and CCD that
   disagree on its time, exposure time or footprint. The result carries a
   retry-after time. A source that refuses the credential is not asked
   again in the same batch. Nor is a source that is down
   (`SourceUnavailable`, for example a timeout) for the second time in the
   batch. A single timeout fails only its own group. (UNVERIFIED /
   INCONCLUSIVE at a shared site, rule 2, is not an outage: it has no
   retry-after time.)
4. **Fallbacks only confirm.** A fallback is a copy or an index made from the
   archive. It is asked only while the official archive cannot be asked. A
   MID match from it gives PASS. If it finds nothing, that proves nothing.
   Some fallbacks cut their times, for example to whole seconds
   (`Exposure.time_resolution_s`). Such a fallback confirms only if the
   reported time matches every possible true mid-time. When a fallback is
   asked once per position, a failed query loses only that position's
   evidence.
5. **NOT_CHECKABLE is never a rejection.** It means no active official
   archive covers the obscode and date.
6. **Times are the UTC mid-time of the exposure.** All time conversion is in
   `archcheck/timing.py`. A time difference equal to the tolerance counts as
   a match (with a 10 microsecond allowance for rounding). A time that does
   not exist, for example 09:58:99, or 23:59:60 on a day without a leap
   second, is refused. In an archive's answer it gives UNVERIFIED.
7. **Edge margin.** A position within 10 arcsec of a footprint edge counts as
   covered (`Settings.edge_margin_deg`). The query region is padded by the
   same margin, so the archive also returns such exposures. Polygon
   footprints that cannot be used (for example with crossing edges, two
   corners less than 1 arcsec apart, or wider than 10 degrees) are refused,
   which gives UNVERIFIED. Each result records `coverage_level`: `field` if
   the footprint is the whole field of view (so a position in a gap between
   CCDs counts as covered), or `detector` if it is one CCD.
8. **Few, bounded queries.** Observations are grouped by obscode, night and
   field. Each query is bounded by time, sky region and a row limit. The
   padded time window fits within the adapter's `max_window_days`. A
   fallback with smaller limits is asked once per piece. A query whose
   answer is cut off is split. All fallbacks together make at most 200
   queries in one batch (`Settings.max_fallback_calls`). After that, no
   fallback is asked, and the remaining observations stay UNVERIFIED.
9. **Adapters report; the core decides.** See [AGENTS.md](AGENTS.md).
10. **Secrets** come from `ARCHCHECK_<ADAPTER>_TOKEN` or from
    `~/.config/archcheck/credentials.toml`, never from the repository.
11. **Repository model.** Public code, with the same layout as `wis`. Outside
    contributors open pull requests. Only MPC staff merge.
12. **archcheck checks; the MPC decides what to check.** archcheck checks
    every observation that it can. Whether an observation *should* be checked
    (for example a survey's own live data, which cannot be in its archive
    yet) is MPC policy. MPC processing decides it before it calls archcheck.
    This includes waiting until the archive has ingested the night (ingest
    lag), and data that an archive hides during a proprietary period.
    archcheck does not use the program code.
13. **No cache in the core.** An archive can add an exposure later, so an old
    empty answer could wrongly reject a resubmission.
14. **Detection sources.** A detection source is asked by ID, in groups of IDs
    (200 for the PPDB), not by time and sky. Only the detection with the
    quoted ID can match, and only if the archive has not withdrawn it, its
    mid-time matches, and the reported position is within the obscode's
    detection tolerance (rule 15). Otherwise the result is REJECT /
    NO_DETECTION, or TIME_MISMATCH if only the time is wrong. A registry
    source can have a `sub_id_pattern`, a regular expression that the whole
    `obsSubID` must match. Other observations get NOT_CHECKABLE /
    UNSUPPORTED_ID.
15. **Tolerances depend on the obscode.** `STATION_TOLERANCES` in
    `archcheck/config.py` gives the time tolerance and the detection position
    tolerance for each listed obscode. Every other obscode uses the defaults
    in `Settings` (1 s and 1 arcsec). The edge margin (rule 7) is the same for
    every obscode. X05 (Rubin LSSTCam) uses 0.1 arcsec and, for now, 0.3 s.
16. **Rubin's reported time** is `DiaSource.midpointMjdTai`, converted from
    TAI to UTC, as Rubin's guidance for submitters requires. The X05 time
    tolerance is **temporarily 0.3 s instead of 0.1 s**, because Rubin's own
    submissions seem to use a shutter-corrected time that differs by up to
    about 0.24 s. `TODO.md` says what this costs and when to undo it.
17. **A wrong time is rejected, with the correct time in the message.**
    (Decided 13 December 2026.) The MPC does not correct submissions. If
    the reported time is wrong, the observation is rejected, and the hint
    tells the submitter the correct time when the evidence shows it. The
    submitter can then send a corrected observation. Three cases are
    *positive evidence* of a wrong time: the reported time matches a known
    wrong point of a real image that covers the position.

    1. *Start or end instead of mid-time* (START_TIME, END_TIME).
    2. *A time-scale mistake* (TIME_MISMATCH, with a hint naming TAI or TT):
       the reported time is the image mid-time shifted by TAI − UTC or
       TT − UTC, and lies inside the image.
    3. *A superseded data release* (SUPERSEDED_TIME): the reported time
       matches the mid-time of the image in an earlier data release, whose
       times the archive has since corrected.

    The hint gives the correct mid-time: of the image itself in cases 1 and
    2, and of the same image in the archive's current release in case 3.

    *Sources that can only confirm.* An archive index marked
    `can_reject=False` (such as TESScut, for C57) can miss exposures or
    releases, so not finding a match is only UNVERIFIED / INCONCLUSIVE. But
    it still rejects positive evidence of a wrong time, because a missed
    exposure cannot make such a time right: the time lies inside, or at the
    edge of, an image that was found, and one detector cannot take two
    images at once. A time-scale offset that falls *outside* the image found
    is not rejected by such a source, since a missed image could hold that
    time; the hint still names the likely mistake.

    *Superseded releases: why this case exists.* archcheck checks a report
    against the archive because we assume the archive is right. Sometimes
    an archive finds that it was wrong, and reprocesses its data. A report
    measured from the old release then agrees with the old, wrong time.
    The example that led to this rule is TESS (C57). NASA found that TESS
    times in Sectors 1-19 were first released about 2 s too late (an
    off-by-one error in ground software, and in Sectors 1-6 a drift in the
    clock model), and corrected them in reprocessed releases (TESS Data
    Release Notes 27, 30 and 42). Reports of (3176) Paolicchi made in 2018
    match the first release to about 1 ms, and are about 2 s later than the
    corrected time. `docs/tess-review.md`, section 2.2, gives the evidence.

    *How superseded images are used.* The current release is the
    reference, and only a match with it gives PASS. An adapter may also
    return images from a superseded release, marked `superseded`, with
    `superseded_by` naming the same image in the current release. They are
    used only to explain a report that the current release does not pass,
    and a fallback cannot confirm with them.

    *Why not PASS.* The reported time is wrong by the archive's own
    account.

    *Why not a wider time tolerance.* It would pass the wrong time without
    saying so, and it would pass other errors of the same size.

    *Why not "reject" without saying more.* The submitter used the time the
    archive published, so the message names the release and gives the
    corrected time. The correction is not one fixed number (for TESS it
    depends on camera and CCD, and changed within Sector 1), so it comes
    from the current release of the same image.

    *Limits.* A superseded image is found only if the archive still serves
    it and the adapter reads it (for TESS: the `s00NN_original` directories,
    for Sectors 1-6 and 8-19). Otherwise the result is what the current
    release alone gives. The current release is trusted as the correct
    time; for TESS, NASA states an accuracy of ±50 ms. A wrong time that is
    within the time tolerance of the current mid-time still passes (for
    TESS, possibly some 0.5-1 s errors in cameras 2 and 4; see MPC Jira
    MPC-3915).
18. **An image whose coverage is unknown never decides.** (Agreed 13
    December 2026.) Sometimes the archive holds an image but its header
    does not say where it points: for TESS, some images next to a data gap
    have no sky WCS (validation A2, `docs/tess-validation.md`). The adapter
    returns such an image with coverage `unknown`, and the result's
    `answers.coverage` is empty (no answer). It is not an error of
    the archive, so it does not stop the check of other images.

    - It never confirms a position, and never shows that a position is
      not covered.
    - If the reported time falls within it (mid-time, start, end or in
      between) and nothing else gives PASS, the result is UNVERIFIED /
      INCONCLUSIVE, and the hint names the image. Before, an observation
      at that time could be rejected as NO_EXPOSURE by a source that can
      reject.
    - Positive evidence of a wrong time (rule 17) from an image that does
      cover the position is still rejected. Detectors do not overlap, so
      another image at the same time cannot hold the position.
    - Otherwise the image is ignored.

    A header that gives a sky WCS which is incomplete or invalid is still
    an archive error (API_ERROR): it may point somewhere wrong.

## Which archive is asked

The registry, `archcheck/registry/obscodes.toml`, lists the archives
(sources) for each obscode:

- one **authoritative** source (priority 0), whose answer decides, and
  optional **fallbacks** (priority 1, 2, ...);
- the **status** of each: `active` (used) or `testing` (built, but not yet
  validated, and never asked);
- the **coverage** of each: the observation dates the archive can hold.

While the official archive is down, every fallback is asked. The first one
that confirms, in priority order, is named in `decided_by`. So the order does
not change whether an observation passes. To argue for a different order,
open an issue. Give the obscode, the sources and the reason: footprint
precision, time precision, freshness, reliability, or cost to the service.

A `testing` source is never asked. To try one without acting on it, pass
your own copy of the registry to `Checker(registry=...)`, with that source
set to `active`.

**Shadow mode before `active`.** Every source runs in shadow mode before it
is set to `active`: it is run on past and incoming submissions, and its
results are recorded but not acted on. This measures how often it wrongly
rejects, how often it gives UNVERIFIED, the time offsets, and the results
near CCD edges and in chip gaps.

Registered archives (the registry has the details; each adapter's docstring
and its cassette README say how the service behaves):

| Obscode | Source | Role | Footprint | Status |
| --- | --- | --- | --- | --- |
| W84 (DECam) | NOIRLab Astro Data Archive (`noirlab_archive`) | authoritative | exposure (field circle) | testing |
| W84 (DECam) | Data Lab NSC DR2 image table (not its detection catalogue), through TAP (`datalab_nsc`) | fallback 1 | each CCD's four corners | testing |
| W84 (DECam) | CADC SSOIS (`cadc_ssois`) | fallback 2 | none: SSOIS tests containment itself | testing |
| T14 (CFHT MegaCam) | CADC TAP, CAOM tables (`cadc_cfht`) | authoritative | mosaic outline polygon | testing |
| C57 (TESS) | MAST calibrated SPOC FFIs (`mast_tess`) | authoritative, confirmation only | image WCS and active pixels | testing |
| X05 (Rubin LSSTCam) | Rubin PPDB, `ppdb.DiaSource` by `obsSubID` (`rubin_ppdb`; needs a Rubin token) | authoritative detection source | the detection's own position | testing |
| 250 (Hubble Space Telescope) | MAST ObsCore, through TAP (`mast_hst`) | authoritative | each CCD's polygon | testing |

Every source stays `testing` until there is a reviewed validation record and
a period in shadow mode (see `TODO.md`). T14 is CFHT alone, so CADC can
reject a T14 observation (rule 2). CFHT observations must be reported under
T14. The older code 568 covers all of Maunakea; the MPC refuses CFHT
observations reported under it before archcheck is called (rule 12), so 568
has no source here and is NOT_CHECKABLE / NO_ADAPTER. T14 has no fallback,
because SSOIS's MegaCam times are not reliable enough.

Known limit: `cadc_cfht` asks CADC only for MegaCam (CADC's instrument name
`MegaPrime`). A real T14 observation from another CFHT camera, such as WIRCam
or SITELLE, gets REJECT / NO_EXPOSURE. WIRCam cannot simply be added: a raw
WIRCam file holds several separate exposures (for example five of 5 s over
55 s), and CADC's one row for it gives neither their times nor the span.
See `TODO.md`, section 2.

250 is Hubble alone. `mast_hst` asks MAST for single calibrated exposures
(calibration level 2) from ACS/WFC and WFC3/UVIS, the two Hubble cameras
most used for asteroids. It leaves out associations and Hubble Advanced
Products. Coverage starts on 2002-03-01, when ACS was installed. The adapter
can confirm an observation but cannot reject one, because it does not ask
for Hubble's other cameras (`covers_all_telescopes = false`). MAST also gives
only one polygon for each WFC3/UVIS exposure, so a position on the other
WFC3/UVIS CCD is not covered. See `TODO.md`, sections 2 and 6.

X05 waits until the MPC has a Rubin service token and has told Rubin
submitters that X05 observations must carry an `obsSubID`. Only
`LSST-AP-DS-` IDs can be looked up. Real PPDB rows are restricted, so their
tests read a private folder outside the repository.

## Use

```python
from archcheck import Checker, make_tracklet

checker = Checker()

# one observation (an ISO time, for example an ADES obsTime, or an MJD)
r = checker.check_observation("W84", "2019-03-05T03:13:15.1Z", 150.1234, -12.3456)
print(r.decision, r.reason, r.hint, r.match)

# one tracklet, or many (one archive call per night and field)
times = ["2019-03-05T03:13:15.1Z", "2019-03-05T03:28:40.7Z"]
trk1 = make_tracklet(
    "W84",
    times,
    [150.1234, 150.1301],
    [-12.3456, -12.3477],
    tracklet_id="trk1",
    submission_id="sub1",
)
trk2 = make_tracklet(
    "W84",
    times,
    [151.0002, 151.0050],
    [-11.9001, -11.8990],
    tracklet_id="trk2",
    submission_id="sub1",
)
batch = checker.check_batch([trk1, trk2])
print(batch.counts, batch.n_archive_calls)
```

Results are pydantic models. `result.model_dump_json()` gives the record to
store. Each result records what was checked and how: the reported time and
position, the tolerances, and the query window and region. So a stored result
can be read without the submission. `answers` says which source decided, by
which route, and how it answered each question: is there an exposure at the
reported mid-time, does an exposure cover the position, and (for a detection
source) did the archive measure a source there.

To check an ADES submission file (PSV or XML) from the command line:

```bash
archcheck SUBMISSION [--submission-id ID] [--json] [--registry FILE]
```

The reader is for the command line and for tests. archcheck reads only ADES,
not the MPC 80-column format. In production, MPC software reads submissions
itself and passes tracklets to `Checker`.
The reading of ADES is to move to the `iau-ades` package once it can read
and validate ADES in memory
([IAU-ADES/ADES-Master#103](https://github.com/IAU-ADES/ADES-Master/issues/103);
see `TODO.md`).

## Known limitations

- Archive metadata may list exposures still in their proprietary period.
  Part A treats them as existing.
- Matching is done in Python, one observation at a time. A very large
  submission against a dense survey night is slow (see `TODO.md`).
- An answer from an archive that has not yet received all of a night's data
  can reject (`TODO.md`, decisions).
- There is no writer for annotated ADES yet.
- The defaults (1 s time tolerance, 10 arcsec margin, 6 h retry-after, 200
  fallback queries per batch) are starting values, set in
  `archcheck/config.py` (rule 15 for each obscode).
- A `field` coverage level can pass a position that falls in a gap between
  CCDs.
- **DECam (W84) footprints** are a 1.1-degree circle around the pointing
  centre (`coverage_level` `field`). So the official archive answers
  question 2 (coverage) only for the whole field, not for one CCD. A
  position in a chip gap or just outside a corner can PASS. A position on a
  CCD is never wrongly rejected, provided that the circle, centred on the
  raw header pointing, holds every CCD. So the pointing error counts too.
  This must be measured before W84 is set to `active` (`TODO.md`, DECam
  activation checklist). CCD footprints are needed before a signal check
  can look at the right CCD.
- **NOIRLab regions that cross RA 0/360** have no RA limit in the query. They
  are still bounded by time, Dec and the row limit.
- **SSOIS** (a W84 fallback) gives mid-times cut to whole seconds, and no
  footprint. So it confirms only when the reported time matches every
  possible true mid-time. It can miss a confirmation, but it never rejects.

## Development

```bash
cd archcheck
uv sync --all-groups --locked
uv run pytest -m "not integration and not credentialed"   # offline
uv run pytest -m integration                               # live archives
uv run pytest -m credentialed                              # Rubin; needs a token
uv run ruff check . && uv run ruff format --check . && uv run mypy archcheck
cd .. && uv run --project archcheck pre-commit install -c archcheck/.pre-commit-config.yaml
```

## Contributing

- **Write an adapter.** An adapter is the code that asks one archive. Start
  from `templates/adapter_template.py` and read [AGENTS.md](AGENTS.md)
  ("Hard rules for adapters"). Register it in
  `obscodes.toml` with `status = "testing"`. MPC staff set it to `active`
  once it has been validated and has run in shadow mode.
- **Supply a fixture.** Each adapter needs real exposures, checked against
  the live archive. Never invent one.
- **Report archive behaviour** you have seen: outages, lag, or the meaning
  of fields.

Archives we would like adapters for (from the MPC's survey, December 2026;
check the obscodes again before you register an adapter):

| Survey (obscodes) | Proposed official source | Proposed fallbacks | Notes |
| --- | --- | --- | --- |
| Catalina Sky Survey (703, G96, I52, V06, V00) | PDS SBN CSS bundle | SBN CATCH | archived nightly |
| ATLAS (T05, T08, W68, M22) | PDS SBN ATLAS bundle | SBN CATCH; ADAM | |
| Pan-STARRS1 (F51) | MAST PS1 DR2 | SBN CATCH; CADC SSOIS | 2009 to 2015 only; warp times are TAI |
| ZTF (I41) | IRSA | ADAM | check whether `obsjd` is the exposure start |
| Roman (obscode to confirm) | MAST | none yet | commissioning data public since Dec 8 2026 |
| SkyMapper (Q55) | SkyMapper DR4 | MAST DR4 mirror; ADAM | |
| ESO: VST/OmegaCAM, VISTA (309) | ESO TAP | | |
| WISE/NEOWISE (C51) | IRSA | | static final release |
| MAST: HST, JWST (250, 274) | MAST CAOM/ObsCore TAP | | HST (250) now has an adapter (`mast_hst`, ACS/WFC and WFC3/UVIS) |
| Gaia DR4 (258) | `sso_observation` table | | a table lookup, not an exposure search |

For some surveys we found no public archive of single exposures: LS4, GOTO,
WFST, BlackGEM, KMTNet, LINEAR, MOA, Subaru HSC and Tomo-e. They cannot be
checked until their teams publish one, or give the MPC a credential and an
adapter.

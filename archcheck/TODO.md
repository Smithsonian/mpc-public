# archcheck: running to-do list and open questions

This is the working list of loose ends. Keep it short and current:

- Tick an item when it is done, and move it to "Done" with the date and the
  commit or pull request.
- Add an item as soon as a loose end appears, with the date.
- The rules are in `README.md`. This file says what is still to do, and
  what we are waiting for.
- Do not put secrets, personal details or private links here. The code is
  public.

Last reviewed: 2026-12-14.

## 1. Now: get the branches merged

The draft pull requests form a stack. Each one is built on the one before
it, so review and merge them in this order. When one is merged, the base of
the next changes to `main`.

1. #117 `archcheck/part-a`: the core. No archive is registered in it.
2. #122 `archcheck/decam`: DECam (W84), with NSC and SSOIS as fallbacks.
3. #120 `archcheck/reader`: the submission reader.
4. #118 `archcheck/cfht-rubin`: CFHT MegaCam (T14). The branch name is older
   than the split of 2026-12-11; the branch now holds only CFHT.
5. #119 `archcheck/rubin`: the Rubin PPDB lookup by `obsSubID`, detection
   sources, and tolerances for each obscode.
6. #128 `archcheck/evidence`: separate records for each kind of archive
   answer.
7. On top of #128, each separate: #123 `archcheck/rubin-dp2` (Rubin DP2),
   #125 `archcheck/roman` (Roman WFI, 289), and #126 `archcheck/tess-a`
   (TESS, C57, Part A), then #127 `archcheck/tess-b` (TESS Part B).
   **#123 may not be needed at all.** Do not merge it until Rubin has
   answered the DP2 question in section 3.

- [ ] Review and merge the pull requests in that order. Hold #123 (see
      above).
- [ ] The live NSC test failed now and then (2026-12-10 and 2026-12-11), and
      passed when run again. It already skips when Data Lab is unavailable, so
      it was another error. Record the message the next time, and decide
      whether that error should count as SourceUnavailable.
- [ ] Add the live tests (`-m integration`) to a scheduled CI job, without
      secrets. The `credentialed` tests need an MPC token first.
- [ ] Records for routes 4 and 5 (a detection catalogue asked by position
      and time, and a measured peak in a cutout) when the first adapter for
      each is built. Routes 1 to 3 have their records (`Coverage`,
      `Detection`, `models.Route`) since 2026-12-13. The executor still
      keeps a position lookup's answer with the observations it was asked
      for (review N1).
- [ ] Signal check (review D14, decided 2026-12-12): data that are too
      faint are rejected. If a signal route finds no source, by its
      criterion, the result is REJECT. Each criterion must be written and
      tested in the code, and listed in README.md, before its route is
      used. None is defined yet. Measure its wrong rejections on
      known-good observations before any such REJECT is acted on.
      An archive that answers only questions 1 and 2 (routes 1 and 2)
      needs route 4 or 5 for question 3.
- [ ] Stacked and trailed data (review D4, decided 2026-12-12): not
      checked in this phase. The submitter must label such data. An
      observation that is explicitly labelled as stacked or as trailed
      gets NOT_CHECKABLE, with its own reason. Data without a label are
      tested as standard observations, and can be rejected. Still to
      decide: how the label reaches archcheck (a flag on `Observation`,
      or MPC processing sets such observations aside first). Add to the
      START_TIME and END_TIME hint: a trail-end measurement must be
      labelled as trailed. Possible later step for trails: a relaxed
      check (the exposure exists, covers the position and was open at the
      reported time; no signal check).
- [ ] Before #119 is merged: `SourceAttempt.detail` keeps raw error text,
      including up to 200 characters of an HTTP error body. Remove anything
      that could hold a secret before a credentialed archive is used
      (review, 2026-12-12).

## 2. Before each testing source becomes active

DECam (W84), added by #122 (review, 2026-12-13):

- [ ] Show that the 1.1-degree circle holds every CCD. The circle is
      centred on the raw file's `ra_center` and `dec_center`, which is the
      telescope's pointing from the header, not an astrometric solution.
      So the check must cover the pointing error too. Over many exposures
      from 2012 to now, measure the distance from NOIRLab's `ra_center`
      and `dec_center` to the farthest CCD corner given by NSC (whose
      corners come from a WCS solution). Report the largest value, not the
      typical one. If it comes near 1.1 degrees minus the 10 arcsec margin,
      increase `FOV_RADIUS_DEG`. A corner outside the circle would reject
      real data as NO_EXPOSURE (review of #122, 2026-12-14).
- [ ] Show that the NOIRLab search misses no science exposure. The server
      returns only rows with `obs_type` exactly `object` and with
      `dateobs_center`, `ra_center` and `dec_center` set. A raw DECam
      science exposure that fails one of these is never returned, so its
      observations would get REJECT / NO_EXPOSURE, and the row checks
      cannot see it. Count raw DECam files since 2012-09 with each of these
      fields missing, and list every `obs_type` value with its count
      (review of #122, 2026-12-14).
- [ ] Check the NSC `instrument_name` and `telescope` values live, and add
      a DECam condition to the NSC query, for example
      `access_url LIKE '%siaRef=c4d_%'`. Today one Mosaic3 or 90Prime CCD
      in the box makes the whole NSC query an API error (possible near Dec
      +30). Each row is also checked by its file name (`c4d_`). Data Lab
      was down when we tried on 2026-12-13.
- [ ] Set the NSC `coverage_end` to the date of the last NSC DR2 exposure
      (thought to be 2019-11-16), checked live. Then NSC is not asked about
      later nights, where it cannot help (review of #122, 2026-12-14).
- [ ] Check whether the NOIRLab archive lists exposures that are still in
      their proprietary period. If it hides them, a team's own observations
      would get REJECT / NO_EXPOSURE, so MPC processing must hold them back
      (rule 12). Review of #117, 2026-12-14.
- [ ] Run the live tests (`-m integration`) for all three sources.
- [ ] Write the validation record: the number of known-good observations
      tested; how many were wrongly rejected, and how many were
      UNVERIFIED; the distribution of time offsets; positions near CCD
      edges and in chip gaps; behaviour during outages; ingest delay; and
      the load on each archive.
- [ ] Run in shadow mode for a period: record the results, but do not act
      on them.
- [ ] During shadow mode, ask all three sources about the same sample of
      published observations, including times when NOIRLab answers. Count
      how often they disagree on whether an exposure exists, on its
      mid-time and on coverage. Look first at cases where NOIRLab would
      reject an observation that NSC places on a CCD (review of #122,
      2026-12-14).
- [ ] Check SSOIS's DECam mid-times against NOIRLab on a large sample, not
      just a few exposures: its MegaCam times break the whole-second rule
      (review of #118, 2026-12-14). The comparison above can do this.
- [ ] Decide the two section 5 items that change how often W84 rejects:
      recent data (ingest lag), and exposures in their proprietary period.

CFHT (T14), `cadc_cfht` (no fallback):

- [ ] Known limit (decided 2026-12-16): only MegaCam (`MegaPrime`) is asked
      for, yet T14 can reject. So a real T14 observation from WIRCam or
      SITELLE gets REJECT / NO_EXPOSURE. Fix before T14 is active, or accept
      in writing. Options: (a) ask for every CFHT instrument and give
      UNVERIFIED when a non-MegaCam frame covers the position and time;
      (b) time each WIRCam slice from its raw header (`SLDATE01`..,
      `NEXP`; check whether SLDATE marks the reset or the first read).
      Raw 1605992o and 1605994o: five 5 s slices about 11.25 s apart over
      55 s, while CADC gives `time_exposure` 5 s and a 25 s time span.
      CADC holds 38 CFHT instrument names (most older or spectrographs);
      find which imagers were in use after 2003.

- [x] Check `time_bounds_lower` against raw MegaCam headers for 1605920o,
      1605921o and 1605958o (2026-12-14; see the cassette README).
- [ ] Check the times on more exposures, across the years 2003 to now, and
      that `time_exposure` equals `EXPTIME` for long exposures.
- [ ] Run the live test (`-m integration`), write the validation record and
      run in shadow mode, as for W84.
- [ ] Before SSOIS is ever a fallback for T14: ask CADC how SSOIS makes its
      MegaCam mid-times (up to 2 s earlier than the raw headers). A review of
      #118 found 38 of 96 science exposures outside SSOIS's whole-second
      interval. SSOIS also lists flats and other non-sky frames, which
      `cadc_cfht` leaves out. (This is the only open item on it; section 3
      points here.)

Rubin DP2 (X05): its adapter is in #123, which is on hold (section 1).

Rubin PPDB (X05), `rubin_ppdb`:

- [ ] The MPC gets a Rubin service token.
- [ ] The MPC tells Rubin submitters that every X05 observation must carry an
      `obsSubID`.
- [ ] Decide how to check trailed sources (`obsSubID` ending in `-A` or `-B`).
      Until then they are NOT_CHECKABLE / UNSUPPORTED_ID, because the PPDB
      entry's `sub_id_pattern` does not match them. Waiting for Rubin
      (section 3).

Roman WFI (289), `mast_roman_wfi` (written 2026-12-12 from STScI's
documentation, then checked against the live service the same day; the
cassette README lists what it showed):

- [ ] Decide what the reported time means for Roman, and its tolerance
      (sections 4 and 5). The adapter takes the middle of the archive's
      start and end times. The other candidates are 1.58 s from it.
- [ ] Find out when a row first appears after an exposure, and whether
      `s_region` is filled then. Only commissioning data could be seen.
- [ ] Decide what to do about recent data. Prompt products reach MAST one to
      two days after the exposure, plus the time for downlink. Until then an
      observation gets REJECT / NO_EXPOSURE (section 5, recent data).

Development credentials:

- [ ] Replace the personal Rubin token used in development with an MPC
      service token before it expires (in March 2027).

Hubble (250), `mast_hst` (2026-12-22):

- [ ] Compare `t_min` and `t_exptime` with `EXPSTART`, `EXPEND` and
      `EXPTIME` on a sample of exposures across years and both instruments
      (ACS/WFC and WFC3/UVIS), including CR-split and interrupted exposures,
      where `EXPEND - EXPSTART` can differ from `EXPTIME` by more than 1 s.
      So far only 2 exposures from one visit have been checked.
- [ ] Before 250 may reject: count HST `calib_level = 2` rows in
      `ivoa.obscore` with NULL `s_ra` or `s_dec` (ACS/WFC, WFC3/UVIS),
      because the query would miss them without any error.
- [ ] Before 250 may reject: for some ACS/WFC exposures, `s_ra` and `s_dec`
      are not the centre of the field. In `jfcpaoatq` (2025-06-22, IC 1613,
      a parallel exposure) they are 16.0854, 2.0579, about 0.17 degrees from
      its CCDs. The search box on `s_ra` and `s_dec` (`FIELD_REACH_DEG`) then
      does not return the exposure, with no error. Find out how common this
      is, and how to select on the footprint instead.
- [ ] Before 250 may reject: MAST gives only one polygon for each WFC3/UVIS
      exposure, even for a full frame with two CCDs (seen in every one of 858
      exposures sampled, 2016 to 2023; in `idj554c5q` it is the CCD with
      `CCDCHIP = 2`). A position on the other CCD is then not covered, and
      would get NO_EXPOSURE. Find out from MAST whether this is intended, or
      add the second CCD from another source.

## 3. Questions for outside groups

Rubin (draft reply to Mario Jurić, kept outside the repository; not yet sent):

- [ ] Time: do Rubin's own submissions use the shutter-corrected time? Can
      Rubin publish the corrected time for every DiaSource, or its shutter
      model, so that every submitter reports the same time? This decides when
      the temporary 0.3 s ends (section 4).
- [ ] Trailed sources: what do the `-A` and `-B` rows mean? Which time and
      position does each row carry, and how should they be checked against
      `ppdb.DiaSource`?
- [ ] Is `exposureTime` meant to be empty in `ppdb.DiaSource`?
- [ ] Withdrawn detections: what should happen to observations the MPC
      already accepted when Rubin withdraws the detection?
- [ ] Is there a table for the other `obsSubID` kinds (`AP-S`, `NV-S`,
      `RFL-DS`, `pDP1-DS`, `pDP2-DS`)? If not, could Rubin offer a small
      lookup service?
- [ ] DP2: does a `pDP2-DS` ID name a DiaSource in DP2, and can it be looked
      up? DP2 holds only some visits, so a DP2 check is safe only for data
      marked as coming from DP2. If `pDP2-DS` IDs can be looked up, DP2
      becomes a lookup by ID like the PPDB, and the time-and-sky adapter in
      #123 is not needed. If DP2 data are rare, no DP2 check may be needed
      at all; then close #123.
- [ ] A Rubin service token for the MPC.
- [ ] Signatures: which claims the service uses and what each means; whether
      a file approved by a reviewer gets different claims; a separate
      `detections-in-db` claim; the checker version as a signed attribute;
      where the key list is published, and how keys are retired.
- [ ] The checker adds error floors to `rmsRA`, `rmsDec` and `rmsMag`. Could
      signed files keep the published values, with the floors in an
      attribute?
- [ ] The example `obsSubID` in Rubin's guidance (`LSST-AP-DS-170046089977660741`)
      is not in `ppdb.DiaSource`. Is it made up, or is a row missing?

STScI and MAST, for Roman (not yet sent):

- [ ] Times: live rows show end - start = `exposure_time` + one read
      (3.162 s), and one file shows that `exposure_time` counts only the
      science reads. Please confirm that `start_time` is the start of the
      reset read, and correct the description of `exposure_time` ("from the
      start of the first reset/read"). Which instant does STScI recommend
      for the astrometry of a slowly moving object? How accurate is the UTC?
- [ ] Search service: the largest `limit` and cone, and any rate limit.
      A condition on an unknown column is ignored without a message (seen
      live 2026-12-12): could the service refuse it instead?
- [ ] What do `exposure_data_problem` values mean ("?" on every row seen)?
- [ ] When does a dataset row first appear, and is `s_region` filled then?
- [ ] Are dataset IDs (`fileSetName`) permanent? When a prompt product is
      made again, do the outline and the times change? How is a withdrawn
      exposure shown?
- [ ] Signal: will single-exposure source catalogues ever be searchable, or
      carry a stable detection ID? Is a cutout service planned? The default
      pipeline removes flux from moving sources as cosmic rays: is an option
      or a product planned that keeps it?

CADC:

- How SSOIS makes its MegaCam mid-times: see the CFHT item in section 2.
- [ ] The missing `userephem` search format. It would let SSOIS queries carry
      a time window.
- [ ] Agree a usage pattern for SSOIS before heavy use (answers of up to
      about 7 MB for a deep field).

NOIRLab Astro Data Archive and Data Lab:

- [ ] Tell NOIRLab that timestamps without a time zone are read as UTC-7.
- [ ] Tell Data Lab about the SIA search behaviour (it matched only CCDs whose
      centre lay near the position).

## 4. Temporary measures to undo

- [ ] **X05 time tolerance is 0.3 s; the aim is 0.1 s** (since 2026-12-10).
      It lets Rubin's own submissions, which seem to use a shutter-corrected
      time, pass as well as outside submissions that use the visit mid-time.
      Undo it when every submitter reports one agreed time. See `README.md`
      rule 16, `STATION_TOLERANCES` in `archcheck/config.py`, and the test
      `test_x05_uses_its_own_tolerances`. What it costs: a time wrong by up
      to 0.3 s also passes, and the MPC holds two kinds of time for X05.
      Most likely fix: Rubin publishes the corrected time for every
      detection (or its shutter model), Rubin's guidance asks every
      submitter for it, and `rubin_ppdb` reads it.
- [ ] **289 time tolerance is 2 s; the default is 1 s** (proposed
      2026-12-12, not yet decided by the MPC). The Roman archive gives no
      mid-time. The detector is read many times in one exposure, and
      reasonable definitions of the mid-time differ by 1.58 s (half of one
      3.16 s read) from the middle of `start_time` and `end_time`, which
      archcheck uses (checked on live rows). Undo it when STScI has said what the times mean and the MPC
      has defined the reported time for Roman. See `STATION_TOLERANCES` in
      `archcheck/config.py` and the test
      `test_the_289_time_tolerance_covers_half_a_read`. What it costs: a
      time wrong by up to 2 s also passes.
- [ ] **Trailed Rubin rows are not checked** (since 2026-12-11). They are
      NOT_CHECKABLE / UNSUPPORTED_ID. Change the X05 `sub_id_pattern` once
      we know how to check them.
- [ ] **NOIRLab regions that cross RA 0/360 have no RA limit** in the query.
      They are still bounded by time, Dec and the row limit.
- [ ] **NOIRLab's own row limit.** archcheck sends `limit=5000`, reads the
      limit that the answer states (`PARAMETERS.limit`), and treats an
      answer that reaches either one as cut off. Check with one large live
      query that the service has no other, hidden limit (review,
      2026-12-12).

## 5. Decisions for the MPC

- [ ] Build the MPC's own decision of what to check (`README.md` rule 12), in
      MPC processing (mpc-software), not in this package (2026-12-12). For
      example: a private table of exceptions, with history, an owner and an
      end date for each; exceptions based on who submitted the data, not on
      the program code; fail towards checking if the table cannot be read.
- [ ] In MPC processing (mpc-software): refuse CFHT observations reported
      under 568 (Maunakea), with a message to report them under T14 (decided
      2026-12-16). archcheck has no 568 source, so it gives NOT_CHECKABLE /
      NO_ADAPTER. Decide whether this applies to all 568 observations or only
      to those that need archival checks, and how an old CFHT submission under
      568 is told apart from one by another Maunakea telescope.
- [ ] Decide what MPC processing does with recent data. A team that submits
      its own data before the archive has them gets REJECT / NO_EXPOSURE. One
      option: for recent observations, treat NO_EXPOSURE as "check again
      later". archcheck keeps no cache, so a later check asks again.
- [ ] Decide which mid-time Hubble (250) submitters should report:
      EXPSTART + EXPTIME/2 (what archcheck computes from ObsCore) or
      (EXPSTART + EXPEND)/2 (about 0.5 s later). The margin inside the 1 s
      default tolerance is only about 0.47 s.
- [ ] Return the X05 time tolerance to 0.1 s (`README.md` rule 16) once MPC
      processing handles Rubin's own submissions separately.
- [ ] Decide whether exposures still in their proprietary period count as
      existing (`release_date` is kept in `Exposure.extra`). DECam data
      usually become public 18 months (548 days) after they are taken.
- [ ] Decide whether an adapter can say "answered, but incomplete" (a new
      error that gives UNVERIFIED), and whether the registry records each
      source's ingest lag, so that MPC processing can use it (review D1,
      2026-12-12). Today an empty answer from an archive that has not yet
      received a night's data gives REJECT. The review of #117 (2026-12-14)
      suggested a `min_age_hours` per source, giving UNVERIFIED with a
      retry time. Matt (2026-12-14): holding back recent data stays an MPC
      decision in MPC processing (rule 12), for example through a private
      table; a registry field is still possible.
- [ ] Decide whether a local copy of an archive's index (section 6) may
      reject. Under rule 4 a copy is a fallback, which only confirms, so a
      REJECT would still need a live answer from the archive. Option: treat
      the copy as official when it was brought up to date recently enough
      and covers the observation's night.
- [ ] Decide what to do when an archive's own data are broken (2026-12-12).
      One bad row makes its whole group UNVERIFIED / API_ERROR, with a 6 h
      `retry_after`. A retry will find the same row. Options: no
      `retry_after` for API_ERROR, or MPC processing sends repeated
      API_ERROR results to a person.
- [ ] Before any REJECT is acted on, run each adapter over known-good
      submissions and measure how often it wrongly rejects (2026-12-12).
- [ ] Large batches when no detection catalogue exists (2026-12-13). Checks
      that search an archive's exposures are slow. In a TESS (C57) trial
      (adapter not yet in a pull request), each observation took about 12.5 s
      (median; up to 74 s), almost all of it in HTTP requests: a search for
      the detectors that cover the position, file listings, and a header read
      for each candidate image. At that rate, 100,000 observations take about
      two weeks, and the published C57 observations of only 40 asteroids
      number 101,711. Running many checks at once does not solve this, because
      archives limit request rates (the TESS adapter allows 2 per second). A
      detection-catalogue source, asked by detection ID (for example the Rubin
      PPDB), is far cheaper. Questions to decide before a large batch arrives
      from an archive without such a catalogue:
      - Read each image once per batch. Many observations in a batch fall
        on the same images, so group the work by image, not only by
        tracklet, night and field.
      - Keep image metadata between runs (a persistent cache keyed on
        exposure ID and data release, section 6), so that later batches
        and repeated checks do not ask again.
      - Where an archive publishes a complete index (for example the TESS
        per-sector file lists), download it once instead of searching for
        each observation.
      - Run checks in the background, outside the time-critical path, with
        a priority order (for example NEOCP data first) and a request
        budget for each archive.
      - For a very large batch, check a random sample first, and the rest
        only if the sample finds problems. This is MPC policy: until they
        are checked, the other observations would be accepted or held.
      - Ask large submitters to include the image name and data release
        with each observation (this removes the search), and ask archives
        for detection catalogues.
      - Agree request rates with each archive before heavy use.
- [ ] Define the reported time for Roman (289), and its tolerance
      (2026-12-12). The archive gives a start time, an end time and no
      mid-time. The simplest rule that the archive can check is the middle
      of `start_time` and `end_time`. The same question applies to JWST
      (274), whose detectors are also read many times in one exposure.
- [ ] Decide whether Roman submissions must quote the dataset ID
      (`fileSetName`) of the exposure and detector, for example in
      `obsSubID` (2026-12-12). A lookup by ID is one small request, and it
      is the base for any later check of the signal.
- [ ] Decide how to check the signal for Roman (2026-12-12). The catalogue
      for each detector is a file of tens of MB, and reading it needs
      `pyarrow`. A cutout needs `asdf`, `gwcs` and `lz4`. All are new
      dependencies. Also, the default pipeline removes flux from moving
      sources as cosmic rays, so the calibrated image and its catalogue can
      miss a real object. With "too faint is rejected", a check built on
      them could reject real data.

## 6. Later work

- [ ] Cover the other Hubble imagers that historical 250 reports use: WFPC2
      (1993-2009), WFC3/IR and ACS/HRC. Only when every imager is covered can
      covers_all_telescopes become true, and 250 reject.

- [ ] A local copy of CADC's CFHT index, so that checks seldom need CADC's
      database. CADC is CFHT's only public archive and has no mirror; its
      TAP service often refuses queries ("Pool empty", 2026-12-16), as Data
      Lab does. The index is small and mostly historical: one row per raw
      sky exposure (ID, start time, exposure time, outline, release date),
      a few million rows for MegaCam and WIRCam. Download it once, add new
      nights on a schedule, and keep the date of the last update. It would
      be a new fallback for T14 (or official, if section 5 decides so). The
      same idea could serve other archives (DECam, NSC).
- [ ] Hand the reading of ADES to `iau-ades` (we plan to return to this
      in early January 2027). The reader in `submissions.py` re-implements
      part of what the ADES schema already defines. Issue
      IAU-ADES/ADES-Master#103
      (https://github.com/IAU-ADES/ADES-Master/issues/103) proposes an
      in-memory reader and validator in `iau-ades`. When it exists, replace
      format detection, PSV and XML reading and the field checks with it, and
      keep the rest (skipped record types, default observation ids, MJD,
      grouping). Keep `read_submission`, `parse_submission` and `ReadResult`
      as they are: the command line and the tests use them. Expect these
      changes in what is accepted (decide each one at the switch):
      - the test files `mpc_goodsubmit.psv` and `.xml` are ADES v2017, and
        fail v2022 validation (the `version` attribute, `+` signs on `ra` and
        `dec`): upgrade them, or keep the v2017 schema;
      - the submit schema requires `astCat` on optical records, and an
        `obsTime` that ends in `Z`; the reader accepts both missing;
      - the error messages will change: tests in `test_submissions.py` should
        then check the line or record, and whether a record is an error or
        skipped, not the wording.
      Until then, add no new ADES reading features here (2026-12-16).
- [ ] Move `STATION_TOLERANCES` into a versioned data file next to the
      registry, as a standard table that the MPC maintains (`README.md`
      rule 15).
- [ ] A writer for annotated ADES, so that MPC processing can use the results.
      Wait for `iau-ades` to write ADES from memory (step 5 of
      IAU-ADES/ADES-Master#103), rather than write one here.
- [ ] CFHT detector-level coverage: the raw headers of all 36 MegaCam CCDs
      (about 1.2 MB, with `?fhead=true`) give each CCD's WCS and data
      section. They would show whether a position falls in a chip gap, and
      are a first step towards Part B for CFHT (review of #118).
- [ ] Logs and counts (by obscode and reason) before archcheck runs in the
      pipeline. Unexpected adapter errors are logged with their traceback
      (since 2026-12-12). Retries, redirects and splits still leave no trace.
- [ ] A hint for START_TIME and END_TIME that tells new submitters to report
      the mid-time.
- [ ] Possible clean-ups from review: an enum for `SourceAttempt.outcome`, a
      typed record in place of the `stamp` dict in `verdicts.py`, one style
      for internal records, and the HTTP client in its own module
      (`adapters/http.py`).
- [ ] Faster matching and planning, in its own pull request (review E9).
      Sort exposures by start time, find candidates with `searchsorted`, and
      test footprints only on those. Measured on 2026-12-12: 800
      observations against 9,600 rows took 6.6 s, 200 uncovered observations
      took 27.4 s, and planning 20,000 observations took 31.0 s. Targets:
      under 1 s, 1 s and 2 s.
- [ ] CCD-level footprints for DECam. Today the official archive answers
      question 2 only for the whole 1.1-degree field. A signal check must
      look at the right CCD.
- [ ] Signal check for DECam (question 3). Research on 2026-12-12 found:
      - Up to 2019-11-16: NSC DR2 has single-exposure detections
        (`nsc_dr2.meas`, S/N >= 5, no masked pixels) for the whole sky, and
        a depth for each chip (`nsc_dr2.chip.depth95`). Route 4. Its cutout
        service (the `access_url` that `datalab_nsc` reads) gives the image,
        weight and mask of one CCD, anonymously. Route 5. No NSC DR3 exists
        or is announced.
      - After 2019: no public catalogue of single-exposure DECam detections
        covers the whole sky. (DELVE DR3 `mc_meas`: Magellanic Clouds to
        2023-01. DECaPS DR1 `meas`: Galactic plane, 2016-17. DES and Legacy
        Surveys publish coadded catalogues only.) The general route is to
        download one CCD (image, weight, mask) from the NOIRLab archive,
        `/api/retrieve/<md5>/?hdus=N`, and measure it here. That needs a
        new dependency (for example SEP or photutils): ask first. Legacy
        Surveys DR11 `ccds_annotated` gives a depth for each CCD up to
        2024-09, in its footprint only.
      - Proprietary data: each program has a release delay, mostly 0, 180,
        360 or 540 days. On 2026-12-12 every exposure up to 2025-06-20 was
        public. The archive's `release_date` says when a signal check
        becomes possible. A proprietary exposure must never give REJECT.
      - A missing catalogue entry is weak evidence. NSC leaves out
        detections on masked pixels, and a fast object is trailed. The
        criterion must check the mask and the trail length.
- [ ] The next authoritative adapter: SBN CATCH (CSS, ATLAS, PS1 DR2). Then
      IRSA for ZTF, and MAST for PS1.
- [ ] A persistent cache keyed on exposure ID.
- [ ] Contribution kit: CONTRIBUTING.md, registry and fixture JSON schemas, a
      pull request template, REVIEWING.md, conformance checks in CI.
- [ ] Run the helpdesk request's own submission file when we receive it.

## Done

- 2026-12-14: reviews of #118. CADC's CFHT times were checked against raw
  headers, which are public with the full `.fits.fz` file name. SSOIS is no
  longer a fallback for 568, because its MegaCam mid-times can be 2 s early.
  The CADC query no longer asks for `intent = 'science'`, so sky frames
  marked as calibration count. `max_exptime_s` is 3600 s for CFHT. The README
  flowchart shows the shared-site branch.
- 2026-12-15: review of #118 by Ben. The CFHT cassettes were recorded again
  with the current query. An exposure time outside 0 to 3600 s, or a
  missing productID, is an API error.
- 2026-12-16: CFHT moved from 568 to T14 (CFHT's own obscode), so CADC can
  reject. 568 has no source. Review of #118 by PerezHz: a zero exposure time
  is an API error, and the units of CADC's time columns are checked.
- 2026-12-14: reviews of #120. The reader is ADES only (PSV and XML); the
  80-column reader was removed. A file that is not ADES, a missing column,
  an incomplete obsTime, an RA or Dec out of range and a repeated obsID are
  errors, not skipped records. Occultation records are skipped with a
  reason. trkSub keeps tracklets apart. A byte-order mark is allowed. The
  command `archcheck` exits with code 2 and a one-line error for a file it
  cannot read.
- 2026-12-15: review of #120 by Ben. Bad XML is a ValueError (exit code 2).
  Tracklet ids are unique when one trkSub has several objects. A default
  observation id that clashes with a given obsID is an error.
- 2026-12-15: review of #120 by PerezHz. `artSat` names the object. A record
  with no object and no trkID or trkSub, a field named twice, an unknown XML
  record type, half an offset and a file with no records are errors.
  Offsets given as dist/pa are skipped in PSV as in XML.
- 2026-12-14: reviews of #122. NOIRLab allows 180 s for an answer and
  exposures up to 1800 s, and its search is widened by 1 ms at each end, so
  rounding cannot narrow it. A timeout is retried once, not three times. A
  token is never sent over http as a query parameter either. SSOIS no
  longer keeps an answer with a bad row. The live fixture test checks
  which source decided and which exposure matched. The invented NOIRLab
  cassette was replaced by real answers. A source is skipped for the rest
  of a batch after a credential error or its second failure (#117).
- 2026-12-13: separate records for each kind of archive answer (review
  D11). An `Exposure` now carries a `Coverage` (an area, or a point that
  the archive confirmed) and, for a detection source, a `Detection`. Each
  adapter declares its `route`, and the base class checks the records
  against it. Each result records `answers`: the deciding source, its
  route, and its answer to each question. SSOIS no longer uses a circle of
  zero radius, and `Exposure` no longer has `source_id`, `withdrawn` or
  `coverage_level` fields. No decision changed: a comparison of 1,011
  checks on recorded answers, before and after, found no difference.
- 2026-12-13: reviews of #117 and #122. Rows for one exposure that
  disagree are an API error. A failed fallback query loses only its own
  positions. At most 200 fallback queries per batch. A fallback whose times
  are cut (SSOIS: whole seconds) confirms only if every possible true time
  matches. `coverage_level` (field or detector) in each result. Polygons
  with a repeated corner are refused. Any 2xx answer other than 200 is an
  API error. NOIRLab rows are checked strictly, and the answer must state
  its row limit. NSC rows must be DECam images. The Data Lab "could not get
  JDBC connection" error is SourceUnavailable.
- 2026-12-12: Roman WFI (289): the adapter `mast_roman_wfi`, for the MAST
  Mission Search API. It is `testing`. Obscode 289 is in the MPC's list
  ("Nancy Grace Roman Space Telescope"). Written from STScI's documentation,
  then checked live: cassettes recorded, fixture filled in from one real
  exposure and its file's metadata. The live service changed three things in
  the adapter: the exposure length is `exposure_time` +
  `exposure_frame_time`, which equals end - start; rows that start outside the range sent are an error (an
  unknown condition is ignored); the categories "microlensing" and
  "spectra" are out of scope.

- 2026-12-12: third review of #117. An answer for one sub-region is
  evidence only for that sub-region's observations (N1). A time difference
  equal to the tolerance always passes, with a 10 microsecond guard (N2,
  D10). Times that do not exist are refused (N3, D12). The recorded match
  no longer depends on row order (N4). A refused row is an API error, not a
  logged bug. README states the three questions, the scope of this phase
  and the accepted routes (D4, D14).
- 2026-12-12: second review of #117. The query region is padded by the edge
  margin, and the padded window fits within `max_window_days` (a fallback
  with smaller limits is asked once per piece). A source that is down, or
  that refuses the credential, is asked once per batch. A time inside a leap
  second no longer stops a batch. Unusable footprints, settings and registry
  entries are refused. A token is never sent over http, or to another host
  on a redirect, and adapters cannot share an HTTP client. Unexpected
  adapter errors are logged. Results record the position, the tolerances and
  the query. A tracklet must have observations from its own obscode, and
  UNVERIFIED now wins over NOT_CHECKABLE. `TODO.md` moved into #117.

- 2026-12-12: review changes to #117. Bad archive values give UNVERIFIED,
  never REJECT; one bad row no longer stops a batch; redirects are checked
  against `allowed_hosts`, and a redirect from https to http is refused; a
  missing official adapter is reported when Checker starts; each result
  keeps the reported `mjd_utc`; ADES times ending in "Z" are read. An observation
  stores one time (`mjd_utc`). `NOT_ACCEPTED` and `EXEMPT` were removed from
  the models. `DESIGN.md` and `ARCHIVES.md` were folded into `README.md` and
  `AGENTS.md`. The adapter helpers and the template moved to #122.
- 2026-12-12: routing rules, exemptions, age-at-receipt rules and the use of
  program codes were removed from the package; the MPC decides what to check.
  New decision NOT_CHECKABLE. Source statuses are `active` and `testing`.
- 2026-12-12: the DP2 adapter moved out of #119 into #123, on hold. The Rubin
  token is now the credential `rubin` (it was `rubin_dp2`).
- 2026-12-12: #117 was split into #117 (the core) and #122 (DECam).
- 2026-12-11: #118 was split into #120 (reader), #118 (CFHT) and #119
  (Rubin).
- 2026-12-11: draft pull requests opened: #117 (`archcheck/part-a`) and #118
  (`archcheck/cfht-rubin`).
- 2026-12-11: trailed Rubin rows (`-A`, `-B`) are not looked up, so they
  cannot be wrongly rejected.
- 2026-12-11: NSC and CFHT ask for VOTable; their answers were recorded again,
  and the CSV code was removed.
- 2026-12-10: Rubin PPDB lookup by `obsSubID` (`rubin_ppdb`, not yet used), the
  reader keeps `obsSubID`, and tolerances for each obscode (`d77af47`).
- 2026-12-10: the review fixes on both branches (`1310615`, `690c634`),
  pyvo, `DESIGN.md` in place of `HANDOFF.md`, and the SSOIS cache.

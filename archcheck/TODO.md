# archcheck: running to-do list and open questions

This is the working list of loose ends. Keep it short and current:

- Tick an item when it is done, and move it to "Done" with the date and the
  commit or pull request.
- Add an item as soon as a loose end appears, with the date.
- The reasons behind the rules are in `DESIGN.md`. This file says what is
  still to do, and what we are waiting for.
- Do not put secrets, personal details or private links here. The code is
  public.

Last reviewed: 2026-12-11.

## 1. Now: get the branches merged

The draft pull requests form a stack. Each one is built on the one before
it, so review and merge them in this order. When one is merged, the base of
the next changes to `main`.

1. #117 `archcheck/part-a`: the core, and DECam (W84).
2. #120 `archcheck/reader`: the submission reader, and NSC asks for VOTable.
3. #118 `archcheck/cfht-rubin`: CFHT MegaCam (568). The branch name is older
   than the split of 2026-12-11; the branch now holds only CFHT.
4. #119 `archcheck/rubin`: Rubin DP2 and PPDB, detection sources, and
   tolerances for each obscode.

- [ ] Review and merge #117, #120, #118 and #119, in that order.
- [ ] `archcheck/part-a` still asks NSC for CSV. #120 fixes this.
- [ ] Decide where `.pre-commit-config.yaml` lives. It is in `archcheck/`,
      but pre-commit reads it from the repository root.
- [ ] The live NSC test failed now and then (2026-12-10 and 2026-12-11), and
      passed when run again. It already skips when Data Lab is unavailable, so
      it was another error. Record the message the next time, and decide
      whether that error should count as SourceUnavailable.
- [ ] Add the live tests (`-m integration`) to a scheduled CI job, without
      secrets.

## 2. Before each shadow source becomes active

Details are in `DESIGN.md`, "Before a shadow source becomes active".

CFHT MegaCam (568), `cadc_cfht` and `cadc_ssois`:

- [ ] Check `time_bounds_lower` against raw MegaCam headers (DATE-OBS,
      UTC-OBS, MJD-OBS, shutter keywords) for 1605920o, 1605921o and 1605958o.
      Blocked: on 2026-12-11 the header service sent these requests to
      `/data/auth/` and answered HTTP 401. It needs a CADC account.
- [ ] Explain the 0.3 to 2.0 s differences between SSOIS mid-times and CADC
      start + exptime/2 for those exposures.
- [ ] Decide the time tolerance for 568. Some CADC start times have only five
      decimals of a day (0.86 s). Tolerances that depend on the obscode
      come with #119.

Rubin DP2 and PPDB (X05) are added by #119.

## 3. Questions for outside groups

Rubin: the questions are added by #119.

CADC:

- [ ] How can the MPC read raw CFHT headers (needed for section 2)?
- [ ] The missing `userephem` search format. It would let SSOIS queries carry
      a time window.
- [ ] Agree a usage pattern for SSOIS before heavy use (answers of up to
      about 7 MB for a deep field).

NOIRLab Astro Data Archive and Data Lab:

- [ ] Tell NOIRLab that timestamps without a time zone are read as UTC-7.
- [ ] Tell Data Lab about the SIA search behaviour (it matched only CCDs whose
      centre lay near the position).

## 4. Temporary measures to undo

- [ ] **NOIRLab regions that cross RA 0/360 have no RA limit** in the query.
      They are still bounded by time, Dec and the row limit.

## 5. Decisions for the MPC

These are explained in `DESIGN.md`, "Open decisions for the MPC".

- [ ] Tie program codes to authenticated submitters. Every `exempt` rule
      depends on this.
- [ ] Supply real routing data: the ATLAS obscodes and team program codes,
      and the archive horizon for each survey.
- [ ] Choose the action for recent data from others (younger than the archive
      horizon). The example uses NOT_ACCEPTED with a resubmit date.
- [ ] Decide whether exposures still in their proprietary period count as
      existing (`release_date` is kept in `Exposure.extra`).

## 6. Later work

- [ ] A writer for annotated ADES, so that MPC processing can use the results.
- [ ] CCD-level footprints for DECam.
- [ ] The next authoritative adapter: SBN CATCH (CSS, ATLAS, PS1 DR2). Then
      IRSA for ZTF, and MAST for PS1 and Roman.
- [ ] Part B (a measured source at the position) for archives that can only
      be searched by time and sky. Start from the NSC cutout URLs that are
      already stored.
- [ ] A persistent cache keyed on exposure ID.
- [ ] Contribution kit: CONTRIBUTING.md, registry and fixture JSON schemas, a
      pull request template, REVIEWING.md, conformance checks in CI.
- [ ] Run the helpdesk request's own submission file when we receive it.
- [ ] 80-column files: column 14 holds either a note or a program code. Decide
      how routing should treat it.

## Done

- 2026-12-11: #118 was split into #120 (reader), #118 (CFHT) and #119
  (Rubin).
- 2026-12-11: draft pull requests opened: #117 (`archcheck/part-a`) and #118
  (`archcheck/cfht-rubin`).
- 2026-12-11: NSC and CFHT ask for VOTable; their answers were recorded again,
  and the CSV code was removed.
- 2026-12-10: the reader keeps `obsSubID` (`d77af47`).
- 2026-12-10: the review fixes on both branches (`1310615`, `690c634`),
  pyvo, `DESIGN.md` in place of `HANDOFF.md`, and the SSOIS cache.

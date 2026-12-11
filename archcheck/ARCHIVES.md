# Archives: what archcheck can check, in what order, and what is wanted

This page answers three questions. Which archives can archcheck check against
today? In what order does it ask them? Where is help most useful?

The registry, `archcheck/registry/obscodes.toml`, is the source of truth. A
test (`tests/unit/test_archives_doc.py`) fails if this page and the registry
stop agreeing.

Contents:

1. [How one observation is checked](#1-how-one-observation-is-checked)
2. [Archives with adapters today](#2-archives-with-adapters-today)
3. [Order of sources for W84 (DECam), and how to argue for a different order](#3-order-of-sources-for-w84-decam)
4. [Archives we would like adapters for](#4-archives-we-would-like-adapters-for)
5. [How to help](#5-how-to-help)

## 1. How one observation is checked

```mermaid
flowchart TD
    A[Observation:<br/>obscode, program code, UTC mid-time, RA/Dec] --> R{Route rule in obscodes.toml<br/>first match on obscode + program + date}
    R -- exempt --> EX([EXEMPT])
    R -- not_accepted, or no rule,<br/>or no active official source for the date --> NA([NOT_ACCEPTED<br/>resubmit once an adapter exists<br/>or the data are public])
    R -- check --> AUTH[Ask the official archive]
    AUTH -- answered --> DEC{Exposure covering the position<br/>at the reported time?}
    DEC -- yes, at mid-time --> PASS([PASS: MID_MATCH])
    DEC -- yes, but the time is the<br/>start, the end, or another instant --> REJ1([REJECT: START_TIME / END_TIME /<br/>TIME_MISMATCH, with a hint])
    DEC -- no --> REJ2([REJECT: NO_EXPOSURE<br/>no ingest-lag allowance])
    AUTH -- unreachable, API error<br/>or credential failure --> FB[Ask every fallback, in priority order]
    FB --> FBD{Any fallback shows an exposure<br/>covering the position at mid-time?}
    FBD -- yes --> PASS2([PASS: MID_MATCH<br/>decided_by = first such fallback])
    FBD -- no --> UV([UNVERIFIED: SOURCE_DOWN<br/>with a retry-after time])
```

The rules behind the diagram:

- **Only the official (authoritative) archive can reject.** The official
  archive is the primary archive that holds the data. If it answers and the exposure
  is not there, the observation is rejected. Data that are not yet in the
  official archive cannot have come from it.
- **Fallbacks only confirm, and only while the official archive cannot be
  asked.** A fallback is a copy or an index made from the archive. Fallbacks
  are updated later than the archive, so if a fallback finds nothing, this
  proves nothing. An outage never rejects anything.
- **Times must be the UTC mid-time of the exposure.** If a time matches the
  start or the end of the exposure, it is rejected, and the reason says so.
  Sometimes the offset is equal to TAI−UTC (35 to 37 s for DECam-era data) or
  to TT−UTC (about 67 to 69 s). Then the result also has a hint that the time
  may be in TAI or TT.
- **Positions within 10 arcsec of a footprint edge count as covered**
  (`Settings.edge_margin_deg`). The footprint is the area of sky that an
  exposure covers.
- Observations are grouped by obscode, night and field. So a submission of
  thousands of observations needs tens of archive queries, not thousands.

## 2. Archives with adapters today

| Obscode | Role and priority | Adapter | Service and endpoint | Time it reports | Footprint | Status |
| --- | --- | --- | --- | --- | --- | --- |
| W84 (DECam) | official, 0 | `noirlab_archive` | NOIRLab Astro Data Archive, `adv_search/find` (raw object exposures) | start (DATE-OBS), UTC | whole field as a 1.1-degree circle | active |
| W84 (DECam) | fallback, 1 | `datalab_nsc` | NOIRLab Data Lab, NSC DR2 image table through TAP | start (DATE-OBS), UTC | each CCD's four corners | active |
| W84 (DECam) | fallback, 2 | `cadc_ssois` | CADC SSOIS, fixed-position search | mid-time, UTC, whole seconds | none given: SSOIS tests containment itself | active |
| 568 (CFHT MegaCam) | official, 0 | `cadc_cfht` | CADC TAP, CAOM tables (raw science exposures) | start, UTC (MJD; to be confirmed against headers) | mosaic outline polygon | shadow |
| 568 (CFHT MegaCam) | fallback, 1 | `cadc_ssois` | CADC SSOIS, fixed-position search | mid-time, UTC, whole seconds | none given: SSOIS tests containment itself | shadow |
| X05 (Rubin LSSTCam) | official, 0 | `rubin_dp2` | Rubin Science Platform TAP, `dp2.VisitDetector` (needs a Rubin token) | start, TAI (MJD) | each detector's four corners | shadow |
| X05 (Rubin LSSTCam) | official, 0 | `rubin_ppdb` | Rubin Science Platform PPDB TAP, `ppdb.DiaSource`, looked up by `obsSubID` (needs a Rubin token) | mid-time, TAI (MJD) | none: the detection's own position | shadow |

`shadow` sources are built and tested but not yet used for verdicts, so 568
observations are NOT_ACCEPTED for now: CFHT's archive times still have to be
checked against raw headers (CADC's file service was down when the adapter was
written). X05 observations are also NOT_ACCEPTED for now. DP2 needs an MPC
service token, and the MPC must first issue the program code that marks data
as coming from DP2. DP2 holds only some LSSTCam visits, so only data marked in
this way may be checked against it. The PPDB also waits for an MPC service
token, and for the MPC to tell Rubin submitters that every X05 observation
must carry an `obsSubID`. Only `LSST-AP-DS-` IDs can be looked up there; the
routing rule `X05:ppdb` selects them, and `X05:other` makes the rest
NOT_ACCEPTED. Every other obscode is NOT_ACCEPTED until an adapter is registered
for it.

What each service is like in practice. All of this was checked live on
2026-12-09.

| Adapter | Holds | Lag behind the official archive | Query cost | Known quirks |
| --- | --- | --- | --- | --- |
| `noirlab_archive` | Every DECam exposure, including proprietary ones (metadata are public) | none: it is the archive | one query per night and field, about 1 s | the start-time field cannot be searched by range. Times without a time zone are read as UTC-7. Both are handled. |
| `datalab_nsc` | Public DECam InstCal CCD images in NSC DR2 | fixed snapshot (NSC DR2) | one query per night and field, about 2 s | the SIA interface to the same table did not work correctly, so TAP is used |
| `cadc_ssois` | DECam and MegaCam images in CADC's index | DECam: about 11 months at COSMOS | one query per observation position. Up to about 7 MB for a deep field, because it ignores dates. | mid-time is truncated to whole seconds. It does not give a footprint. MegaCam mid-times differ from CADC's by up to 2 s. |
| `cadc_cfht` | Every raw MegaCam exposure | none: it is the archive | one query per night and field, about 0.5 s | start times are sometimes given to only five decimals of a day (0.86 s) |
| `rubin_dp2` | The LSSTCam visits in Rubin Data Preview 2 (a selection, not every visit) | none for DP2: it is the release | one query per night and field, about 3.5 s | needs a Rubin token. About 0.9% of detectors have no position, and DP2 has no sources on them. |
| `rubin_ppdb` | Detections on Alert Production difference images (DiaSources) | none: it is the database | one query per 200 IDs, about 3.5 s (checked 2026-12-10) | needs a Rubin token. Only `diaSourceId` is indexed, so it is asked by ID only. `exposureTime` is empty. Rubin can withdraw a detection. X05 tolerances are 0.1 arcsec and, for now, 0.3 s against the visit mid-time. The 0.3 s is temporary: Rubin's own submissions seem to use a shutter-corrected time that differs by up to 0.24 s, and the aim is 0.1 s (see DESIGN.md rule 16). |

## 3. Order of sources for W84 (DECam)

```mermaid
flowchart LR
    O[W84 observation] --> N[0 · noirlab_archive<br/>official: decides]
    N -- answered --> V([verdict from the official answer])
    N -- down --> F1[1 · datalab_nsc<br/>confirms only]
    N -- down --> F2[2 · cadc_ssois<br/>confirms only]
    F1 --> C{first fallback in order<br/>with a mid-time match}
    F2 --> C
    C -- found --> P([PASS, credited to that fallback])
    C -- none --> U([UNVERIFIED])
```

**What the order changes today, and what it does not.** While the official
archive is down, archcheck asks every fallback. More than one fallback may
confirm the observation. The first of these in priority order gets the credit.
That fallback is named in `decided_by`, and its cutout link is the one that
Part B will use. So the order does not change whether an observation passes.
It also does not change how many queries are made. The order would matter for
cost if the MPC chose to stop at the first fallback that confirms. That is an
open policy question. It would need a change to `archcheck/executor.py`.

**Why NSC comes before SSOIS.** We ranked them on the criteria below:

| Criterion | `datalab_nsc` | `cadc_ssois` |
| --- | --- | --- |
| Footprint precision | CCD corners | none (SSOIS's own test; DECam not resolved to a CCD) |
| Time precision | microseconds | whole seconds (truncated) |
| Bounded query | time, sky and row limit | position and instrument only (all dates) |
| Cost per query | small | up to about 7 MB |
| Freshness | fixed DR2 snapshot | updated, about 11 months behind at COSMOS |
| Part B value | per-CCD cutout URL | link to the whole archive file |

SSOIS can confirm exposures that are newer than NSC DR2. This is the main
reason it is in the list.

**To argue for a different order**, open an issue. Give the obscode, the
sources and the reason. Use these criteria:

- footprint precision;
- time precision;
- freshness;
- reliability (outages you have seen);
- cost to the service;
- what each source offers for Part B.

The strongest evidence is a known exposure that one source has and another
source does not have.

## 4. Archives we would like adapters for

This list comes from the MPC's research survey (December 2026). Where we
checked the obscodes, they come from the MPC list. Check them again before you
register an adapter. "Effort" is only a rough guide.

### Survey archives (high volume of submissions)

| Survey (obscodes) | Proposed official source | Proposed fallbacks | Interface for "exposure at this time and place" | Effort | Notes |
| --- | --- | --- | --- | --- | --- |
| Catalina Sky Survey (703, G96, I52, V06, V00) | PDS SBN CSS bundle | SBN CATCH | CATCH `/fixed`: position, radius, dates; returns shutter open and close (UTC) | low | archived nightly |
| ATLAS (T05, T08, W68, M22) | PDS SBN ATLAS bundle | SBN CATCH; ADAM | CATCH `/fixed` | low | survey's own live submissions cannot be in the archive yet: needs `exempt` routing rules |
| Pan-STARRS1 (F51) | MAST PS1 DR2 | SBN CATCH; CADC SSOIS | `ps1filenames.py?type=warp` (bulk position lists), filter by MJD | low | 2009 to 2015 only; warp times are TAI |
| ZTF (I41) | IRSA | ADAM | IBE image metadata with `POS` and a time `WHERE`; TAP upload | low | check whether `obsjd` is the exposure start |
| Rubin (X05), other releases | Rubin Science Platform: DP1, later data releases | ADAM | TAP with a token, as `rubin_dp2` does | small for each release, once `rubin_dp2` is in use | DP2 (`rubin_dp2`) and the PPDB's `LSST-AP-DS` detections (`rubin_ppdb`) are built; each release needs its own routing rule. No table was found for the other `obsSubID` kinds (`AP-S`, `NV-S`, `RFL-DS`, `pDP1-DS`, `pDP2-DS`). |
| Roman (obscode to confirm) | MAST | none yet | visit lists and file metadata; no SIA | low for existence checks | commissioning data public since Dec 8 2026 |
| SkyMapper (Q55) | SkyMapper DR4 | MAST DR4 mirror; ADAM | SIAP with `POS`, `MJD_START`, `MJD_END` (CCD level) | low | |

### Other archives with a usable interface

| Archive (obscodes) | Interface | Notes |
| --- | --- | --- |
| ESO: VST/OmegaCAM, VISTA and others (309, 809) | ESO TAP (`dbo.raw`, `ivoa.ObsCore`) | |
| WISE/NEOWISE at IRSA (C51) | IBE frame search by position and `mjd_obs` | static final release |
| MAST: HST, JWST, TESS (250, 274, C57) | CAOM/ObsCore TAP | |
| Euclid (obscode to confirm) | ESA SIAv2, per-exposure frames | login needed for cutouts |
| SPHEREx at IRSA (obscode to confirm) | SIA on Level 2 images | |
| Gaia DR4 (258) | `sso_observation` table: per-transit epochs | a table lookup, not an exposure search |
| LCO network (many) | REST API on frame metadata | 12-month proprietary period |

### Further fallbacks worth adding

| Index | Would serve | Notes |
| --- | --- | --- |
| SBN CATCH | CSS, ATLAS, PS1, SkyMapper, NEAT, Spacewatch, LONEOS | official route for several surveys too |
| ADAM::Precovery (Asteroid Institute) | NSC/DECam, ZTF, ATLAS, SkyMapper, Rubin alerts | today takes an orbit, not a point; a point-and-epoch query would make it usable |
| Legacy Surveys DR10 CCD tables | W84, 695, V00 | downloadable per-CCD tables with corners and `mjd_obs`; an offline index |

For some surveys we found no public archive at the level of single
exposures: LS4, GOTO, WFST, BlackGEM, KMTNet, LINEAR, MOA, Subaru HSC and
Tomo-e. These surveys cannot be checked until their teams publish such an
archive. Another way is for a team to give the MPC a credential and an
adapter.

## 5. How to help

- **Write an adapter.** An adapter is the code that queries one archive.
  Start from `templates/adapter_template.py` and read `CLAUDE.md` ("Hard rules
  for adapters"). Register the adapter in `archcheck/registry/obscodes.toml`
  with `status = "proposed"`. MPC staff then move it through `shadow` to
  `active`.
- **Supply a fixture.** Each adapter needs one real exposure, checked against
  the live archive (`tests/fixtures/`). Never invent one.
- **Suggest a new order or a new fallback.** Open an issue and use the
  criteria in section 3.
- **Report archive behaviour** you have seen, such as outages, lag or the
  meaning of fields. The cassette READMEs under `tests/adapters/cassettes/`
  record what is known.

# Archives: what archcheck can check, in what order, and what is wanted

This page is for anyone who wants to know which archives archcheck can check
against today, the order it asks them in, and where help is most useful. The
source of truth is the registry, `archcheck/registry/obscodes.toml`; a test
(`tests/unit/test_archives_doc.py`) fails if this page and the registry drift
apart.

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

- **Only the official (authoritative) archive can reject.** If it answers and
  the exposure is not there, the observation is rejected; data not yet in the
  official archive cannot have come from it.
- **Fallbacks only confirm, and only while the official archive cannot be
  asked.** They are derived copies or indexes that lag the archive, so their
  silence proves nothing. An outage never rejects anything.
- **Times must be the UTC mid-time of the exposure.** A time that matches the
  exposure start or end is rejected with a reason that says so; an offset
  equal to TAI−UTC (35 to 37 s for DECam-era data) or TT−UTC (about 67 to
  69 s) also gets a hint that the time may be in TAI or TT.
- **Positions within 10 arcsec of a footprint edge count as covered**
  (`Settings.edge_margin_deg`).
- Observations are grouped by obscode, night and field, so a submission of
  thousands of observations costs tens of archive queries, not thousands.

## 2. Archives with adapters today

| Obscode | Role and priority | Adapter | Service and endpoint | Time it reports | Footprint | Status |
| --- | --- | --- | --- | --- | --- | --- |
| W84 (DECam) | official, 0 | `noirlab_archive` | NOIRLab Astro Data Archive, `adv_search/find` (raw object exposures) | start (DATE-OBS), UTC | whole field as a 1.1-degree circle | active |
| W84 (DECam) | fallback, 1 | `datalab_nsc` | NOIRLab Data Lab, NSC DR2 image table through TAP | start (DATE-OBS), UTC | each CCD's four corners | active |
| W84 (DECam) | fallback, 2 | `cadc_ssois` | CADC SSOIS, fixed-position search | mid-time, UTC, whole seconds | none given: SSOIS tests containment itself | active |

Every other obscode is NOT_ACCEPTED until an adapter is registered for it.

What each service is like in practice (all checked live on 2026-12-09):

| Adapter | Holds | Lag behind the official archive | Query cost | Known quirks |
| --- | --- | --- | --- | --- |
| `noirlab_archive` | Every DECam exposure, including proprietary ones (metadata are public) | none: it is the archive | one query per night and field, about 1 s | the start-time field cannot be range-searched; times without a zone are read as UTC-7 (both handled) |
| `datalab_nsc` | Public DECam InstCal CCD images in NSC DR2 | fixed snapshot (NSC DR2) | one query per night and field, about 2 s | the SIA interface to the same table misbehaved, so TAP is used |
| `cadc_ssois` | DECam images in CADC's index | about 11 months at COSMOS | one query per observation position; up to about 7 MB for a deep field, because it ignores dates | mid-time truncated to whole seconds; footprint not exposed |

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
archive is down, every fallback is asked and the first one in priority order
that confirms is credited (`decided_by`, and the cutout link that Part B will
use). The order therefore does not change whether an observation passes, nor
how many queries are made. It would start to matter for cost if the MPC chose
to stop at the first confirming fallback; that is an open policy question
(it would be a change to `archcheck/executor.py`).

**Why NSC before SSOIS.** Ranked on the criteria below:

| Criterion | `datalab_nsc` | `cadc_ssois` |
| --- | --- | --- |
| Footprint precision | CCD corners | none (SSOIS's own test; DECam not resolved to a CCD) |
| Time precision | microseconds | whole seconds (truncated) |
| Bounded query | time, sky and row limit | position and instrument only (all dates) |
| Cost per query | small | up to about 7 MB |
| Freshness | fixed DR2 snapshot | updated, about 11 months behind at COSMOS |
| Part B value | per-CCD cutout URL | link to the whole archive file |

SSOIS can confirm exposures newer than NSC DR2, which is its main reason to be
in the list.

**To argue for a different order**, open an issue with the obscode, the
sources and the reason, using these criteria: footprint precision, time
precision, freshness, reliability (outages you have seen), cost to the
service, and what each source offers for Part B. Evidence such as a known
exposure one source has and another lacks is the most persuasive.

## 4. Archives we would like adapters for

From the MPC's research survey (December 2026). Obscodes are from the MPC list
where checked; check them again before registering an adapter. "Effort" is a
rough guide.

### Survey archives (high volume of submissions)

| Survey (obscodes) | Proposed official source | Proposed fallbacks | Interface for "exposure at this time and place" | Effort | Notes |
| --- | --- | --- | --- | --- | --- |
| Catalina Sky Survey (703, G96, I52, V06, V00) | PDS SBN CSS bundle | SBN CATCH | CATCH `/fixed`: position, radius, dates; returns shutter open and close (UTC) | low | archived nightly |
| ATLAS (T05, T08, W68, M22) | PDS SBN ATLAS bundle | SBN CATCH; ADAM | CATCH `/fixed` | low | survey's own live submissions cannot be in the archive yet: needs `exempt` routing rules |
| Pan-STARRS1 (F51) | MAST PS1 DR2 | SBN CATCH; CADC SSOIS | `ps1filenames.py?type=warp` (bulk position lists), filter by MJD | low | 2009 to 2015 only; warp times are TAI |
| ZTF (I41) | IRSA | ADAM | IBE image metadata with `POS` and a time `WHERE`; TAP upload | low | check whether `obsjd` is the exposure start |
| Rubin (X05) | Rubin Science Platform (ObsCore, PPDB) | ADAM | ObsCore/SIA with a token; TAP upload | medium | needs a data-rights credential; program codes may route to different archives |
| Roman (obscode to confirm) | MAST | none yet | visit lists and file metadata; no SIA | low for existence checks | commissioning data public since Dec 8 2026 |
| SkyMapper (Q55) | SkyMapper DR4 | MAST DR4 mirror; ADAM | SIAP with `POS`, `MJD_START`, `MJD_END` (CCD level) | low | |

### Other archives with a usable interface

| Archive (obscodes) | Interface | Notes |
| --- | --- | --- |
| CFHT MegaCam at CADC (568) | CADC TAP, ObsCore (`s_region`, `t_min`, `t_max`) | CADC SSOIS as fallback |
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

Surveys with no public exposure-level archive found (LS4, GOTO, WFST,
BlackGEM, KMTNet, LINEAR, MOA, Subaru HSC, Tomo-e) cannot be checked until
their teams publish one, or supply the MPC with a credential and an adapter.

## 5. How to help

- **Write an adapter.** Start from `templates/adapter_template.py` and read
  `CLAUDE.md` ("Hard rules for adapters"). Register it in
  `archcheck/registry/obscodes.toml` with `status = "proposed"`; MPC staff
  move it through `shadow` to `active`.
- **Supply a fixture.** Each adapter needs one real exposure checked against
  the live archive (`tests/fixtures/`), never an invented one.
- **Suggest a reorder or a new fallback** as an issue, using the criteria in
  section 3.
- **Report archive behaviour** you have seen (outages, lag, field meanings):
  the cassette READMEs under `tests/adapters/cassettes/` record what is known.

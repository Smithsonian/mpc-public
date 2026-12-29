# CFHT (T14): what was searched, what was found, and what archcheck does

This page is for anyone who works on `cadc_cfht`, the adapter for CFHT
(obscode T14). It says which archives and cameras were studied, what is wrong
in their data, and why the adapter works as it does. The work was done on
2026-12-28 and 2026-12-29, mostly by a coding agent (Claude).

| File | What it holds |
| --- | --- |
| this page | The summary, the decisions and the open questions |
| [other-archives.md](other-archives.md) | Every source other than CADC that was tried, also those that gave nothing |
| [camera-times.md](camera-times.md) | What the time keywords of each camera mean, their faults, and the search for published observations |
| [published_observations.csv](published_observations.csv) | 743 published observations from CFH12K, MOS and UH8K, to test with |

The recorded answers used in the tests are in
`tests/adapters/cassettes/cadc_cfht/`.

## Summary

1. CADC is the only public source that has times and positions for all CFHT
   cameras. VizieR's list (`B/cfht`) is a copy of CADC's.
2. CADC does not show every exposure. Some recent MegaCam exposures are hidden,
   many of them from asteroid programmes. CFHT's own nightly list has them, but
   without positions.
3. Some of CADC's times and outlines are wrong. Each fault below could have
   rejected a real observation.
4. MegaCam and SITELLE give real shutter times. CFH12K gives good start times
   in its headers. WIRCam does not say clearly enough when the middle of an
   exposure is.
5. Published observations to test with were found for CFH12K, MOS and UH8K. None
   were found for WIRCam, SITELLE or any other camera except MegaCam.

## What archcheck does for each camera

| Camera (CADC's name) | Raw sky images at CADC | Time used | Result |
| --- | --- | --- | --- |
| MegaCam (`MegaPrime`), 2003 on | 364,000 | CADC's start until 2016. From 2017, `SHUTOPEN` and `SHUTCLOS` from the raw header | PASS or REJECT |
| SITELLE, 2015 on | 307,000 | `SHUTOPEN` and `SHUTCLOS` | PASS or REJECT. Not tested on published observations: none were found |
| CFH12K (`CFH12K MOSAIC`), 1999 to 2003-01 | 40,000 | `DATE-OBS` and `UTC-OBS` from the raw header | PASS, but never REJECT |
| WIRCam, 2005 on | 914,000 | none | A match in time and place gives UNVERIFIED |
| Every other camera | about 38 other names | none | A match in time and place gives UNVERIFIED |

An exposure that "can neither confirm nor reject" is still reported by the
adapter. It carries `time_error_s` and `time_note`. So an observation that may
come from it is UNVERIFIED, with the reason in the hint, and not REJECT.

Three more kinds of exposure are treated in this way:

- CADC gives no outline, so nobody knows where the telescope pointed;
- CADC's outline is much too small;
- the exposure is on CFHT's own list, but CADC does not show it.

T14 has two entries in the registry. From 2003-02-01 the source can reject.
From 1999-02-09 to 2003-01-31 (CFH12K) it can only confirm. Before that, T14 is
OUT_OF_COVERAGE.

## What CADC holds

Asked through CADC's TAP service
(`https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/argus/sync`; it redirects, so use
`curl -L`). `caom2.EnumField` is a small table with counts for each camera. It
answers in one second. A `COUNT` over `caom2.Observation` for all of CFHT times
out after 60 s.

```sql
SELECT * FROM caom2.EnumField WHERE collection = 'CFHT'
```

It lists 40 instrument names. The cameras that take images, with raw sky frames
(`type = 'OBJECT'`, `calibrationLevel = 1`) and the latest start date:

| Camera | Frames | Latest | Camera | Frames | Latest |
| --- | --- | --- | --- | --- | --- |
| WIRCam | 913,649 | 2026-08-24 | MOS | 20,284 | 2005-03-10 |
| MegaPrime | 364,246 | 2026-12-15 | FOCAM | 15,199 | 1996-09-25 |
| SITELLE | 307,337 | 2026-11-17 | HRCAM | 12,747 | 1995-02-07 |
| SPIRou (images) | 79,030 | 2026-12-28 | COUDE_F8 | 8,422 | 1995-12-12 |
| aobir | 59,227 | 2011-11-23 | BEAR | 8,301 | 2001-02-13 |
| CFH12K MOSAIC | 39,961 | 2003-01-31 | PALILA | 4,342 | 1993-05-22 |
| CFHTIR | 37,766 | 2005-11-17 | aobvis | 2,683 | 1999-03-30 |
| REDEYE | 31,744 | 1998-12-16 | MOCAM | 1,180 | 1995-11-29 |

UH8K has two names: `UH8K` (1,703 frames, called "spectrum", to 1998-05-05) and
`UH8K MOSAIC CAMERA` (420 frames, to 1997-01-16). OSIS and SIS are also called
"spectrum", even for images. The other names are spectrographs.

CADC has more than one product for some exposures. `o` is the raw exposure. `g`
is a WIRCam guide-star cube. `x` is a raw SITELLE frame of another kind: its
header has another `FILENAME`, and its file ends in `.fits`, not `.fits.fz`. The
adapter trusts only `o`.

## Faults in CADC's data

Each of these was seen in real data. The third column says what the adapter
does about it.

| Fault | How it was found | What the adapter does |
| --- | --- | --- |
| MegaCam from 2017-01-01: the start time is 2 to 3 s early | 723 published T14 observations; CFHT's event log says the same | Uses the shutter times |
| SITELLE: the start time is 1.1 to 2.4 s early (5 headers). In 2711627 the shutter opens 112 s **before** it | Raw headers | Uses the shutter times. If they are far from the start time, trusts neither |
| CFH12K in January 2000: the time is when the file was made. 515611o: 14:38:22 at CADC, 14:31:16 in the header. The cause is `MJD-OBS`, which is 15020 (a year-2000 fault) | Raw headers | Uses `DATE-OBS` and `UTC-OBS`. Searches one hour further, because CADC's time can be late |
| CFH12K on 2000-03-25: the time is about 2 minutes early. `DATE-OBS` is written `2000/03/25`, or even `2020-0/-3/25` | Raw headers | Reads dates with slashes. If the date makes no sense, does not trust the time |
| UH8K, and some aobir and MOS files: times rounded to 1/256 day, up to 169 s wrong | 120 UH8K headers (camera-times.md) | Allows 180 s for cameras that it cannot check |
| WIRCam cubes: one file holds up to 28 exposures. CADC gives the length of one, and an end time that leaves out the gaps. 1605992o: CADC ends after 25 s, the header after 55 s | Raw headers | Adds 20 s for each exposure in the file |
| **No outline.** MegaCam 2003: 3,850 sky frames, 1,454 of them 30 s or longer. 2004: 32. Later years: about 40. CFH12K: 3,003 frames, 141 of 30 s or longer. Most of the short ones are flats, focus and tests, but the longer ones include 2002 AA29, 2002 PF43 and 2000 SG344 | `position_bounds IS NULL` | Asks for them too. Their time neither confirms nor rejects |
| **Outline too small.** CFH12K: 1,561 of 37,564 frames, mostly in 2000. 551141o: 0.06 by 0.11 deg, but the field is 0.7 by 0.47 deg. MegaCam: 677 frames, all from 2003 to 2005 except one of 2008 | `position_bounds_size` below 0.75 deg (CFH12K; usual 0.85) or 1.2 deg (MegaCam; usual 1.4) | Asks for them in a wider circle. They neither confirm nor reject |
| CFH12K outlines can be some arcseconds off. 1999 CB119 on 1999-02-10 is 11 arcsec outside 476761 | Published observation | CFH12K never rejects |
| MOCAM and UH8K outlines are far too small (seen in VizieR's copy) | other-archives.md | Nothing: these dates are out of coverage |

The header cannot replace a missing outline. In 733243o (target "D2", RA 10:00)
the header gives RA 14:41, and in others the position is only the start of a
slew. MegaCam and SITELLE outlines from 2009 on had no such fault: no
MegaCam outline below 1.2 deg and no SITELLE outline below 0.24 deg was found.

## CADC hides some exposures

Three published observations of 2016 UF101 had no exposure at CADC, and were
rejected on 2026-12-28. The rejections were wrong. CFHT took exposures 3214010,
3214603 and 3214604 (run 25BH35) at those times. The reported times are 2.0, 2.2
and 2.6 s after the middle that follows from CFHT's start time, which is the
usual shutter correction. CADC did not show them 16 months later.

CFHT's own list is at `https://api.cfht.hawaii.edu/op/exposures/public`. Send
`{"observationNight": "2025-08-22"}` with POST. The night is the date in Hawaii
when it begins, that is, the UTC date minus one day. MegaCam nights that were
compared with CADC on 2026-12-29:

| Night | On CFHT's list | Not at CADC | Runs |
| --- | --- | --- | --- |
| 2024-11-05, 2024-12-01, 2025-03-01, 2025-04-26, 2025-05-28, 2025-07-24 | 67, 144, 181, 217, 112, 149 | 0 | |
| 2025-08-19 | 134 | 32 | 25BH27, 25BH35, 25BH96 |
| 2025-08-22 | 218 | 10 | 25BH27, 25BH35 |
| 2025-09-20 | 178 | 10 | 25BH27 |
| 2025-11-20 | 34 | 0 | |
| 2025-12-18 | 228 | 6 | 25BH35, 25BH96 |
| 2026-05-15 | 9 | 6 | 26AH35 |
| 2026-06-14 | 207 | 9 | 26AH35 |
| 2026-08-12, 2026-09-12, 2026-10-12 | 80, 12, 12 | 0 | |
| 2026-12-10 | 165 | 20 | 26BD99, 26BZ01 |

So "CADC has no such exposure" is not enough to reject. For dates from
2024-08-01 the adapter also reads CFHT's list. If CFHT exposed at the reported
time, and CADC does not show that exposure, the result is UNVERIFIED.

Limits:

- The list has no positions, so it can never confirm.
- We found no documentation for it. Ask CFHT before it is used in production.
- If it does not answer, T14 observations from these dates are UNVERIFIED /
  SOURCE_DOWN.
- CFHT says that it holds MegaCam from semester 2024B on. We cannot see whether
  CADC hides exposures from before that, or from WIRCam and SITELLE.
- Its times are the same as CADC's, so it cannot correct them.

## Why WIRCam is not checked fully

The header gives a time for each exposure in a file (`SLDATE01`, `SLDATE02`,
...). CFHT's page says that this is the start of the reset. The camera has no
shutter: the detector is reset, read, exposed and read again. The middle of the
exposure is then probably

```
SLDATEnn + (OPENTIME - EXPTIME) + EXPTIME / 2 + (0 to 2.4 s, for the row)
```

But CFHT does not say this, and there are no published observations to test it
with. An observer who uses the start time plus half the exposure would be 2.4 to
4.8 s early, so nearly every choice of rule could reject good data. `UTC-OBS`
is also wrong by 0.9 to 55 s in 7 of about 70 files.

To check WIRCam fully we need CFHT's answer, or observations of a fast object
with a well known orbit.

## Tests on published observations

**MegaCam.** 723 observations of 145 asteroids (2026-12-28), T14. See `TODO.md`.
After the change that asks for every camera, 221 of them were run again on
2026-12-29: all that had not passed, and 113 that had. No result changed.
They were run once more with the final code. Five results changed, as intended:
three observations of 2016 UF101 went from REJECT to UNVERIFIED (CFHT's list), and
two of 2000 TL1 from OUT_OF_COVERAGE to PASS (CFH12K). So the totals for the 723 are
617 PASS, 54 REJECT (time from `MJD-OBS`) and 52 UNVERIFIED.

**CFH12K.** 617 observations of 242 object-nights (2026-12-29): 597 PASS, 20
UNVERIFIED, none rejected. Every PASS was with the exposure that we expected, where
one was known. The offsets of the PASS results are -0.94 to +0.74 s. All 37
observations of 1 to 7 January 2000 pass. The 20 that are UNVERIFIED:

| Number | Why |
| --- | --- |
| 8 | CADC's outline is too small (1998 DU9, 1998 SF36) |
| 7 | CADC has no outline (1998 HH49, 2002 AA29) |
| 3 | The rounded old time is 1.04 to 1.11 s from the middle (1994 GV9, 2000 GM147, Jupiter XXX) |
| 2 | 1999 CB119: one is 11 arcsec outside the outline. For the other, no exposure was found, and we did not find out why |

This set flatters the adapter. 492 of the 617 were chosen because they agree with
a CADC exposure to within 1.5 s. In the search that made the set, 20 of 350
observations of CFH12K targets matched no exposure. Some may be from another
telescope under 568. They were not studied.

**SITELLE and WIRCam.** No published observation was found. See camera-times.md,
section 5, for what was searched. They were tested only on real exposures from
CADC.

**MOS and UH8K.** The file has 98 and 28 observations, for whoever adds these
cameras. Both need the header's time, not CADC's.

Old published observations are under 568, because T14 did not exist. The MPC
refuses CFHT data under 568 today, so the test used their times and positions
with T14. Their times are rounded to 0.00001 day (0.86 s), which uses up most of
the 1 s tolerance.

An agreement shows that observers used the header's time. It does not show that
CFHT's clock was right.

## Sources other than CADC

The full list, with every address and query, is in
[other-archives.md](other-archives.md).

| Source | Use |
| --- | --- |
| CFHT's nightly list (Kealahou) | Used by the adapter, only to prevent a REJECT |
| CFHT SkyProbe archive | Air mass once a minute, 2010 on. Could show that the telescope did not point at a claimed position. Not used |
| VizieR `B/cfht` | A copy of CADC up to April 2023. Time filters do not work on two mirrors. Could be a fallback |
| EURONEAR table, PAndAS log | Copies, for offline tests |
| PolarBase | Spectra only |
| CFHT's older night reports (`qso.cfht.hawaii.edu`) | The best other list for WIRCam, SITELLE and older MegaCam. Its robots.txt forbids programs. Not read |
| CFHTLS exposure logs | Gone from CFHT's site (404) |
| MAST, ESO, IRSA, NOIRLab, ESASky, Euclid, CATCH, Zenodo, CDS image maps | No CFHT exposure list |
| TERAPIX, CFEPS, the OSSOS data pages | Did not answer |
| Las Cumbres, SMOKA, Pan-STARRS, SkyBoT | Not tried properly |

## Open questions

For CFHT:

1. May the MPC read the nightly list by program?
2. Why does CADC not show some runs, and until when? May the MPC see their
   headers?
3. What does `SLDATEnn` mark in WIRCam files, and when is the middle of the
   exposure?
4. Can the MPC have the older night reports, or the old CFHTLS logs?

For us:

1. Were exposures hidden at CADC before August 2024? A T14 observation from
   those years can still be wrongly rejected.
2. Is a full check of MOS worth adding? It took images of asteroids until 2005.
   `UTC-OBS` is probably 4 to 8 s early in 2004 and 2005.
3. A SITELLE scan has hundreds of exposures of one field. The adapter would read
   one header for each, at about one a second.

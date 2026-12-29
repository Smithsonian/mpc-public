# Sources other than CADC for checking CFHT exposures

This is the detailed record of one search, made on 2026-12-29 by a coding agent
(Claude). [README.md](README.md) has the summary and what was checked again
later. "I" in the text is the agent. Nobody else has repeated most of these
checks.

All checks were made on 2026-12-29, about 14:20 to 15:00 UTC, unless stated.
All requests were anonymous and small, with a generic user agent.
CADC's own SSOIS was not studied here. CADC (argus) was queried a few times, only to find out what the times in the other sources mean.

Words used:
- VERIFIED = I ran a query and saw the result.
- READ = I only read it in a page, a paper or a search result.
- "CADC start" = `time_bounds_lower` in CADC's CAOM tables.


## 1. Short answer

| Source | Cameras and dates | Time | Position | Independent of CADC? | Verdict |
|---|---|---|---|---|---|
| CFHT Kealahou public night reports | MegaCam, SPIRou, ESPaDOnS, some WIRCam. Seen from 2018-08 to today | start in ms, plus exposure time | NO | Yes as a list of exposures. No for the clock | USABLE as second check that the exposure exists |
| CFHT SkyProbe archive | Any instrument, 2010 to 2026-07 | about 1 minute | airmass only | Yes, a separate camera | CROSS-CHECK of the pointing |
| VizieR B/cfht | All, 1979 to about 2023-04 | start, 1e-7 d | centre and polygon | No, a copy of CADC | FALLBACK only |
| EURONEAR MegaCam log | MegaCam 2003-02 to 2013-05 | MIDDLE of exposure | centre | No, from CADC | OFFLINE CHECK only |
| PolarBase | ESPaDOnS, SPIRou spectra | near the middle, offset by seconds | target position | Partly | Low value here (spectra) |
| PAndAS log (VizieR) | 2985 MegaCam exposures | start, 1e-7 d | centre | Almost certainly the same headers | TEST DATA |

No source other than CADC gives time AND position for all cameras and is also independent.
For the old cameras (CFH12K, UH8K, MOCAM, FOCAM, AOB, OSIS, MOS, Redeye) the only non-CADC source found is VizieR B/cfht, which is a copy of CADC.


## 2. CFHT Kealahou public night reports (best find)

- Page: https://kealahou.cfht.hawaii.edu/public/night-report
- Linked from https://www.cfht.hawaii.edu/en/science/QSO/ (section "Night Reports").
- The page is a JavaScript program. I read its code to find which service it calls.
- Service (VERIFIED, no login):

      curl -H 'Content-Type: application/json' \
           -d '{"observationNight":"2024-12-01"}' \
           https://api.cfht.hawaii.edu/op/exposures/public

- `observationNight` must be YYYY-MM-DD. "20261220" gives HTTP 500.
- The night is the Hawaiian date of the EVENING. Night 2024-12-01 holds exposures from UT 2024-12-02 03:50 to 14:39. So a UT time must be turned into HST (UT minus 10 h) and the evening date used.
- An empty night returns HTTP 200 and 30 bytes.
- This service has no public documentation that I found. It could change without notice. Ask CFHT before relying on it in production.
- The page's code shows other query types (time range, exposure number). I did NOT try them. The public page itself uses only the night.
- robots.txt: 404 on both kealahou.cfht.hawaii.edu and api.cfht.hawaii.edu, so there is no stated rule.

Fields seen (VERIFIED): `obsid` (the CFHT exposure number, same as CADC `observationID`), `exposure_status.read_obs_date_millis` (Unix time in ms), `exposure_status.exposure_time.exposure_time_ms`, run ID, grade, quality comment, and a camera marker (`megacam_status`, `spirou_status`, `espadons_status`).
There is NO sky position. I searched the field names for ra, dec, coord, target, point and airmass and found nothing useful.

### What the time means (VERIFIED)
`read_obs_date_millis` equals CADC start, in spite of its name.

| Night | Camera | Kealahou exposures | Compared with CADC | Median difference | Range |
|---|---|---|---|---|---|
| 2018-08-10 | MegaCam | 181 | 46 | 0.00 s | 0.00 |
| 2024-07-30 | MegaCam | 30 | 30 | 0.00 s | 0.00 |
| 2024-12-01 | MegaCam | 144 | 48 | 0.00 s | 0.00 |
| 2026-12-10 | MegaCam | 165 | 37 of 42 | 0.00 s | 0.00 |
| 2019-06-15 | SPIRou | 130 | 44 | 0.00 s | 0.00 |
| 2021-11-20 | SPIRou | 181 | 46 | 0.00 s | -0.84 to +0.07 |
| 2022-07-15 | ESPaDOnS | 15 | 15 | 0.00 s | 0.00 |
| 2018-11-20 | WIRCam | 398 | 45 | 0.00 s | -78 to +758 |

So it is NOT an independent clock. Any fault in the CADC MegaCam start time (such as the known 2-3 s early start) will be here too.
The large WIRCam spread was not explained. It may come from comparing with several CADC planes for one exposure.

### Coverage (VERIFIED only on the nights sampled; not a full scan)
Nights with exposures:
- MegaCam: 2018-08-10 (181), 2024-04-08 (3), 2024-05-08 (4), 2024-07-05 (11), 2024-07-30 (30), 2024-08-02 (147), 2024-08-05 (113), 2024-12-01 (144), 2025-06-25 (31), 2026-04-15 (29), 2026-09-12 (12), 2026-12-10 (165)
- SPIRou: 2018-10-25 (104), 2019-02-15 (140), 2019-04-20 (229), 2019-06-14 (135), 2019-06-15 (130), 2020-02-10 (4), 2021-06-20 (148), 2021-11-20 (181), 2022-03-20 (87), 2023-05-10 (64), 2023-10-05 (76), 2024-01-20 (89), 2025-07-10 (89), 2026-12-27 (100), 2026-12-28 (87)
- ESPaDOnS: 2022-07-15 (15)
- No camera marker: 2018-11-20 (398), 2018-11-22 (141), 2018-11-24 (225), 2019-01-20 (554). 2018-11-20 is WIRCam according to CADC. The other three were not checked.

Nights that came back empty:
2017-03-21, 2018-02-15, 2018-06-20, 2018-11-19, 2018-12-20, 2020-06-10, 2022-02-03, 2022-02-10, 2022-08-10, 2022-10-05, 2023-01-20, 2023-03-05, 2023-08-15, 2024-03-10, 2024-06-05, 2024-09-05, 2025-01-25, 2025-10-15, 2025-10-21, 2026-11-10.
An empty night may mean bad weather, another camera, or missing records. It does not prove nothing was observed.
2025-01-25, 2025-10-15 and 2025-10-21 were not explained.

READ: the CFHT QSO page says to use Kealahou for MegaCam from semester 24B and for SPIRou and ESPaDOnS from 22A. The older "classic" reports hold MegaCam up to 24A, WIRCam and SITELLE. The samples above show some older MegaCam, SPIRou and WIRCam nights are in Kealahou too, but do not count on them.

### Completeness and delay (VERIFIED)
- Night 2024-12-01: 144 exposures in Kealahou. CADC has 144 MegaCam exposures in the same period (132 OBJECT + 12 FLAT). The counts agree.
- Night 2026-12-10: 165 in Kealahou. CADC (anonymous) shows 145 of them. The 20 missing are:
  - run 26BD99: 3379308 to 3379313 and 3379419 to 3379426
  - run 26BZ01: 3379427 to 3379432
  CADC may hide them, not have them yet, or never receive them. (Later check: README.md, "CADC hides some exposures".)
  IMPORTANT: "not found at CADC" does not always mean "the exposure does not exist".
- Delay: night 2026-12-28 already had exposures up to UT 2026-12-29 14:44, about when I asked. So it is nearly live.
- The list is not only validated exposures. Grades 1, 2, 3, 5 and "none" appear.

VERDICT: usable to confirm that an exposure of the right length started at the right time. Cannot confirm the field. Good second opinion before rejecting data because CADC has no match.


## 3. Classic QSO night reports

- URLs: https://qso.cfht.hawaii.edu/Instruments/Queue/NR , .../NRB , .../NRA/index.cfm , .../NR_2016/index.cfm
- robots.txt on this host says "no robots should visit this site further" and "Disallow: /".
- I fetched robots.txt and, in the same script run, the four entry pages. After reading robots.txt I stopped. NO report was opened and no data were read.
- The entry pages answer without a login (VERIFIED). What the reports show is only READ.
- READ, from the help page https://www.cfht.hawaii.edu/Instruments/Queue/nr_help.html (dated 2004-11-28): covers CFH12K, MegaCam and WIRCam in queue mode. Fields: UT and HST date, run ID, exposure number, filter, exposure time, image quality, sky, grade. Only validated science exposures. No calibrations. No position listed.
- These would be the most useful independent list for WIRCam, SITELLE and older MegaCam.

VERDICT: do not use by program unless CFHT gives permission. A person can look at single nights in a browser.


## 4. CFHT SkyProbe archive (independent pointing check)

- Page: https://www.cfht.hawaii.edu/Instruments/Elixir/skyprobe/archive-new.html
- Files: https://www.cfht.hawaii.edu/Instruments/Elixir/skyprobe/archive/raw/SP-YYYY.csv (2010 to 2025) and SP-YYS.csv by semester (10A to 26A). About 10 MB a year, 5 MB a semester.
- SP-26A.csv ends 2026-08-01 (modified 2026-08-05). SP-2026.csv is 404. New data appear after each semester.
- SkyProbe is a small camera that rides on the telescope and takes about one image a minute, whatever instrument is in use (READ: about.html says a 5x7 degree field centred roughly on the telescope field).
- Columns: record time (HST), observation time (UTC, 1 s), zero point, scatter, telescope airmass, star count. NO RA or Dec.
- READ on the page: direct database queries stopped in December 2023. VERIFIED: https://www.cfht.hawaii.edu/ObsInfo/Weather/current/skyprobe_data.php?b=...&e=... gives HTTP 500 for 2017-03-22 and 2026-12-15.
- The server accepts byte ranges, so a small part of a file can be read (VERIFIED).

Test (VERIFIED): airmass computed from the RA, Dec and mid-time of MegaCam exposures (from B/cfht), against SkyProbe airmass from bytes 1200000-1300000 of SP-17A.csv.

| Exposure | Computed | SkyProbe | Difference | SkyProbe time minus mid-time |
|---|---|---|---|---|
| 2086300 | 1.263 | 1.262 | +0.001 | -19 s |
| 2086340 | 1.302 | 1.302 | 0.000 | +25 s |
| 2086440 | 1.175 | 1.197 | -0.022 | +404 s (gap in data) |
| 2086460 | 1.141 | 1.141 | 0.000 | -9 s |
| 2086480 | 1.067 | 1.068 | -0.001 | -3 s |
| 2086498 | 1.210 | 1.209 | +0.001 | +5 s |
| 2086501 | 1.209 | 1.209 | 0.000 | +15 s |
| 2086520 | 1.032 | 1.032 | 0.000 | +22 s |
| 2086540 | 1.041 | 1.040 | +0.001 | +7 s |
| 2086560 | 1.088 | 1.088 | 0.000 | +2 s |

I asked for 12 exposures. 2086380 and 2086420 returned no usable row. All are from two nights in 2017-03.
I did not test wrong positions, so I have no measured false-match rate.

Limits: many positions share one airmass. Near the zenith airmass hardly changes. Errors of a few seconds cannot be seen. There are gaps, and blank rows marked (null).

VERDICT: useful cross-check only. Kealahou (time) plus SkyProbe (airmass) together give a CFHT-only check, though a weak one on position.


## 5. VizieR B/cfht, "Log of CFHT Exposures (CADC, 1979-)"

- It is a COPY of CADC's table (publisher and column names say so). Not independent.
- CDS itself was down for this: vizier.cds.unistra.fr and cdsarc gave "Page unavailable" (404); tapvizier.cds.unistra.fr timed out after 30 s, five times. So the ReadMe could not be read and TAP was NOT tested.
- Mirrors that worked: vizier.cfa.harvard.edu, vizier.china-vo.org, vizier.idia.ac.za. Timed out: vizier.nao.ac.jp, vizier.iucaa.in, vizier.inasan.ru.
- Example: https://vizier.cfa.harvard.edu/viz-bin/asu-tsv?-source=B/cfht/obscore&-c=173.866-14.2347&-c.rd=0.3&-out=obs_id,instrument_name,t_min,t_max,t_exptime,s_region
- Columns (VERIFIED): obs_id, instrument_name, RAJ2000, DEJ2000, s_region (polygon), t_min, t_max (MJD, 1e-7 d), t_exptime, calib_level, lastModified and others.
- Cameras seen (VERIFIED): MegaPrime, WIRCam, SITELLE, ESPaDOnS, SPIRou, CFH12K, UH8K, MOCAM, FOCAM, OSIS, MOS, REDEYE, CFHTIR, aobir, HRCAM, SIS, TIGER, BEAR, GECKO.
- Latest exposure seen: MJD 60049.3 (2023-04-15). Catalogue date 2024-03-10. Exposure numbers 2800000 to 3000000 gave nothing, 2700000 did. So it seems to stop in spring 2023.

Traps (VERIFIED):
1. Time filters do NOT work on the CfA and IDIA mirrors. `t_min=57834.408..57834.41` returned nothing for exposure 2086500, whose t_min is 57834.4089768. `t_min=>57835` returned rows below 57835. Search by position or obs_id and filter on time yourself.
2. A list of obs_id values separated by commas returned nothing. One at a time works.
3. Some old records have rough times. MOS 525430 and 525423 have t_min of exactly 51610.6 and 51610.5.
4. MOCAM footprints are wrong: about 0.001 degree wide (312044, 312046). UH8K footprints are also far too small (381295 is about 0.03 degree). A field check that trusts these polygons will wrongly reject. This probably comes from CADC, so check it there.
5. There are several rows per exposure (calib_level 1 and 2). Some rows have no time or position.

VERDICT: fallback if CADC is down, for data up to spring 2023. Not a second opinion.


## 6. EURONEAR (Mega-Archive and "Precovery CFHTLS")

- Page: http://www.euronear.org/tools/precovery.php
- File: http://www.euronear.org/tools/data/MA_CFHTLS.DAT.zip (3.2 MB, 143,896 rows).
- Row format: exposure number | JD | exposure time | RA in HOURS | Dec | 1 | 1 | filter and target.
- The page calls it the CFHTLS log (25,000 images, 2003-2009). VERIFIED: it really has 143,896 MegaCam exposures from JD 2452692.911 (2003-02-22) to 2456421.960 (2013-05-09).
- This equals the entry "CADC/CFHT-Megacam ... 143896" in the paper (Vaduvescu et al., arXiv:1905.08847). So it comes from CADC.
- TRAP (VERIFIED): the paper says the time is the START. It is the MIDDLE. For 61 exposures spread over the file, JD minus (CADC start + half the exposure) has median 0.000 s, range -0.006 to +0.006 s.
- Other CFHT entries in the paper (READ): WIRCam 331,845 (2005-11-18 to 2019-01-23), aobir 45,108, aobvis 1,573, CFHTIR 27,996, MOCAM 662, REDEYE 19,312. All labelled "CADC/". CFH12K and UH8K did not appear in my text search of the paper.
- I found no download for those other logs. The Mega Precovery tools take an object, not a time and position. /tools/megaarchive.php, /tools/megaprecovery.php and /tools/MegaArchive.php are 404.

VERDICT: handy offline table for tests. Not independent.


## 7. CFHT's own survey exposure logs (CFHTLS, CFHQSIR)

- https://www.cfht.hawaii.edu/Science/CFHTLS-DATA/exposureslogs.html
- https://www.cfht.hawaii.edu/Science/CFHTLS-DATA/exposurescatalogs.html
- https://www.cfht.hawaii.edu/Science/CFHTLS_Y_WIRCam/exposurescatalogs.html (WIRCam)
- VERIFIED: all now 404. The site sends /Science/ to /en/science/, where they do not exist. /Science/CFHTLS/ and /Science/CFIS/ are also 404. https://cfht.hawaii.edu (no www) timed out. komotest-www.cfht.hawaii.edu does not resolve.
- Internet Archive: the CDX index gave 503 ("Temporarily Offline"). One copy of exposureslogs.html, dated 2011-01-08, did load: it was a page titled "Full ASCII catalog of exposures per survey to download". My next three requests got HTTP 429 with a message that the traffic looked like a bot. I stopped and did not try another way.
- OPEN: I do not know whether the text catalogues themselves are in the Internet Archive. A person could check in a browser.
- Five sample lines are at http://www.euronear.org/tools/data/CFHTLSReportExample.txt. They show exposure number, run, date and time (HST), RA, Dec, exposure time and filter.
- TRAP (VERIFIED on 5 lines, 2003-03-23 HST): the log time is near the END of the exposure. For 695973 and 695985 it is 145.3 s after the B/cfht start, with an exposure of 140 s, so about 5 s after the end.

VERDICT: not usable now. Best lead for an independent list with positions for 2003-2009, if the files can be found.


## 8. PolarBase (ESPaDOnS, SPIRou, Narval)

- https://polarbase.irap.omp.eu/ (also www.polarbase.ovgso.fr)
- VERIFIED query: POST {"object_name":"HD 189733"} as JSON to https://polarbase.irap.omp.eu/api/spectra. An empty GET gives "Bad Request".
- 1848 records: ESPaDOnS 279 (2006-06-10 to 2023-07-11), SPIRou 895 (2019-06-15 to 2025-07-03), the rest from other telescopes.
- Fields: date, exposure time, target RA and Dec, airmass, run ID. There is no CFHT exposure number.
- Time meaning (VERIFIED, one star): near the middle of the exposure. ESPaDOnS: about 2.4 s after CADC middle (3 exposures). SPIRou: 12.6 to 16.8 s after (median 13.05 s, 50 records). I do not know why.
- A copy is in VizieR as B/polarbase.
- It holds processed spectra. The database is separate from CADC, but the data come from the same telescope files.

VERDICT: not useful for asteroid positions. Possible check for spectrographs.


## 9. PAndAS exposure log (VizieR J/ApJ/868/55/table2)

- 2985 MegaCam exposures, MJD 52873.4 to 55597.3, with start time, RA, Dec, exposure number, filter, exposure time.
- VERIFIED: for 714745, 715147 and 1277842 the MJD is identical to B/cfht to 1e-7 d. So very likely the same header value.

VERDICT: good small published test set. Not an independent clock.


## 10. Other CFHT pages

- Observing schedules (https://www.cfht.hawaii.edu/en/science/schedule.php): links to schedules from 2000A on (2025A was the last link in my shortened list). READ: which camera was planned each night, no exposures. Could catch a wrong camera or night.
- QSO run summaries (e.g. .../QSO/2018A/2018AScheduleSummaries.php): VERIFIED, dates and camera per run with weather notes. No exposures.
- Queue statistics (/Instruments/Queue/statistics/): frame page only. Not explored.
- Elixir image database (Imreg.db): READ. It holds RA, Dec and time per image, but it is internal. No public query found.
- /cgi-bin/ pages (SkyProbe plots, camera run IDs): robots.txt disallows /cgi-bin/, so NOT tried.
- Data logger: VERIFIED page says it is no longer available.
- /en/science/ObservatoryLog/: 403. Single PDF fault reports exist (READ, search result). Not an exposure list.
- /ObsInfo/Archive/: 404.


## 11. Searched and found nothing useful

| Source | What I tried | Result |
|---|---|---|
| VO registry (dc.g-vo.org TAP) | titles and descriptions with CFHT | Only CADC, VizieR B/cfht, and paper catalogues or image maps. The list was cut at 6 kB, so not read in full |
| VO registry | ivoid like cfht, irap, polarbase, terapix | VizieR, CDS image maps, one HEASARC catalogue |
| GAVO ObsCore | facility like CFH | Timed out on the server |
| CDS MOCServer | ID=*CFHT*, and titles with CFHT, WIRCam, CFIS, UNIONS | Only 12 CFHTLS T0007 maps, one date range for each whole survey |
| CDS image map sources | CFHTLS W/g properties and HpxFinder | No per-exposure list; HpxFinder 404 |
| MAST ObsCore | obs_collection='CFHT' | No rows. A search on facility_name timed out |
| IRSA ObsCore | facility_name CFHT | Only Euclid mosaics made with MegaCam data; no times |
| IRSA cosmos.cosmos_cfht | table and columns | 1156 COSMOS stacked images; no time column |
| ESO ObsCore | facility or collection like CFHT | No rows |
| NOIRLab Astro Data Lab | tables named or described CFHT, mega | None |
| ESASky TAP | tables with cfht | None |
| ESA Euclid TAP | cfht, cfis, ground, raw | Only Euclid's own raw frames |
| Paris planetary TAP | tables with CFHT | None |
| HEASARC TAP | tables described as CFHT | First query refused (csv not supported). The second printed no rows and no error |
| CATCH (Univ. Maryland) | source list in openapi.json | No CFHT |
| Zenodo | CFHT AND (exposures OR "observing log") | 10 records, none an exposure list by title |
| TERAPIX | terapix.iap.fr, terapix.calet.org | Host names do not resolve |
| CFEPS | www.cfeps.net | Timed out |
| OSSOS | www.ossos-survey.org | Works, no exposure list seen. Its data release wiki timed out |
| CANFAR | apps.canfar.net | 403. Same organisation as CADC anyway |

IRSA needed a newer certificate file for curl on this machine.

NOT properly tried:
- Las Cumbres archive: my request was not a valid test (405). It is for LCO's own telescopes as far as I know.
- UNIONS/CFIS: a search result says CADC's MegaPipe CFIS DR3 page has tables of input images. That is CADC.
- SkyBoT: gives asteroid positions, not exposures, as far as I know.
- Pan-STARRS, SMOKA: not queried.


## 12. Suggestions

1. Keep CADC as the main source. Nothing else has time and position for all cameras.
2. Before a final "no such exposure" for recent MegaCam data, ask Kealahou for that night. On 2026-12-10, 20 real exposures were not visible at CADC.
3. Do not use any of these sources to correct the MegaCam start time. None has an independent clock at the 1 s level.
4. For CFHT data without a CADC match, SkyProbe airmass can show that the telescope was NOT pointing at the claimed place. It cannot prove that it was.
5. Check CADC footprints for MOCAM and UH8K before using them to reject anything.
6. Step for a person: ask CFHT whether the Kealahou service may be used by program, and whether the classic night reports and old CFHTLS logs can be supplied.

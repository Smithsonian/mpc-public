# CFHT cameras other than MegaCam: header times and published observations

This is the detailed record of one search, made on 2026-12-29 by a coding agent
(Claude). [README.md](README.md) has the summary and what was checked again
later. "I" and "me" in the text are the agent. Nobody else has repeated most of
these checks.

Work done 2026-12-29. Read-only, anonymous. Sources: CFHT web pages, CADC FITS headers
(header only, `?META=true`), small CADC TAP queries, the MPC observations API, JPL Horizons.

Labels: **[V]** = checked by me in headers or data. **[R]** = read in a cited document.
**[I]** = my inference, not proven.

## 1. Main points

1. **CFH12K, MOS (imaging mode) and UH8K have published MPC astrometry that we can match.** [V]
   All of it is under stn 568. None was found under T14.
   [published_observations.csv](published_observations.csv) has 743 observations. 616 match one exposure to within 1.5 s.
2. **WIRCam: no published astrometry found.** Same for SITELLE, AOB/KIR, CFHT-IR, Redeye, FOCAM,
   HRCam, OSIS, SIS, MOCAM, PALILA. Section 5 says how each was searched.
3. **The CADC `time_bounds` value is wrong for some cameras and dates, while the header is right.** [V]
   Use header `DATE-OBS` + `UTC-OBS` (or `UTIME`, or `UT`), not the TAP time:

   | Case | CADC time_bounds_lower | Size of error |
   |---|---|---|
   | UH8K (all 120 headers compared) | rounded to 1/256 day | -169 to +168 s |
   | AOB/KIR 2009 and 2011 samples | rounded to 1/256 day | about 110 to 160 s |
   | MOS, 2004 sample (756365) | rounded to 1/256 day | 51 s |
   | CFH12K, early Jan 2000 | file creation time (`DATE`) used | about +7 min for 480 s exposures |
   | CFH12K, 25 Mar 2000 | file creation time used | about -2 min |
   | AOB/KIR 528639 (13 Apr 2000) | header MJD-OBS itself is cut to 51647.2 | -3721 s |

   A sign of the rounding: the fraction of the day is a multiple of 0.00390625.
4. **WIRCam `UTC-OBS` / `MJD-OBS` is sometimes wrong by seconds.** `SLDATEnn` is the time to use. [V]
5. **SITELLE raw frames have SHUTOPEN/SHUTCLOS as UTC times**, 0.9 to 1.5 s after `UTC-OBS`. [V]
6. In CFH12K headers `SHUTOPEN`/`SHUTCLOS` are **blade travel times in milliseconds**, not clock times.
   In 2003-2005 CFHT-IR and MOS headers they are 0.0000. Do not parse them as times. [V]

## 2. What agreement with the MPC does and does not prove

The observers took their times from the same headers. So a match shows that they reported
"header start + half the exposure". It does **not** show that the CFHT clock was right.

Independent check: I compared MPC positions of near-Earth asteroids with JPL Horizons and turned the
along-track residual into a time offset. [V]

| Camera | Object, date | Rate ("/s) | Apparent offset (median) |
|---|---|---|---|
| CFH12K | 2001 EB18, 2002-03-09 / 03-10 | 0.068 | +7.8 s / -2.0 s |
| CFH12K | 2001 FO127, 2001-04-14 | 0.042 | +11.9 s |
| CFH12K | 2002 AA29, 2002-02-06 | 0.027 | -20.4 s |
| CFH12K | 1998 DU9, 2000-09-30 | 0.025 | -5.0 s |
| CFH12K | 1998 SF36, 2000-09-29 / 10-01 | 0.022 | +6.2 s / -4.0 s |
| MOS | 1998 HH49, 1998-05-30 (one obs) | 0.052 | +18.7 s |
| MOS | 1991 JW, 1997-05-28 | 0.037 | +21.7 s |

Star catalogue errors of 0.2-0.5" give 5-20 s here, so this test only rules out errors of about
half a minute or more on those nights. It cannot see a 2-3 s error like MegaCam's. No test was
possible for CFH12K in 1999 or for UH8K (no fast objects matched).

Weak support for CFH12K: from May 2000 the file creation time (`HSTTIME`) is start + exposure +
0.3 to 2.2 s in 11 of 11 sampled files. In 1999 the two clocks in the header differ by minutes
(-383, +902, -66, -20 s against `UTC-OBS`), so `DATE`/`HSTTIME` is not usable then. [V]

**Old records give times to 1e-5 day (0.86 s).** API field `prectime` = 10. If the time was rounded, the
error is up to 0.43 s; if cut, up to 0.86 s. CFH12K matches run from -1.11 to +0.85 s, median -0.26 s,
which fits a mix of both. A tolerance of 1 s is just enough; 1.5 s is safer for these records. [V/I]

## 3. Camera by camera (part A)

### WIRCam
- Dates: engineering first light 27 Mar 2005; science with 4 chips from Nov 2005; still in use. [R]
  The home page says first light was "November 2006", which contradicts the history page.
- 0.3"/pixel, 20' x 20', four 2048 x 2048 HAWAII2-RG. [R]
- A file may be a cube of up to 28 slices per extension. `NEXP` = slices asked for, `CMPLTEXP` = slices done. [R]
- **No shutter.** "There is no shutter in this instrument and the exposure time is determined by the time
  period between the first and second reads of the CDS." [R]
- `EXPTIME` is **per slice**, "precise to at least the millisecond". `OPENTIME` = "the time elpased between
  reset and the last read". [R] OPENTIME - EXPTIME = 2.38 s in normal mode (SCFOWLER 1), 9.52 s in the one
  Fowler-4 file sampled. [V]
- `SLDATEnn` (01-28) = UTC start of slice nn: "accurate to within a few milliseconds"; "They correspond to the
  time at the start of the reset". The page says they were added 26 Oct 2007. [R] Files from Nov 2006 to
  Jul 2007 at CADC already have `SLDATE01`; files of Dec 2005 and Mar 2006 do not. [V]
- `DATE`/`HSTTIME`: before 2 Oct 2007 "the time was the end of exposure"; after it, the start. [R]
- Before 18 Jan 2006 asked-for and real exposure times could differ; both are in the header. [R]
- `UTC-OBS`, `UTIME`, `MJD-OBS` hold the same instant, and CADC uses it (agreement 0.01 s). [V]
- **`UTC-OBS` against `SLDATE01`:** normally SLDATE01 is 0.0 to 0.2 s earlier. Sampled outliers
  (SLDATE01 - UTC-OBS): 982880 2008-04-19 -10.0 s; 1270022 2011-01-15 -0.9 s; 1909560 2016-03-11 -1.9 s;
  1921120 2016-04-23 +25.0 s; 1943930 2016-07-07 +55.0 s; 2107819 2017-06-08 +5.4 s; 2481691 2020-03-07 -5.1 s.
  That is 7 files of about 70 sampled, or roughly 1 in 10. `HSTTIME` agrees with `SLDATE01` in each case where I
  compared them, so `UTC-OBS` is the bad one. No CFHT page mentions this. [V]
- Time between slice starts: EXPTIME + about 6.4 s (25 s and 60 s slices); + about 8 s for 6 s slices in 2014;
  about 13.4-14.6 s for 8 s slices in 2008. Do not compute it; read each `SLDATEnn`. [V]
- CADC gives the exposure of one slice and sets the end to start + N x EXPTIME. That leaves out the gaps, so the
  end is too early for cubes (1766063: CADC 72 s, header 167 s). [V]
- **Middle of a slice** [I]: SLDATEnn + (OPENTIME - EXPTIME) + EXPTIME/2, plus 0 to 2.4 s for the row
  read-out (about 1.2 s on average). So "start + EXPTIME/2" is about 2.4 to 4.8 s early. This follows from the
  definitions above and from `UTCEND` being about 5 s after start + EXPTIME for single slices. CFHT does not state it.
- March-October 2016: about 500 files had an "UNDEFINED" header line that may replace a valid line. [R]

### SITELLE
- First light July 2015, offered from 2016A. 0.32"/pixel, 11' x 11', two output cameras. [R]
- Each mirror step is its own raw file (product `NNNNNNNx`), 60 s in all 8 files sampled. The Drissen SPIE paper
  gives 3.8 s of overhead per step (seen in a search summary only, not read in the paper). [V/R]
- Raw frames: `SHUTOPEN`, `SHUTCLOS` in UTC; `TIME-OBS` equals SHUTOPEN. `UTC-OBS`/`MJD-OBS` (used by CADC) is
  0.9 to 1.5 s earlier in 7 of 8 files. One is badly wrong: 2711627, 2022-03-04, shutter opened 112 s **before** `UTC-OBS`. [V]
- Processed cubes (`v`) have time_bounds at 0h UT of the day, so they carry no time of day at CADC. `z` cubes span the whole scan. [V]
- `UTCEND` equals `UTC-OBS` in 7 of 8 files, so it is not useful. [V]

### CFH12K
- First light January 1999; CADC data end 1 Feb 2003. 0.206"/pixel, 42' x 28', 12 CCDs, prime focus. [R/V]
- `UTC-OBS` = "Time at start of observation (UT)". Whole seconds in 1999 and Jan 2000, 0.01 s from Mar 2000. [V]
- **Early January 2000 (2000 bug):** `MJD-OBS` is 15020.x to 15026.x. `DATE-OBS` and `UTC-OBS` are right. CADC used
  the file creation time instead. With header times 35 of 36 MPC observations of 1-7 Jan 2000 match to better
  than 1 s; with CADC times most miss by about 420 s. (The 36th: one header was not fetched.) [V]
- 25 Mar to 3 Apr 2000: `DATE-OBS` is written `2000/03/29`, once `2020-0/-3/25`. CADC time is wrong on 25 Mar, right on
  28 Mar and 2 Apr. The range of bad dates was not mapped further. [V]
- Unexplained: a few Tholen records are about 10-13 s earlier than the header middle (1998 SF36 on 2000-09-30,
  2001 EB18 on 2002-03-09) while others from the same nights agree. [V]

### UH8K
- CADC `UH8K` data run from 6 Dec 1996 to 5 May 1998 (a small second set is labelled `UH8K MOSAIC CAMERA`; its last date is 16 Jan 1997). 0.206"/pixel, about 28' x 28', 8 CCDs. [V/R]
  The same camera was used on the UH 2.2-m, so "UH8K" alone does not mean CFHT.
- One FITS file per CCD: `387149o0.fits` to `o7`. Header has `DATE-OBS` = `DD-MM-YY` and
  `UT` = "Universal time (UTC) at exposure start". There is no MJD keyword, but `JD` holds the exact start. Whole seconds. [V]

### MOS (imaging mode; also MOS/SIS)
- Multi-object spectrograph at Cassegrain, also used as an imager. Detectors changed often. Field about 10' [I: not checked].
- CADC images 1992 to Mar 2005. Before about 2000: `UTIME`, `MJDATE`, `INTTIME`, `DATE-OBS` = `DD/MM/YY`. Later:
  `UTC-OBS`, `MJD-OBS`, `EXPTIME`. `MJDATE` is 0 to 0.9 s earlier than `UTIME`. [V]
- 2004-2005: a second time, `TIME-OBS`, is 4.5, 5.3 and 7.6 s **after** `UTC-OBS` (3 files). `HSTTIME` fits TIME-OBS + exposure
  in all three, so `UTC-OBS` is probably early by that much. [V/I]
- One 2000 file (541713) has `UTC-OBS = Null`. [V]

### AOB/PUEO with KIR (`aobir`), and visible (`aobvis`)
- KIR: first light Sep 1997; 0.0348"/pixel, 36" x 36"; may store cubes or co-adds. [R] CADC data to Nov 2011. [V]
- `UTC-OBS`/`UTIME`, `INTTIME`, `NAXIS3`. `HSTTIME` is 3 to 9 s earlier than `UTC-OBS`. Cause unknown. [V]
- `aobvis` files say `INSTRUME = 'focam'`. [V]

### CFHT-IR
- Nov 2000 to 2005 (CADC to Nov 2005). 0.2"/pixel, 3.5' field. [R/V] `UTC-OBS`, `MJD-OBS`; CADC agrees to 0.04 s in 3 files. [V]

### Older cameras
- **FOCAM**: single CCD imager at prime or Cassegrain; manual dated Aug 1994; CADC to Sep 1996. 1991 sample has
  `UTIME = 00:00:00.0`; CADC then uses `HSTTIME`. Fields differ by CCD. [R/V]
- **MOCAM**: 0.21"/pixel, 14' x 14', four 2K CCDs (astro-ph/9609118). [R] `UTIME`, `MJDATE`, `INTTIME`. CADC to Nov 1995. [V]
- **HRCam, PALILA, Redeye**: 1991-1992 samples have only `UTIME` and `HSTTIME`; there is no `DATE-OBS`. [V]
- **OSIS, SIS**: `UTIME`, `MJDATE`, `INTTIME`. [V] CADC labels these "spectrum" even for images. [V]
- Others at CADC labelled image: BEAR, COUDE_F8, CCD, GECKO, SPIRou. Not looked at further, except that COUDE_F8
  has spectra of Comet Austin.

### Known timing faults: what CFHT publishes
- Event log of July 2018
  (https://www.cfht.hawaii.edu/en/science/ObservatoryLog/reports/Observatory_event_log_07_11_18.pdf): the line
  "1/1/17 fits header exp end time off by 1.5 sec; start off by up to 6 secs" is under **MegaCam only**. The WIRCam
  and SITELLE sections have no timing entry. [R]
- WIRCam history (https://www.cfht.hawaii.edu/Instruments/Imaging/WIRCam/WIRCamHistory.html) and I'iwi manual
  (https://www.cfht.hawaii.edu/Instruments/Imaging/WIRCam/IiwiVersion1Doc.html): source of the WIRCam quotes.
- WIRCam news (https://www.cfht.hawaii.edu/Instruments/Imaging/WIRCam/News.html): the 2016 UNDEFINED lines.
- No published statement on clock accuracy was found for any camera except the WIRCam "few milliseconds".

## 4. Published astrometry (part B)

How a match was made: MPC time against exposure start + half the exposure, on nights when CADC lists the object as target,
or when a published table names the image, or when the position lies in the field.

| Camera | Observations matched | Object-nights | Objects | Nights | Reported minus header middle |
|---|---|---|---|---|---|
| CFH12K | 492 | 241 | 150 | 64 | -1.11 to +0.85 s, median -0.26 |
| MOS imaging | 96 | 46 | 26 | 13 | -0.72 to +1.37 s, median +0.07 |
| UH8K | 28 | 10 | 10 | 3 | -0.51 to +0.35 s, median -0.16 |

The file also has 125 more CFH12K observations from the same published triplets whose exposure I did not check, and
2 MOS records of 1993 SC (Jan 1995) whose time is close to the **start** of the exposure, not the middle.
Matches were kept only within 1.5 s, so the spreads above cannot show larger errors. For scale: of 350 MPC
observations of CFH12K named targets on the same UT day, 295 matched on CADC time, 35 more on header time, 20 did not match.

Best test sets:
- **Trujillo, Jewitt & Luu 2001** (https://arxiv.org/pdf/astro-ph/0104104), Table 3: CFHT image number, date, UT
  and object for CFH12K, Feb 1999, Sep 1999, Mar-Apr 2000. Independent evidence of the camera. The first image of the triplet
  matched the MPC time for all but two objects tested: 1999 CX118 (first image not reported) and 1999 DC2 (no 568
  records that day). For 502425 and 502427 (8 Sep 1999) the table and the MPC each list three times but share only two; the header agrees with the MPC time.
- **Irregular satellites, CFH12K:** Uranus XVI-XX (18-21 Jul 1999, 24 Jul 2001), Saturn XIX-XXI (23-24 Sep 2000), Jupiter XXX, XXXI
  (9 Dec 2001). The MPC API accepts names such as "Uranus XIX".
- **MOS:** Veillet/Balam recoveries of TNOs, NEAs and comets (Feb, May, Oct 1998; May-Jun 1997), for example 1997 CQ29,
  1997 RT5, 1998 HH49, 110P, 49P; Uranus XVI (26-28 Nov 1997).
- **UH8K:** 1994 GV9 and 1997 GA45 (3 Apr 1997; Gladman et al. 1998, astro-ph/9806344, says UH8k on CFHT); 1998 HH151, HJ151, HK151,
  HL151, HM151, HP151, HQ151, HR151 (28-29 Apr 1998, CADC fields ECL003-ECL142; camera from time and pointing).
- **Good test of the 2000 fault:** 1999 CY118, 1999 CQ133, 1998 WA31 and others, 1-7 Jan 2000. They fail on CADC time and pass on header time.

Not every 568 record is from CFHT. UH 2.2-m, Keck, Subaru and others share the code. For example the 1996-1997 records of
1996 TL66 and 1996 TO66 match no CFHT exposure.

## 5. Searched, nothing found

- **WIRCam.** Listed all 17,041 target names at CADC. Solar system names: 1999 JU3 (Aug 2007), 2005 UD (Sep-Nov 2008),
  C/2006 OF2 (Jul 2007), 6P (Jun 2008), Pluto (Jun 2008), Varuna (Feb 2011), 2016 HO3 (2023B). MPC has no 568 or T14 record of
  any of them on those dates. A name that does not look like an asteroid could have been missed. Web searches for WIRCam
  asteroid, TNO, comet, satellite or occultation astrometry found none. None of the 723 published T14
  observations that were checked on 2026-12-28 has band J, H or K.
- **SITELLE.** 375 target names, none in the solar system. Web search for comets: none.
- **AOB/KIR.** 80 asteroid or comet names (binary searches, Titan and others). No 568 or T14 record on those UT days.
- **CFHT-IR.** 49 names (Doressoundiram TNO colours, Veillet). No record on those days.
- **SIS** 3 names, **OSIS** 2 (1999 SL5, 2000 PO30), **FOCAM** 1 (1991 YA, Jul 1995): no 568 record on those dates.
- **HRCam, PALILA, Redeye, COUDE_F8, aobvis:** only planets, Pluto, moons or Comet Austin in the names. Not matched one by one; Pluto has no
  568 record from 1990 to 2011.
- **MOCAM:** no solar system name in 293.
- MANOS and Petit et al. were not followed up as papers. Petit's CFH12K targets were included through their CADC names.
- Web searches for a timing fault in CFH12K, WIRCam (including exoplanet eclipse papers) or SITELLE: none found.
- Could not be read: `~veillet/cv_tnos.html`, `cv_neas.html`, `WW31_discovery.html`, `fitsdic.html` (404 now; search summaries say Veillet used
  MOS from 1997 and CFH12K later); the Wayback Machine (429); the Dec 2020 event log and `fits_guide.html` (hosts
  `komotest-www` and `rpm.cfht.hawaii.edu` did not answer); the event log folder (403).

## 6. Not finished

- How often WIRCam `UTC-OBS` is wrong is from about 70 files only. Always reading `SLDATEnn` avoids the question.
- Exact dates of the bad CADC times (CFH12K 2000; rounding in AOB and MOS) were not mapped. Reading headers avoids it.
- CFHT clock accuracy to 1 s is unproven for every old camera.
- Field size of MOS, OSIS, SIS and FOCAM for each detector was not collected.

## 7. Practical details

- Header only: `https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/raven/files/cadc:CFHT/<file>?META=true`. Old files end in `.fits`,
  recent ones in `.fits.fz`; a wrong name returns 403 "permission denied", not 404.
- `DATE-OBS` formats seen: `YYYY-MM-DD`, `YYYY/MM/DD`, `DD/MM/YY`, `DD-MM-YY`, `Null`, missing.

# smoka_hsc cassettes

Two short lists in the format of SMOKA's yearly lists of HSC exposures
(`https://smoka.nao.ac.jp/status/obslog/HSC_<year>.txt`). **They are made up.** SMOKA's
`robots.txt` asks robots to stay away, and NAOJ has not been asked yet whether lines of
its lists may be copied. So no line of a real list is here.

- `HSC_2015_example.txt`: 13 exposures of 2015-01-25. 11 of them do not exist
  (`HSCA900001XX` to `HSCA900011XX`). `HSCA021802XX` and `HSCA021804XX` do exist. Their
  number, start, exposure time and object name are in CADC's public copy (the
  cassette of `cadc_subaru`), and their pointing is the centre of CADC's square. Their
  filter, altitude and image quality are made up.
  `HSCA021804XX` is the exposure of a published observation of the centaur 2001 XZ255:
  K01XP5Z, 2015-01-25T13:45:47.980Z, RA 177.77479, Dec 3.90456 (T09, reference `~8r3J`).
- `HSC_2019_example.txt`: 7 exposures that do not exist (`HSCA900101XX` to
  `HSCA900107XX`). The start of `HSCA900104XX` is written as `07:14:60.000`. Two
  starts in the real lists have 60 seconds too.

The spacing of the columns was compared with the real lists, which a person saved in a web
browser on 2026-12-30: the function that wrote these files, given the values of 572 real
lines, writes them without any difference.

What the 12 real lists from 2014 to 2025 show (2026-12-30):

- 179,508 exposures, each on one line of the same length, with one header line. 152,738
  are exposures of the sky.
- The columns are the same in all lists. The help page does not name all of them
  (it leaves out `FITS_SIZE[MB]`, and four columns after `OBJECT2`).
- Two starts have 60 seconds: `HSCA173684XX` and `HSCA294144XX`.
- `HSCA246800XX` has the mode `NOP`.
- 1,523 exposures have the type OBJECT and a LAUNCHER mode. 1,338 of them are
  called TEST. Most of the other 185 have names of real fields.
- Two exposures have an exposure time of 0 s: `HSCA006026XX` and `HSCA027536XX`.
- Every line ends with a space. The examples keep it.

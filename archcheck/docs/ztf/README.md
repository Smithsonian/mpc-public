# ZTF (I41): what was searched, and what was found

Written 2026-12-29 by a coding agent, from live checks on that day. The adapters
are `irsa_ztf` (exposures) and `fink_ztf` (detections).

## Summary

- **Exposures:** IRSA is the official archive. It can be searched by time and
  position, and gives the corners of each CCD quadrant.
- **Detections:** ZTF sends public alerts, and brokers store them. The Fink
  broker can be searched by position and date, without a login.
- An alert proves that ZTF detected something there. A missing alert proves
  nothing, so Fink can only confirm.
- **Many published ZTF observations are 15 s early.** They give the start of the
  exposure, not the middle.
- **IRSA does not list every exposure** from about September 2021 on.

## Which start time is right

IRSA gives three start times for the same exposure, all in UTC:

| Name | Where | Compared with `obsdate` |
| --- | --- | --- |
| `obsjd` (also the alert's `jd`) | search table, header, alert | 0 to 1.1 s earlier (4872 rows, 2018 to 2026) |
| `obsdate` | search table | used by `irsa_ztf` |
| `SHUTOPEN` | image header only | 0.5 s later (6 headers); 0.63 and 0.65 s in two from 2018 and early 2019 |

`SHUTCLSD - SHUTOPEN` is 29.96 to 30.01 s for exposures of 30 s. So `SHUTOPEN` is
the best start time, but reading it needs the start of a 38 MB image file. A
submitter may use any of the three. With times rounded to 0.00001 day, an
honest time can be about 1.5 s from ours. So the I41 tolerance is 2 s.

## Published observations that are 15 s early

208 published I41 observations of six numbered asteroids, 2018-09 to 2022-08, were
compared with IRSA's raw exposure list by time (`published_observations.csv`):

| Dates | Observations | Reported time |
| --- | --- | --- |
| 2018-09 to 2020-06 | 157 | the start of the exposure, all of them |
| 2021-05 to 2022-08 | 42 | the middle of the exposure |
| 2021-11 | 9 | no exposure on IRSA's list |

None of the 208 is between 2020-06-20 and 2021-05-08. One more asteroid, (2019),
has a start time on 2020-12-20 and a middle time on 2021-01-04. This agrees with
a report to the MPC that the change was on 2020-12-22.

A new submission with this error gets REJECT / START_TIME for every date (decided by
Matt, 2026-12-29). This is safe although IRSA's lists are not complete: ZTF is one
camera, so the start of one exposure cannot be the middle of another. If IRSA does
not answer, the result is UNVERIFIED, because Fink is then only a fallback.

## Exposures that IRSA does not list

- The 9 observations above are all from November 2021. For one of them
  (2021-11-14 08:42), the raw list has no exposure for 204 s, on a night with one
  about every 41 s. So the exposure is missing from the raw list too.
- Rows have an access group, `ipac_gid`: 1 for the public survey, 2 and 3 for the
  private programs. At two fields with 4872 rows, group 3 has no row after
  2021-09-05. We think that later exposures of group 3 were never released. We did
  not confirm this with IRSA.
- Delay from the night to the release: about 60 days for group 1 now, and about
  550 days for groups 2 and 3 (up to 993 days for 2018 data).
- For 2018-09 to 2021-08, all 169 published observations have an exposure.

So `irsa_ztf` can reject from 2018-04-01 to 2021-08-31. After that it can only
confirm, or reject a wrong time during an exposure that it has.

## Fink

What was checked, with `POST /api/v1/conesearch` and `/api/v1/sso`:

- The newest alert seen was from 2026-12-24. The first alerts are from 2019-11-01.
- Fink holds only part of what the MPC published: for three asteroids in 2020 to
  2022, 30 of 110 observations. It also has many detections that the MPC does not
  have.
- Where both exist, positions agree to 0.1 arcsec.
- The search gives one row for each ZTF object, and the date range applies to the
  first detection of that object. In a test of 14 known detections, a range of
  0.04 days found 11. The other 3 were on objects with more than one detection.
- Without a date range, it found 8 of 14, with no warning. The adapter always
  sends one.
- Fink gives no exposure time. `fink_ztf` uses 30 s, the public survey's value.
  All 32 alerts that were found at IRSA have 30 s.
- It leaves out a column that it does not know, with no error.
- An alert is for anything that changes: also variable stars and supernovae.

Using Fink sends it the position and time of each observation that is checked. This
is acceptable, also for submissions that are not published (decided by Matt,
2026-12-29).

## Tests of the adapters

- `fink_ztf`: 12 alerts of asteroid (2019) from December 2026, checked as
  observations with the middle of the exposure: 11 PASS, 1 UNVERIFIED. This tests
  the search, not ZTF's times, because the observations came from Fink itself.
- `irsa_ztf`: the first 6 published observations that were checked, from 2018, give
  REJECT / START_TIME, as expected.
- **A balanced sample of 39 published observations**, one request at a time
  (finished 2026-12-29). Every result was as expected:

  | Observations | Number | Result |
  |---|---|---|
  | 2018 to 2020 | 18 | REJECT / START_TIME |
  | 2021 and 2022, exposure listed by IRSA | 12 | PASS, within 1.2 s of the mid-time |
  | November 2021, exposure not listed by IRSA | 9 | UNVERIFIED (6 INCONCLUSIVE; 3 SOURCE_DOWN, IRSA did not answer) |

  It took about 48 s for each observation (median).
- **IRSA was slow.** One request took 8 to 25 s, and often 0 bytes came in 40 s when
  several were sent at the same time. Send one at a time. When IRSA does not
  answer, the result is UNVERIFIED, or Fink confirms.

## Other services

| Service | Result |
| --- | --- |
| ANTARES | Answers, and holds ZTF alerts. Not tested further |
| ALeRCE | The old address did not answer in 30 s. A newer one answered. Not tested further |
| Lasair | One address tried, HTTP 404. Not tested further |
| University of Washington alert archive | One large file for each night. The best way for the MPC to hold its own copy of all public alerts |
| IRSA light curves (`ztf_objects_dr*`) | For fixed positions, so not for moving objects. Not tested |
| IRSA source lists for each image | Not tested. They could show faint detections that have no alert |
| IRSA moving object search (MOST) | It needs an orbit. Not tested |

## Not covered

- The Palomar Transient Factory (PTF, I41 until 2017). IRSA has it in other tables.
- Positions measured in added (stacked) images.

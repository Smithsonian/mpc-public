# cadc_cfht cassettes

Recorded live from CADC's TAP service
(`https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/argus/sync`) with the adapter's
own `build_query`: first on 2026-12-09, as VOTable on 2026-12-11, and again
on 2026-12-15, when the query stopped asking for `intent = 'science'`. The
row did not change.

- `tap_1605920_150.121_2.206.xml`: raw MegaCam sky exposures starting in a
  window round 2013-01-17 13:10 UTC at RA 150.1208, Dec 2.2057 (COSMOS). One
  row: exposure `1605920o`, 120.115 s, proposal 13AD99.
- `tap_empty.xml`: the same position in Hawaiian daytime; no rows.
- `tap_bad_column.txt`: the HTTP 400 body for a query naming a missing column.

What the live service showed (2026-12-09):

- `caom2.Observation` joined to `caom2.Plane` answers a time-and-position query
  in about 0.5 s (`ivoa.ObsCore` is as fast with a time window, but a query
  without one took 34 s). Sky exposures have `type = 'OBJECT'`, with
  `intent = 'science'` or `'calibration'`; raw ones are
  `calibrationLevel = 1`.
- `time_bounds_lower` and `time_bounds_upper` are MJDs whose difference equals
  `time_exposure` (seconds). TAP writes a value without its trailing zeros,
  so some have five decimals and some seven.
- `position_bounds` is the mosaic outline, `polygon ra dec ...` (about 1 by 1
  degree).

Checked against the raw headers (2026-12-14). The headers are public at
`https://ws.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/data/pub/CFHT/<id>.fits.fz?fhead=true`
(the full file name is needed; without `.fits.fz` the service answers 401):

| Keyword | 1605920o | 1605921o | 1605958o |
|---|---|---|---|
| `TIMESYS` | UTC | UTC | UTC |
| `UTC-OBS` (start) | 13:10:04.22 | 13:22:26.94 | 14:39:43.30 |
| `MJD-OBS` (start) | 56309.5486600 | 56309.5572563 | 56309.6109179 |
| `EXPTIME` (s) | 120.115 | 120.086 | 120.049 |

`time_bounds_lower` equals `MJD-OBS` and `time_exposure` equals `EXPTIME`, so
the adapter's START, UTC and MJD declaration is right. SSOIS's mid-times for
the same exposures (13:11:03, 13:23:25, 14:40:43) are 1.28 s, 1.99 s and
0.33 s earlier than the header mid-times. That is why SSOIS is not a
fallback for T14.

Recorded on 2026-12-28, for the shutter times:

- `tap_2170764o.xml` and `tap_2074708o.xml`: one exposure each, from the
  adapter's own query at the position of a published T14 observation.
- `header_2170764o.txt` and `header_2074708o.txt`: the first 5040 bytes of the
  raw files (`Range: bytes=0-11519`, cut after the last card that is used).

| Keyword | 2074708o (2017-01-29) | 2170764o (2017-09-13) |
|---|---|---|
| `UTC-OBS` (start) | 06:05:33.67 | 09:52:14.13 |
| `SHUTOPEN` | 0.0000 | 09:52:16.455 |
| `SHUTCLOS` | 0.0000 | 09:53:36.467 |
| `EXPTIME` (s) | 600.046 | 80.047 |
| Published mid-time | 06:10:36.422 | 09:52:56.496 |

The published time of 2170764o is 0.04 s after the middle of the shutter
times, and 2.35 s after the mid-time from `UTC-OBS`. CFHT's event log says, for
2017-01-01: "fits header exp end time off by 1.5 sec; start off by up to 6
secs"
(https://www.cfht.hawaii.edu/en/science/ObservatoryLog/reports/Observatory_event_log_07_11_18.pdf).

A raw file that is not public yet answers HTTP 401, for its header too.

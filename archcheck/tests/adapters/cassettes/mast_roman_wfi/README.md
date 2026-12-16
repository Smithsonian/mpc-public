# mast_roman_wfi cassettes

Every file here was recorded from the live MAST Roman WFI Mission Search API
(`POST https://mast.stsci.edu/search/roman_wfi/api/v0.1/search`) on
2026-12-12, with no token. Each answer is the reply to the adapter's own
query (`MastRomanWfiAdapter.build_query`), unchanged. The data are public
commissioning data, with no exclusive-access period.

The files:

- `search_dataset_k.json`: one hour of commissioning dataset K (program
  1083), 2026-09-30 17:00 to 18:00 UTC, region RA 303.1, Dec -19.9, radius
  0.2 degrees. 180 rows, all single detectors of imaging exposures
  (`dataset_category` "detector", `exposure_type` "WFI_IMAGE").
- `search_two_exposures.json`: 2026-09-30 16:20 to 16:31 UTC, region RA
  303.12, Dec -19.96, radius 0.02 degrees (at the gap between detectors WFI01
  and WFI10). Three exposures of 294.11 s (starts 16:20:28, 16:25:38,
  16:30:48), each with detectors WFI01, WFI02, WFI10 and WFI11, plus 12
  mosaic rows (`dataset_category` "skycell"). 24 rows.
- `search_mixed_kinds.json`: 2026-10-30 09:50 to 10:20 UTC, region RA
  268.81, Dec 65.29, radius 0.02 degrees. 14 imaging rows, 18 spectral rows
  (`exposure_type` "WFI_SPECTRAL") and 49 mosaic rows.
- `search_empty.json`: the dataset K query one year earlier. No rows,
  `totalResults` 0.
- `search_bad_query.json`: the body of the HTTP 422 answer to a request with
  `"radius": "abc"`. The adapter never sends such a request; this is what
  MAST says to one it cannot read.

To record them again, run from `archcheck/` (this sends one query):

```bash
uv run python - <<'EOF' > tests/adapters/cassettes/mast_roman_wfi/search_dataset_k.json
import json
from archcheck.adapters.mast_roman_wfi import SEARCH_URL, MastRomanWfiAdapter
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import parse_utc

adapter = MastRomanWfiAdapter()
window = TimeWindow(
    start_mjd=parse_utc("2026-09-30T17:00:00"), end_mjd=parse_utc("2026-09-30T18:00:00")
)
region = SkyRegion(ra_deg=303.1, dec_deg=-19.9, radius_deg=0.2)
body = adapter.build_query(window, region)
print(json.dumps(adapter.http.request_json("POST", SEARCH_URL, json_body=body), indent=1))
EOF
```

The other files use the times and regions listed above.

## What the live service showed (2026-12-12)

- **Columns.** The column list
  (`https://mast.stsci.edu/search/util/api/v0.1/column_list?mission=roman_wfi`)
  has 138 columns, including every column the adapter asks for, and
  `exposure_end_time`, `effective_exposure_time`, `time_mean` (mosaics
  only) and `visit_start_time`. There is no mid-time column. `mission=roman`
  gives the same list. Each row also carries `ArchiveFileID`, `fileType`,
  `includedLevels` and `search_key`.
- **Times.** `exposure_start_time` looks like `2026-09-30T16:20:28.4910000`:
  seven decimals, no zone letter. On all 4,320 detector rows of program
  1083, `exposure_end_time` - `exposure_start_time` = `exposure_time` +
  3.162 s (one detector read). The metadata in one file
  (`r0108301001001001001_0001_wfi01_f146_cal.asdf`, its first 600 kB read
  through MAST's download link) give the same start, end and
  `exposure_time` (294.10974 s), `frame_time` 3.16247 s, and a read pattern
  of 93 science reads (MA table IM_294_16). 93 x 3.16247 s =
  `exposure_time`. So `start_time` is the start of the reset read before the
  science reads, and `exposure_time` leaves that read out, although its
  description says it starts "at the start of the first reset/read".
  `effective_exposure_time` equals `exposure_time` on these rows. The
  adapter gives the core `exposure_time` + `exposure_frame_time` as the
  exposure length, which equals end - start to the millisecond. (Adapters
  never convert times, so it does not subtract the two times.) Spectral
  rows have a longer read: `exposure_frame_time` 5.14116 s.
- **Outline.** `s_region` is `POLYGON ICRS  ra1 dec1 ...` with two spaces
  after `ICRS`, four corners, in degrees. Mosaic rows have outlines too, and
  so do darks and flats.
- **Kinds of row.** `dataset_category` holds "detector" or "skycell" in the
  answers seen. The column's description also lists "microlensing" and
  "spectra"; no such row was found. `exposure_type` "WFI_IMAGE",
  "WFI_SPECTRAL", "WFI_IM_DARK" and "WFI_FLAT" were all seen on "detector"
  rows. Mosaic rows have no `exposure_type` and no `detector`, and their
  `exposure_start_time` is the start of their first exposure, so a time
  search finds them.
- **Time range.** `low..high` includes both ends. A `T` or a space, and
  fractions of a second, are all read.
- **Cone.** The cone is tested against each detector's outline: a 1 arcsec
  cone 277 arcsec from the centre of WFI01, but inside it, finds WFI01; one
  30 arcsec outside its corner finds nothing.
- **Unknown column.** A condition on a column that does not exist is
  IGNORED. The answer is HTTP 200, with no message, and the condition is
  echoed in `search_params` as if it had been used. The adapter therefore
  checks that every row starts inside the range it sent.
- **Count and limit.** With `skip_count` false, `totalResults` is the number
  of all matching rows (8,999 for program 1083 with a limit of 3). With
  `skip_count` true it is -1. A limit of 100,000 was accepted and echoed;
  the service's own largest limit is not known. Rows are sorted by distance
  from the target, then by dataset name.
- **Errors.** A request the service cannot read gets HTTP 422 with a JSON
  `detail` list. A time it cannot read (`"yesterday..today"`) gets HTTP 500,
  which the adapter treats as an outage.
- **Download links.** `get_product_dl_info?product_name=<file>` answers with
  a presigned S3 link (bucket `roman-hlpp-arch-stor-l2-ops`, us-east-1).
  STScI says to treat these links as secrets; none is stored here.

Not yet known:

- When a row first appears after an exposure, and whether `s_region` is
  filled then. All rows seen were commissioning data at levels "1, 2, 4".
- The meaning of `exposure_data_problem`, which is "?" on every row seen.
- Any rate limit, and the service's largest row limit.

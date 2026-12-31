"""Adapter for Subaru HSC exposures at SMOKA (T09), authoritative, confirms only.

Archive documentation: https://smoka.nao.ac.jp/help/help_afl.jsp ("List of All Frames")
Endpoint used:        GET https://smoka.nao.ac.jp/status/obslog/HSC_<year>.txt
Published rate limit: none published; 1 request every 10 s, 1 at a time.

**Ask NAOJ before the first live use.** SMOKA's ``robots.txt`` asks every robot
to stay away from the whole site. So this source must stay "testing", and its
live test must not run, until the National Astronomical Observatory of Japan
(NAOJ) has agreed. ``docs/subaru/README.md`` lists what to ask.

SMOKA is the public archive of the Subaru Telescope. For Hyper Suprime-Cam (HSC)
it publishes one text file for each year, with one line for each exposure. The
adapter reads these files. It sends no search. One file of 2 to 7 MB serves every
night of its year.

Conventions (checked on 2026-12-30 against 384 raw headers; see
``docs/subaru/README.md``):

* ``DATE_OBS`` and ``UT_STR`` are the UTC date and time of the start of the
  exposure, to 0.001 s. ``EXPTIME`` is in seconds. They equal the raw header's
  ``DATE-OBS``, ``UT-STR`` and ``EXPTIME``. No exposure crosses 0h UTC, because
  that is early afternoon in Hawaii.
* The shutter needs about 1.8 s more than ``EXPTIME``. Most observers report the
  middle between the header's ``UT-STR`` and ``UT-END``. That is about 0.9 s
  after ``UT_STR + EXPTIME / 2``. The lists do not give ``UT-END``. So T09 has a
  larger time tolerance (``STATION_TOLERANCES``).
* Some starts are written with 60 seconds, for example ``07:14:60.000`` for
  HSCA173684XX. This is what rounding 59.9996 to three decimals gives, so it is read as
  07:15:00.000. Two exposures of the 12 lists have it. NAOJ should confirm it
  (``docs/subaru/README.md``).
* ``RA2000`` and ``DEC2000`` are the telescope pointing. The position angle of
  the camera is not given. So the footprint is a circle (``hsc_field``).
* The ecliptic coordinates in the files are wrong for some nights
  (2023-01-13 to 2024-04-16). The adapter does not use them.
* Exposures of the sky have ``DATA_TYP`` OBJECT or STANDARD_STAR. Focus and
  calibration frames have other types and are left out. So are frames whose
  object is called TEST, and two frames with an exposure time of 0 s. ``OBS_MOD`` does not decide: 184 exposures of real
  fields, for example COSMOS, have the mode LAUNCHER, like most tests. The sets
  below hold every type and mode of the 12 lists from 2014 to 2025. A type or a
  mode that is not known is an error.

What the lists cannot show:

* An exposure is listed only when it is public, 18 months or more after the
  night. The registry entry ends at the last month that SMOKA says is public.
* A few single exposures are missing (``docs/subaru/README.md``).
* T09 is the whole telescope, and HSC is one of its cameras.

So a missing exposure proves nothing, and ``covers_all_telescopes`` is false.

The lists change when more data become public. So the adapter keeps each list in
memory for ``CACHE_SECONDS``. This source never rejects because an exposure is
missing. So an old list can lose a confirmation. It could confirm a wrong
observation only if SMOKA corrected or removed an exposure less than a day ago.
The core keeps no cache.

If a list cannot be loaded or used, the adapter remembers the error for
``RETRY_SECONDS``. Without this, a batch with 100 nights would ask for the same bad
file 100 times. This holds also when SMOKA refuses the request.

A list does not say how many exposures it should have. So the adapter compares it
with ``ROWS_SEEN``, the number of exposures on 2026-12-30, and with every longer list
that it has read since its start. The lists grow, so a smaller number means that the
file is not complete, or that SMOKA removed exposures. Both need a person to look. A
new list that is cut off after a whole line, but is still longer than that, is not
noticed. It can only cost a confirmation, because this source never rejects.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import ClassVar

from archcheck.adapters.base import (
    AdapterError,
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    HttpClient,
    SkyRegion,
    TimeWindow,
)
from archcheck.adapters.hsc_field import FIELD_RADIUS_DEG, field_footprint
from archcheck.footprint import angular_separation_deg

LIST_URL = "https://smoka.nao.ac.jp/status/obslog/HSC_{year}.txt"
CACHE_SECONDS = 86_400.0
RETRY_SECONDS = 3_600.0

# Exposures in each list on 2026-12-30. A list with fewer is cut off, or SMOKA
# removed exposures. Both need a person to look at it.
ROWS_SEEN = {
    2014: 8566,
    2015: 15089,
    2016: 23239,
    2017: 19451,
    2018: 12055,
    2019: 20532,
    2020: 21287,
    2021: 16259,
    2022: 9034,
    2023: 13053,
    2024: 13735,
    2025: 7208,
}

# The columns that the adapter reads. OBJECT2, the object name, comes after them.
# It may hold spaces, so it is read by its place in the line.
NEEDED = (
    "FRAME_ID",
    "DATE_OBS",
    "FILTER",
    "RA2000",
    "DEC2000",
    "UT_STR",
    "EXPTIME",
    "DATA_TYP",
    "OBS_MOD",
)
FRAME_ID = re.compile(r"HSCA[0-9]{6}XX")
UT_STR = re.compile(r"([0-9]{2}):([0-9]{2}):([0-9]{2})(\.[0-9]+)")
SEXAGESIMAL = re.compile(r"([+-]?)([0-9]{2}):([0-9]{2}):([0-9]{2}(?:\.[0-9]+)?)")

SKY_TYPES = frozenset({"OBJECT", "STANDARD_STAR"})
OTHER_TYPES = frozenset(
    {"BIAS", "DARK", "DOMEFLAT", "SKYFLAT", "FOCUSING", "FOCUS", "TEST"}
)
MODES = frozenset(
    {
        "IMAG",
        "IMAG_N",
        "IMAG_5",
        "IMAG_VGW",
        "IMAG_N_VGW",
        "IMAG_5_VGW",
        "IMAGING",
        "IMAG_LAUNCHER",
        "LAUNCHER",
        "TOOLS",
        "NOP",
    }
)
# Test frames have DATA_TYP OBJECT too. Their object name says that they are tests.
TEST_NAME = "TEST"


@dataclass(frozen=True)
class YearList:
    """One yearly file: the lines of each date, and how long it may be used."""

    use_until: float
    columns: tuple[str, ...]  # the column names up to OBS_MOD, in order
    name_at: slice  # the place of OBJECT2 in a line
    lines: dict[str, list[str]]  # DATE_OBS -> lines


class SmokaHscAdapter(ArchiveAdapter):
    """HSC sky exposures from SMOKA's yearly lists."""

    name: ClassVar[str] = "smoka_hsc"
    obscodes: ClassVar[frozenset[str]] = frozenset({"T09"})
    time_scale = "UTC"
    time_convention = "START"

    rate_limit_per_s: ClassVar[float] = 0.1
    timeout_s: ClassVar[float] = 180.0
    # A night has at most a few hundred exposures.
    max_rows_per_query: ClassVar[int] = 5_000
    max_region_deg: ClassVar[float] = 3.0
    max_exptime_s: ClassVar[float] = 3600.0
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"smoka.nao.ac.jp"})

    def __init__(
        self, http: HttpClient | None = None, credential: str | None = None
    ) -> None:
        """Create the adapter with no list in memory."""
        super().__init__(http, credential)
        self._years: dict[int, YearList] = {}
        # Year -> (time of the next try, error) for a list that cannot be used.
        self._bad_years: dict[int, tuple[float, AdapterError]] = {}
        # The most exposures seen in each list. Tests with short lists replace this.
        self.rows_seen = dict(ROWS_SEEN)

    def find_exposures(
        self,
        obscode: str,
        window: TimeWindow,
        region: SkyRegion,
        ids: Sequence[str] = (),
    ) -> list[Exposure]:
        """As the base class, but a list with a bad row is kept only for a short time."""
        try:
            return super().find_exposures(obscode, window, region, ids)
        except ArchiveAPIError:
            # The rows are checked after the list is stored. SMOKA may repair the
            # row, so ask for the list again after RETRY_SECONDS.
            limit = self.http.clock() + RETRY_SECONDS
            for day in self._days(self.query_window(window)):
                known = self._years.get(int(day[:4]))
                if known is not None and known.use_until > limit:
                    self._years[int(day[:4])] = replace(known, use_until=limit)
            raise

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, str]]:
        """Return the sky exposures of the window's dates whose field meets the region.

        SMOKA gives a whole year in one file, so the adapter selects on date and
        position itself. The base class then applies the time window exactly.
        """
        rows = []
        for day in self._days(window):
            year = self._year(int(day[:4]))
            for line in year.lines.get(day, ()):
                row = _row(line, year)
                if not _is_sky(row):
                    continue
                distance = angular_separation_deg(
                    *_pointing(row), region.ra_deg, region.dec_deg
                )
                if distance <= FIELD_RADIUS_DEG + region.radius_deg:
                    rows.append(row)
        return rows

    def _exposure(
        self, row: dict[str, str], obscode: str, region: SkyRegion
    ) -> Exposure:
        exptime = _number(row, "EXPTIME")
        if not 0.0 < exptime <= self.max_exptime_s:
            raise ArchiveAPIError(
                f"SMOKA {row['FRAME_ID']} has exposure time {exptime} s. Expected a"
                f" positive value up to {self.max_exptime_s} s."
            )
        return self.exposure(
            exposure_id=row["FRAME_ID"],
            time_native=_start(row),
            exptime_s=exptime,
            coverage=self.area(field_footprint(*_pointing(row))),
            extra={
                "filter": row["FILTER"],
                "data_type": row["DATA_TYP"],
                "observation_mode": row["OBS_MOD"],
            },
        )

    def _days(self, window: TimeWindow) -> list[str]:
        """The UTC dates that the window touches, as DATE_OBS writes them."""
        first = date.fromisoformat(self.utc_isot(window.start_mjd)[:10])
        last = date.fromisoformat(self.utc_isot(window.end_mjd)[:10])
        return [
            (first + timedelta(days=i)).isoformat()
            for i in range((last - first).days + 1)
        ]

    def _year(self, year: int) -> YearList:
        """The list of one year, from memory or from SMOKA."""
        now = self.http.clock()
        known = self._years.get(year)
        if known is not None and now < known.use_until:
            return known
        bad = self._bad_years.get(year)
        if bad is not None and now < bad[0]:
            raise type(bad[1])(f"{bad[1]} (not asked again yet)")
        try:
            text = self.http.request_text("GET", LIST_URL.format(year=year))
            known = _parse(text, year, now, self.rows_seen.get(year, 0))
        except AdapterError as exc:
            self._bad_years[year] = (now + RETRY_SECONDS, exc)
            raise
        self._years[year] = known
        # The lists only grow. So the next one must have at least as many exposures.
        self.rows_seen[year] = sum(len(day) for day in known.lines.values())
        return known


def _parse(text: str, year: int, now: float, at_least: int = 0) -> YearList:
    """Read one yearly file. Raise ArchiveAPIError if any line looks wrong.

    A file that is cut off must not look complete. So the text must end with a
    line break, every line must be as long as the first one, and the file must
    have ``at_least`` this many exposures.
    """
    if not text.startswith("#FRAME_ID"):
        raise ArchiveAPIError(f"SMOKA list {year} has no header line: {text[:80]!r}")
    if not text.endswith("\n"):
        raise ArchiveAPIError(f"SMOKA list {year} ends in the middle of a line")
    header, *body = text.splitlines()
    names = tuple(header.lstrip("#").split())
    # The code below takes the first two columns by their place, and all others by
    # their name. So a name must not come twice.
    if names[:2] != ("FRAME_ID", "DATE_OBS") or len(set(names)) != len(names):
        raise ArchiveAPIError(f"SMOKA list {year} has its columns in another order")
    missing = [c for c in NEEDED if c not in names]
    if missing:
        raise ArchiveAPIError(
            f"SMOKA list {year} lacks {missing}; the format may have changed"
        )
    columns = names[: names.index("OBS_MOD") + 1]
    after = names[len(columns) :]
    if any(c not in columns for c in NEEDED) or after[:1] != ("OBJECT2",):
        raise ArchiveAPIError(f"SMOKA list {year} has its columns in another order")
    try:
        name_at = slice(
            header.index(" OBJECT2 ") + 1,
            header.index(f" {after[1]} ") if len(after) > 1 else None,
        )
    except ValueError as exc:
        raise ArchiveAPIError(f"SMOKA list {year} has another header") from exc
    lines: dict[str, list[str]] = {}
    seen: set[str] = set()
    rows = [line for line in body if line.strip()]
    for line in rows:
        cells = line.split(None, 2)
        if (
            len(line) != len(rows[0])
            or len(cells) < 3
            or not FRAME_ID.fullmatch(cells[0])
            or not _is_date_of(cells[1], year)
        ):
            raise ArchiveAPIError(f"SMOKA list {year} has a bad line: {line[:120]!r}")
        if cells[0] in seen:  # a line twice may hide that another one is missing
            raise ArchiveAPIError(f"SMOKA list {year} has {cells[0]} twice")
        seen.add(cells[0])
        lines.setdefault(cells[1], []).append(line)
    if not rows:
        raise ArchiveAPIError(f"SMOKA list {year} has no exposures")
    if len(rows) < at_least:
        raise ArchiveAPIError(
            f"SMOKA list {year} has {len(rows)} exposures, but had {at_least} before."
            " It may be cut off"
        )
    return YearList(
        use_until=now + CACHE_SECONDS, columns=columns, name_at=name_at, lines=lines
    )


def _is_date_of(text: str, year: int) -> bool:
    """True for a date that exists, written YYYY-MM-DD, in this year."""
    try:
        day = date.fromisoformat(text)
    except ValueError:
        return False
    # fromisoformat also reads other ways to write a date, for example 20150125.
    return day.year == year and day.isoformat() == text


def _row(line: str, year: YearList) -> dict[str, str]:
    """The cells of one line, by column name."""
    cells = line.split(None, len(year.columns))[: len(year.columns)]
    if len(cells) != len(year.columns):
        raise ArchiveAPIError(f"SMOKA row has too few fields: {line[:120]!r}")
    row = dict(zip(year.columns, cells, strict=True))
    row["OBJECT2"] = line[year.name_at].strip()
    return row


def _is_sky(row: dict[str, str]) -> bool:
    """True for an exposure of the sky. Raise ArchiveAPIError for an unknown kind."""
    kind, mode = row["DATA_TYP"], row["OBS_MOD"]
    if kind not in SKY_TYPES | OTHER_TYPES:
        raise ArchiveAPIError(f"SMOKA {row['FRAME_ID']} has unknown DATA_TYP {kind!r}")
    if mode not in MODES:
        raise ArchiveAPIError(f"SMOKA {row['FRAME_ID']} has unknown OBS_MOD {mode!r}")
    return (
        kind in SKY_TYPES
        and row["OBJECT2"] != TEST_NAME
        # Two frames of 2014 and 2015 have an exposure time of 0 s: no image.
        and _number(row, "EXPTIME") != 0.0
    )


def _start(row: dict[str, str]) -> str:
    """The start as an ISO time. Seconds of 60 are written as the next minute."""
    found = UT_STR.fullmatch(row["UT_STR"])
    if found is None:
        raise ArchiveAPIError(f"SMOKA {row['FRAME_ID']} has a bad UT_STR: {row}")
    hour, minute, second = int(found[1]), int(found[2]), int(found[3])
    fraction = found[4]
    if second == 60 and not fraction.strip(".0"):
        if hour > 23 or minute > 59:
            raise ArchiveAPIError(f"SMOKA {row['FRAME_ID']} has a bad UT_STR: {row}")
        minutes = hour * 60 + minute + 1
        if minutes >= 24 * 60:
            raise ArchiveAPIError(f"SMOKA {row['FRAME_ID']} starts at 24:00: {row}")
        hour, minute, second = minutes // 60, minutes % 60, 0
    # A time that still does not exist, for example 09:58:99, is refused by the
    # core (archcheck.timing).
    return f"{row['DATE_OBS']}T{hour:02d}:{minute:02d}:{second:02d}{fraction}"


def _pointing(row: dict[str, str]) -> tuple[float, float]:
    """The telescope pointing in degrees."""
    ra = 15.0 * _sexagesimal(row, "RA2000")
    dec = _sexagesimal(row, "DEC2000")
    if not (0.0 <= ra < 360.0 and -90.0 <= dec <= 90.0):
        raise ArchiveAPIError(f"SMOKA {row['FRAME_ID']} has a bad pointing: {row}")
    return ra, dec


def _sexagesimal(row: dict[str, str], column: str) -> float:
    found = SEXAGESIMAL.fullmatch(row[column])
    if found is None:
        raise ArchiveAPIError(f"SMOKA {row['FRAME_ID']} has a bad {column}: {row}")
    if int(found[3]) > 59 or float(found[4]) >= 60.0:
        raise ArchiveAPIError(f"SMOKA {row['FRAME_ID']} has a bad {column}: {row}")
    value = int(found[2]) + int(found[3]) / 60.0 + float(found[4]) / 3600.0
    return -value if found[1] == "-" else value


def _number(row: dict[str, str], column: str) -> float:
    try:
        return float(row[column])
    except ValueError as exc:
        raise ArchiveAPIError(
            f"SMOKA {row['FRAME_ID']} has a bad {column}: {row[column]!r}"
        ) from exc

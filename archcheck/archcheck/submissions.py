"""Read ADES submissions (PSV or XML) into tracklets.

This reader is for the command line and for tests. In production, MPC
software reads submissions itself and passes tracklets to ``Checker``.
Only ADES is read: archcheck does not read the MPC 80-column format.

Only the fields that archcheck needs are read: the object (``permID``,
``provID`` or ``artSat``), the station (``stn``), ``obsTime``, ``ra`` and
``dec``, ``prog``, and ``obsID``, ``trkID``, ``trkSub`` and ``obsSubID`` when
they are present.

Some records have no position that can be checked. These are radar records,
offset records (``deltaRA``/``deltaDec``, or ``dist``/``pa``) and occultation
records (``mode`` ``OCC``). They are not dropped without a word: they are returned in
``ReadResult.skipped`` with a reason.

Anything else that cannot be read stops the whole read with a ``ValueError``
that names the line (PSV) or record (XML). A file with such a record is not a
valid submission, and a wrong value must never reach a decision. These are
errors:

- an optical record without ``ra``/``dec`` and without a complete offset
  (``deltaRA`` and ``deltaDec``, or ``dist`` and ``pa``), or a PSV header that
  names none of these pairs;
- a record with no object (``permID``, ``provID``, ``artSat``) and no
  ``trkID`` or ``trkSub``;
- a field named twice in a PSV header or in one XML record;
- an XML record type other than ``optical``, ``offset``, ``occultation`` and
  ``radar``;
- a file with no observation records at all;
- a missing ``stn`` or ``obsTime``;
- an ``obsTime`` that is not a full date and time (``YYYY-MM-DDTHH:MM:SS``,
  with optional fractional seconds and ``Z``), or a time that does not exist;
- an RA outside [0, 360) degrees or a Dec outside [-90, 90] degrees;
- an observation id that appears twice: an ``obsID``, or the default id
  (``<submission_id or sub>:<line or record>``) of a record without one.

Observations are grouped into tracklets by station, object, program code,
``trkID`` and ``trkSub``. When a record has neither ``trkID`` nor ``trkSub``,
a gap of more than ``GAP_DAYS`` starts a new tracklet.

Only the Python standard library is used to read the files. XML with a
DOCTYPE or ENTITY declaration is refused, because submissions come from
outside and are not trusted.

The reading of ADES is meant to move to the ``iau-ades`` package, once it
can read and validate ADES in memory
(https://github.com/IAU-ADES/ADES-Master/issues/103). That would replace
the code above the "grouping" section: format detection, PSV and XML
reading, and the checks on each field. What stays here is archcheck's own:
which record types are skipped, default observation ids, conversion to MJD,
and grouping into tracklets. See ``TODO.md``, "Later work".
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from archcheck.models import Tracklet
from archcheck.timing import parse_utc_many
from archcheck.tracklets import make_tracklet

GAP_DAYS = 0.5
# ADES obsTime: a full date and time. astropy would read a date alone as midnight.
OBS_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z?")
# PSV header fields that mark a block of records with no position to check.
RADAR_FIELDS = {"delay", "doppler"}
# ADES record types (XML) that have no position to check.
SKIPPED_XML_RECORDS = {"offset", "occultation", "radar"}
# The pairs of fields that give a position, or an offset from one.
POSITION_PAIRS = (("ra", "dec"), ("deltaRA", "deltaDec"), ("dist", "pa"))


@dataclass(frozen=True)
class Record:
    """One observation as read, before grouping."""

    ref: str  # where it came from, for messages: "line 5" or "record 2"
    num: int  # the line or record number, for default observation ids
    obj: str
    stn: str
    time: str  # ADES obsTime, without the trailing "Z"
    ra_deg: float
    dec_deg: float
    prog: str = ""
    obs_id: str = ""
    trk_id: str = ""
    trk_sub: str = ""
    obs_sub_id: str = ""


@dataclass
class ReadResult:
    """Tracklets ready for ``Checker.check_batch``, and the records that were skipped, with the reason."""

    format: Literal["ades-psv", "ades-xml"]
    tracklets: list[Tracklet] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)

    @property
    def n_observations(self) -> int:
        """Number of observations across all tracklets."""
        return sum(len(t.observations) for t in self.tracklets)


def read_submission(path: str | Path, *, submission_id: str = "") -> ReadResult:
    """Read an ADES PSV or XML file. A byte-order mark at the start is allowed.

    Args:
        path: The file to read, encoded in UTF-8.
        submission_id: Used in the tracklet ids, and as the prefix of
            observation ids that the file does not supply.
    """
    return parse_submission(
        Path(path).read_text(encoding="utf-8-sig"), submission_id=submission_id
    )


def parse_submission(text: str, *, submission_id: str = "") -> ReadResult:
    """Read the text of an ADES PSV or XML submission, detecting which it is.

    Raises:
        ValueError: if the text is neither, or has a record that cannot be read.
    """
    text = text.removeprefix("\ufeff")
    stripped = text.lstrip()
    fmt: Literal["ades-psv", "ades-xml"]
    if stripped.startswith("<"):
        fmt, (records, skipped) = "ades-xml", _read_xml(text)
    else:
        fmt, (records, skipped) = "ades-psv", _read_psv(text)
    if not records and not skipped:
        raise ValueError("no observation records found in the submission")
    _check_unique_obs_ids(records, submission_id)
    return ReadResult(fmt, _group(records, submission_id), skipped)


# ---------------------------------------------------------------- ADES PSV


def _read_psv(text: str) -> tuple[list[Record], list[tuple[str, str]]]:
    records: list[Record] = []
    skipped: list[tuple[str, str]] = []
    header: list[str] | None = None
    seen_header = False
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        if line.startswith(("#", "!")):
            header = None  # a new metadata block: the next row is a header
            continue
        cells = [c.strip() for c in line.split("|")]
        if header is None:
            _check_psv_header(cells, n, first=not seen_header)
            header, seen_header = cells, True
            continue
        if len(cells) != len(header):
            raise ValueError(f"line {n}: {len(cells)} fields, header has {len(header)}")
        _add(dict(zip(header, cells, strict=True)), f"line {n}", n, records, skipped)
    if not seen_header:
        raise ValueError("not ADES: no PSV header row and no XML")
    return records, skipped


def _check_psv_header(cells: list[str], n: int, *, first: bool) -> None:
    names = set(cells)
    if len(names) != len(cells):
        repeated = sorted({c for c in cells if cells.count(c) > 1})
        raise ValueError(f"line {n}: field named twice in the PSV header: {repeated}")
    if RADAR_FIELDS & names:
        return  # a radar block: its records are skipped with a reason
    missing = {"stn", "obsTime"} - names
    has_position = any(set(pair) <= names for pair in POSITION_PAIRS)
    if missing or not has_position:
        what = "not ADES PSV or XML" if first else "not a valid ADES PSV header"
        need = sorted(missing) + ([] if has_position else ["ra and dec"])
        raise ValueError(f"line {n}: {what}; the header row lacks {', '.join(need)}")


# ---------------------------------------------------------------- ADES XML


def _read_xml(text: str) -> tuple[list[Record], list[tuple[str, str]]]:
    if re.search(r"<!(DOCTYPE|ENTITY)", text, re.IGNORECASE):
        raise ValueError("ADES XML with DOCTYPE or ENTITY declarations is refused")
    try:
        root = ET.fromstring(text.lstrip())
    except ET.ParseError as exc:  # a SyntaxError, not a ValueError
        raise ValueError(f"not valid ADES XML: {exc}") from exc
    if _local(root.tag) != "ades":
        raise ValueError(f"root element is <{_local(root.tag)}>, not <ades>")
    records: list[Record] = []
    skipped: list[tuple[str, str]] = []
    n = 0
    for data in root.iter():
        if _local(data.tag) != "obsData":
            continue
        for rec in data:
            n += 1
            ref = f"record {n}"
            kind = _local(rec.tag)
            if kind in SKIPPED_XML_RECORDS:
                skipped.append((ref, f"<{kind}> record, not optical"))
                continue
            if kind != "optical":
                raise ValueError(f"{ref}: unknown record type <{kind}>")
            names = [_local(c.tag) for c in rec]
            if len(set(names)) != len(names):
                repeated = sorted({x for x in names if names.count(x) > 1})
                raise ValueError(f"{ref}: field named twice: {repeated}")
            fields = {_local(c.tag): (c.text or "").strip() for c in rec}
            _add(fields, ref, n, records, skipped)
    return records, skipped


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


# ---------------------------------------------------------------- shared ADES


def _add(
    f: dict[str, str],
    ref: str,
    num: int,
    records: list[Record],
    skipped: list[tuple[str, str]],
) -> None:
    if f.get("delay") or f.get("doppler"):
        skipped.append((ref, "radar observation"))
        return
    if f.get("mode") == "OCC":
        skipped.append((ref, "occultation observation"))
        return
    if not f.get("ra") and not f.get("dec"):
        for a, b in POSITION_PAIRS[1:]:
            if f.get(a) and f.get(b):
                skipped.append((ref, f"offset observation ({a}/{b})"))
                return
    for name in ("stn", "obsTime", "ra", "dec"):
        if not f.get(name):
            raise ValueError(f"{ref}: no {name}")
    obj = f.get("permID") or f.get("provID") or f.get("artSat") or ""
    if not (obj or f.get("trkID") or f.get("trkSub")):
        raise ValueError(
            f"{ref}: no object (permID, provID or artSat) and no trkID or trkSub"
        )
    if not OBS_TIME.fullmatch(f["obsTime"]):
        raise ValueError(
            f"{ref}: obsTime {f['obsTime']!r} is not a full date and time"
            " (YYYY-MM-DDTHH:MM:SS)"
        )
    try:
        ra, dec = float(f["ra"]), float(f["dec"])
    except ValueError as exc:
        raise ValueError(f"{ref}: unreadable ra or dec: {exc}") from exc
    if not (0.0 <= ra < 360.0 and -90.0 <= dec <= 90.0):
        raise ValueError(f"{ref}: ra {ra} or dec {dec} is out of range")
    records.append(
        Record(
            ref=ref,
            num=num,
            obj=obj,
            stn=f["stn"],
            time=f["obsTime"].removesuffix("Z"),
            ra_deg=ra,
            dec_deg=dec,
            prog=f.get("prog", ""),
            obs_id=f.get("obsID", ""),
            trk_id=f.get("trkID", ""),
            trk_sub=f.get("trkSub", ""),
            obs_sub_id=f.get("obsSubID", ""),
        )
    )


def _obs_id(r: Record, submission_id: str) -> str:
    """The record's obsID, or a default made from the line or record number."""
    return r.obs_id or f"{submission_id or 'sub'}:{r.num}"


def _check_unique_obs_ids(records: list[Record], submission_id: str) -> None:
    """Refuse two records with the same final id, given or default."""
    first: dict[str, str] = {}
    for r in records:
        oid = _obs_id(r, submission_id)
        if oid in first:
            raise ValueError(
                f"{r.ref}: observation id {oid!r} is already used at {first[oid]}"
            )
        first[oid] = r.ref


# ---------------------------------------------------------------- grouping
# Everything above this section reads ADES and is to be replaced by iau-ades
# (see the module docstring). Everything below is archcheck's own.


def _group(records: Iterable[Record], submission_id: str) -> list[Tracklet]:
    records = list(records)
    by_key: dict[tuple[str, str, str, str, str], list[tuple[float, Record]]] = {}
    for mjd, r in zip(_mjds(records), records, strict=True):
        key = (r.stn, r.obj, r.prog, r.trk_id, r.trk_sub)
        by_key.setdefault(key, []).append((mjd, r))
    runs: list[tuple[str, str, str, str, list[tuple[float, Record]]]] = []
    for (stn, obj, prog, trk_id, trk_sub), timed in by_key.items():
        if trk_id or trk_sub:
            runs.append((trk_id or f"{stn}:{trk_sub}", stn, obj, prog, timed))
        else:
            for i, run in enumerate(_split_on_gaps(timed)):
                base = f"{stn}:{obj or '?'}:{prog or '-'}:{i}"
                runs.append((base, stn, obj, prog, run))
    # One trkID or trkSub can be used for several objects or program codes
    # (the MPC's own sample does this). They stay separate tracklets, so their
    # ids are made unique with the object and program code.
    n_base: dict[str, int] = {}
    for base, *_ in runs:
        n_base[base] = n_base.get(base, 0) + 1
    tracklets: list[Tracklet] = []
    seen: set[str] = set()
    for base, stn, obj, prog, run in runs:
        tid = base if n_base[base] == 1 else f"{base}:{obj or '?'}:{prog or '-'}"
        if tid in seen:
            raise ValueError(f"two tracklets would have the id {tid!r}")
        seen.add(tid)
        tracklets.append(
            make_tracklet(
                stn,
                [mjd for mjd, _ in run],  # MJD floats: the times are parsed once
                [r.ra_deg for _, r in run],
                [r.dec_deg for _, r in run],
                tracklet_id=tid,
                submission_id=submission_id,
                obs_ids=[_obs_id(r, submission_id) for _, r in run],
                obs_sub_ids=[r.obs_sub_id for _, r in run],
                program_code=prog,
            )
        )
    return tracklets


def _split_on_gaps(
    timed: list[tuple[float, Record]],
) -> list[list[tuple[float, Record]]]:
    runs: list[list[tuple[float, Record]]] = []
    last = None
    for mjd, r in sorted(timed, key=lambda x: x[0]):
        if last is None or mjd - last > GAP_DAYS:
            runs.append([])
        runs[-1].append((mjd, r))
        last = mjd
    return runs


def _mjds(records: list[Record]) -> list[float]:
    """Parse every record's time to MJD(UTC) in one call. Name the record if one is bad."""
    try:
        return parse_utc_many([r.time for r in records])
    except ValueError:
        for r in records:
            try:
                parse_utc_many([r.time])
            except ValueError as exc:
                raise ValueError(f"{r.ref}: unreadable time {r.time!r}") from exc
        raise

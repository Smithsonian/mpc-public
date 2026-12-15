"""Read ADES submissions (PSV or XML) into tracklets.

This reader is for the command line and for tests. In production, MPC
software reads submissions itself and passes tracklets to ``Checker``.
Only ADES is read: archcheck does not read the MPC 80-column format.

Only the fields that archcheck needs are read: the object designation, the
station (``stn``), ``obsTime``, ``ra`` and ``dec``, ``prog``, and ``obsID``,
``trkID``, ``trkSub`` and ``obsSubID`` when they are present.

Some records have no position that can be checked. These are radar records,
offset records (``deltaRA``/``deltaDec``) and occultation records (``mode``
``OCC``). They are not dropped without a word: they are returned in
``ReadResult.skipped`` with a reason.

Anything else that cannot be read stops the whole read with a ``ValueError``
that names the line (PSV) or record (XML). A file with such a record is not a
valid submission, and a wrong value must never reach a decision. These are
errors:

- an optical record without ``ra``/``dec`` and without ``deltaRA``/``deltaDec``,
  or a PSV header that names neither pair;
- a missing ``stn`` or ``obsTime``;
- an ``obsTime`` that is not a full date and time (``YYYY-MM-DDTHH:MM:SS``,
  with optional fractional seconds and ``Z``), or a time that does not exist;
- an RA outside [0, 360) degrees or a Dec outside [-90, 90] degrees;
- an ``obsID`` that appears twice.

Observations are grouped into tracklets by station, object, program code,
``trkID`` and ``trkSub``. When a record has neither ``trkID`` nor ``trkSub``,
a gap of more than ``GAP_DAYS`` starts a new tracklet.

Only the Python standard library is used to read the files. XML with a
DOCTYPE or ENTITY declaration is refused, because submissions come from
outside and are not trusted.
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
    text = text.removeprefix("﻿")
    stripped = text.lstrip()
    fmt: Literal["ades-psv", "ades-xml"]
    if stripped.startswith("<"):
        fmt, (records, skipped) = "ades-xml", _read_xml(text)
    else:
        fmt, (records, skipped) = "ades-psv", _read_psv(text)
    _check_unique_obs_ids(records)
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
    if RADAR_FIELDS & names:
        return  # a radar block: its records are skipped with a reason
    missing = {"stn", "obsTime"} - names
    has_position = {"ra", "dec"} <= names or {"deltaRA", "deltaDec"} <= names
    if missing or not has_position:
        what = "not ADES PSV or XML" if first else "not a valid ADES PSV header"
        need = sorted(missing) + ([] if has_position else ["ra and dec"])
        raise ValueError(f"line {n}: {what}; the header row lacks {', '.join(need)}")


# ---------------------------------------------------------------- ADES XML


def _read_xml(text: str) -> tuple[list[Record], list[tuple[str, str]]]:
    if re.search(r"<!(DOCTYPE|ENTITY)", text, re.IGNORECASE):
        raise ValueError("ADES XML with DOCTYPE or ENTITY declarations is refused")
    root = ET.fromstring(text)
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
            if kind != "optical":
                skipped.append((ref, f"<{kind}> record, not optical"))
                continue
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
    if not f.get("ra") and not f.get("dec") and f.get("deltaRA"):
        skipped.append((ref, "offset observation (deltaRA/deltaDec)"))
        return
    for name in ("stn", "obsTime", "ra", "dec"):
        if not f.get(name):
            raise ValueError(f"{ref}: no {name}")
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
            obj=f.get("permID") or f.get("provID") or "",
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


def _check_unique_obs_ids(records: list[Record]) -> None:
    first: dict[str, str] = {}
    for r in records:
        if not r.obs_id:
            continue
        if r.obs_id in first:
            raise ValueError(
                f"{r.ref}: obsID {r.obs_id!r} is already used at {first[r.obs_id]}"
            )
        first[r.obs_id] = r.ref


# ---------------------------------------------------------------- grouping


def _group(records: Iterable[Record], submission_id: str) -> list[Tracklet]:
    records = list(records)
    prefix = submission_id or "sub"
    by_key: dict[tuple[str, str, str, str, str], list[tuple[float, Record]]] = {}
    for mjd, r in zip(_mjds(records), records, strict=True):
        key = (r.stn, r.obj, r.prog, r.trk_id, r.trk_sub)
        by_key.setdefault(key, []).append((mjd, r))
    tracklets: list[Tracklet] = []
    for (stn, obj, prog, trk_id, trk_sub), timed in by_key.items():
        runs = [timed] if trk_id or trk_sub else _split_on_gaps(timed)
        for i, run in enumerate(runs):
            if trk_id:
                tid = trk_id
            elif trk_sub:
                tid = f"{stn}:{trk_sub}"
            else:
                tid = f"{stn}:{obj or '?'}:{prog or '-'}:{i}"
            tracklets.append(
                make_tracklet(
                    stn,
                    [mjd for mjd, _ in run],  # MJD floats: the times are parsed once
                    [r.ra_deg for _, r in run],
                    [r.dec_deg for _, r in run],
                    tracklet_id=tid,
                    submission_id=submission_id,
                    obs_ids=[r.obs_id or f"{prefix}:{r.num}" for _, r in run],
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

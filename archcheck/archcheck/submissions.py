"""Read MPC submissions (ADES PSV, ADES XML, MPC 80-column) into tracklets.

Only the fields that archcheck needs are read: the object designation, the
station (obscode), the time, RA and Dec, the program code, and the ADES
``obsID``, ``trkID`` and ``obsSubID`` when they are present.

Some records have no position that can be checked. Examples are radar, offset
and occultation records, and the second lines of satellite, roving and radar
observations in 80-column format. They are not dropped without a word: they
are returned in ``ReadResult.skipped`` with a reason.

In 80-column records, column 14 holds either a publishable note or a program
code ("Note 1" in the MPC1992 format). The reader treats it as the program
code. So routing rules that name program codes should only be trusted for
ADES input.

Observations are grouped into tracklets by station, object, program code and
ADES ``trkID``. When there is no ``trkID``, a gap of more than ``GAP_DAYS``
starts a new tracklet.

A record whose time, RA or Dec cannot be read stops the whole read with a
``ValueError`` that names the line or record. A file with such a record is
not a valid submission. Records that are valid but cannot be checked are
skipped with a reason, as described above.

Only the Python standard library is used. XML with a DOCTYPE or ENTITY
declaration is refused, because submissions come from outside and are not
trusted.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from archcheck.models import Tracklet
from archcheck.timing import parse_utc_many
from archcheck.tracklets import make_tracklet

GAP_DAYS = 0.5
MJD_ZERO = date(1858, 11, 17)  # the date where MJD 0 begins
# 80-column Note 2 values that are not a self-contained optical position.
MPC80_SKIP_NOTE2 = {
    "s": "second line of a satellite observation",
    "v": "second line of a roving-observer observation",
    "r": "second line of a radar observation",
    "R": "radar observation",
    "X": "suppressed discovery observation",
    "x": "suppressed discovery observation",
}


@dataclass(frozen=True)
class Record:
    """One observation as read, before grouping."""

    ref: str  # where it came from: line number or element index
    obj: str
    stn: str
    time: str | float  # ISO UTC string (ADES) or MJD(UTC) float (80-column)
    ra_deg: float
    dec_deg: float
    prog: str = ""
    obs_id: str = ""
    trk_id: str = ""
    obs_sub_id: str = ""


@dataclass
class ReadResult:
    """Tracklets ready for ``Checker.check_batch``, and the records that were skipped, with the reason."""

    format: str
    tracklets: list[Tracklet] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)

    @property
    def n_observations(self) -> int:
        """Number of observations across all tracklets."""
        return sum(len(t.observations) for t in self.tracklets)


def read_submission(source: str | Path, *, submission_id: str = "") -> ReadResult:
    """Read a submission, detecting the format.

    Args:
        source: A ``Path`` to read, or the submission's text.
        submission_id: Prefix for observation ids that the file does not supply.
    """
    text = source.read_text() if isinstance(source, Path) else source
    stripped = text.lstrip()
    if stripped.startswith("<"):
        fmt, records, skipped = "ades-xml", *_read_xml(text)
    elif _looks_like_psv(stripped):
        fmt, records, skipped = "ades-psv", *_read_psv(text)
    else:
        fmt, records, skipped = "mpc80", *_read_mpc80(text)
    return ReadResult(fmt, _group(records, submission_id), skipped)


# ---------------------------------------------------------------- ADES PSV


def _looks_like_psv(text: str) -> bool:
    first = text.splitlines()[0] if text else ""
    return first.startswith(("#", "!")) or "|" in first


def _read_psv(text: str) -> tuple[list[Record], list[tuple[str, str]]]:
    records: list[Record] = []
    skipped: list[tuple[str, str]] = []
    header: list[str] | None = None
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        if line.startswith(("#", "!")):
            header = None  # a new metadata block: the next row is a header
            continue
        cells = [c.strip() for c in line.split("|")]
        if header is None:
            header = cells
            continue
        if len(cells) != len(header):
            raise ValueError(f"line {n}: {len(cells)} fields, header has {len(header)}")
        _add(dict(zip(header, cells, strict=True)), f"line {n}", records, skipped)
    return records, skipped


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
            _add(fields, ref, records, skipped)
    return records, skipped


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


# ---------------------------------------------------------------- shared ADES


def _add(
    f: dict[str, str], ref: str, records: list[Record], skipped: list[tuple[str, str]]
) -> None:
    obj = f.get("permID") or f.get("provID") or f.get("trkSub") or ""
    if not f.get("ra") or not f.get("dec"):
        reason = (
            "offset observation (deltaRA/deltaDec)" if f.get("deltaRA") else "no ra/dec"
        )
        skipped.append((ref, reason))
        return
    if not f.get("obsTime") or not f.get("stn"):
        raise ValueError(f"{ref}: missing obsTime or stn")
    if f.get("mode") == "RAD":
        skipped.append((ref, "radar observation"))
        return
    try:
        ra, dec = float(f["ra"]), float(f["dec"])
    except ValueError as exc:
        raise ValueError(f"{ref}: unreadable ra or dec: {exc}") from exc
    records.append(
        Record(
            ref=ref,
            obj=obj,
            stn=f["stn"],
            time=f["obsTime"].rstrip("Z"),
            ra_deg=ra,
            dec_deg=dec,
            prog=f.get("prog", ""),
            obs_id=f.get("obsID", ""),
            trk_id=f.get("trkID", ""),
            obs_sub_id=f.get("obsSubID", ""),
        )
    )


# ---------------------------------------------------------------- MPC 80-column


def _read_mpc80(text: str) -> tuple[list[Record], list[tuple[str, str]]]:
    records: list[Record] = []
    skipped: list[tuple[str, str]] = []
    for n, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip("\n")
        if not line.strip():
            continue
        ref = f"line {n}"
        if len(line) < 80:
            line = line.ljust(80)
        if len(line) > 80:
            raise ValueError(f"{ref}: longer than 80 columns")
        note2 = line[14]
        if note2 in MPC80_SKIP_NOTE2:
            skipped.append((ref, MPC80_SKIP_NOTE2[note2]))
            continue
        try:
            records.append(
                Record(
                    ref=ref,
                    obj=(line[0:5] + line[5:12]).strip(),
                    stn=line[77:80].strip(),
                    time=_mpc80_mjd(line[15:32]),
                    ra_deg=_sexagesimal(line[32:44]) * 15.0,
                    dec_deg=_sexagesimal(line[44:56]),
                    prog=line[13].strip(),
                )
            )
        except ValueError as exc:
            raise ValueError(f"{ref}: {exc}") from exc
    return records, skipped


def _mpc80_mjd(text: str) -> float:
    parts = text.split()
    if len(parts) != 3:
        raise ValueError(f"unreadable date {text!r}")
    year, month, day = int(parts[0]), int(parts[1]), float(parts[2])
    first_of_month = date(year, month, 1).toordinal() - MJD_ZERO.toordinal()
    return first_of_month + day - 1.0


def _sexagesimal(text: str) -> float:
    """Read "dd mm ss.s" or, at low precision, "dd mm.m". The sign is on the first field."""
    parts = text.split()
    if len(parts) not in (2, 3):
        raise ValueError(f"unreadable angle {text!r}")
    sign = -1.0 if parts[0].startswith("-") else 1.0
    values = [abs(float(parts[0])), *(float(x) for x in parts[1:]), 0.0]
    return sign * (values[0] + values[1] / 60.0 + values[2] / 3600.0)


# ---------------------------------------------------------------- grouping


def _group(records: Iterable[Record], submission_id: str) -> list[Tracklet]:
    records = list(records)
    mjds = _mjds(records)
    by_key: dict[tuple[str, str, str, str], list[tuple[float, Record]]] = {}
    for mjd, r in zip(mjds, records, strict=True):
        by_key.setdefault((r.stn, r.obj, r.prog, r.trk_id), []).append((mjd, r))
    tracklets: list[Tracklet] = []
    for (stn, obj, prog, trk), timed in by_key.items():
        runs = [[r for _, r in timed]] if trk else _split_on_gaps(timed)
        for i, run in enumerate(runs):
            tid = trk or f"{stn}:{obj or '?'}:{prog or '-'}:{i}"
            tracklets.append(
                make_tracklet(
                    stn,
                    [r.time for r in run],
                    [r.ra_deg for r in run],
                    [r.dec_deg for r in run],
                    tracklet_id=tid,
                    submission_id=submission_id,
                    obs_ids=[r.obs_id or f"{submission_id}:{r.ref}" for r in run],
                    obs_sub_ids=[r.obs_sub_id for r in run],
                    program_code=prog,
                )
            )
    return tracklets


def _split_on_gaps(timed: list[tuple[float, Record]]) -> list[list[Record]]:
    runs: list[list[Record]] = []
    last = None
    for mjd, r in sorted(timed, key=lambda x: x[0]):
        if last is None or mjd - last > GAP_DAYS:
            runs.append([])
        runs[-1].append(r)
        last = mjd
    return runs


def _mjds(records: list[Record]) -> list[float]:
    """Parse every record's time to MJD(UTC) in one call. Name the record if one is bad."""
    try:
        return parse_utc_many([r.time for r in records])[1]
    except ValueError:
        for r in records:
            try:
                parse_utc_many([r.time])
            except ValueError as exc:
                raise ValueError(f"{r.ref}: unreadable time {r.time!r}") from exc
        raise

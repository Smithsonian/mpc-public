"""Load and query the obscode -> source registry."""

from __future__ import annotations

import tomllib
from datetime import date, timedelta
from enum import StrEnum
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator


class ProvenanceClass(StrEnum):
    """Whether an observation should be treated as archival or new."""

    ARCHIVAL = "ARCHIVAL"
    NEW = "NEW"


class SourceEntry(BaseModel):
    """One registry entry linking an obscode to an adapter."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    obscode: str
    adapter: str
    role: Literal["authoritative", "fallback"]
    priority: int
    tier: Literal["public", "quasi-public"]
    status: Literal["proposed", "shadow", "active", "suspended", "retired"]
    coverage_start: date
    coverage_end: date | Literal["open"]
    public_after_days: int = 0
    provenance_mode: Literal["archive_first", "date_split", "new_only"] = (
        "archive_first"
    )
    archive_after_days: int = 0
    index_date_source: str = "unknown"
    docs_url: str = ""
    contact: str = ""
    added_in: str = ""

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.role == "authoritative") != (self.priority == 0):
            raise ValueError(
                f"{self.obscode}/{self.adapter}: priority 0 if and only if authoritative"
            )
        return self

    def covers(self, day: date) -> bool:
        """True if ``day`` lies in this entry's coverage."""
        end = date.max if self.coverage_end == "open" else self.coverage_end
        return self.coverage_start <= day <= end


class Registry(BaseModel):
    """The whole registry file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    registry_version: str
    source: tuple[SourceEntry, ...]

    @model_validator(mode="after")
    def _one_authoritative(self) -> Self:
        auth = [
            s
            for s in self.source
            if s.role == "authoritative" and s.status != "retired"
        ]
        for i, a in enumerate(auth):
            for b in auth[i + 1 :]:
                if a.obscode == b.obscode and _overlap(a, b):
                    raise ValueError(
                        f"{a.obscode}: overlapping authoritative entries {a.adapter}, {b.adapter}"
                    )
        return self

    def accepted_sources(self, obscode: str, day: date) -> list[SourceEntry]:
        """Active entries for ``obscode`` on ``day``, authoritative first. Empty means NOT_ACCEPTED."""
        hits = [
            s
            for s in self.source
            if s.obscode == obscode and s.status == "active" and s.covers(day)
        ]
        return sorted(hits, key=lambda s: s.priority)

    def authoritative(self, obscode: str, day: date) -> SourceEntry | None:
        """The active authoritative entry, if any."""
        for s in self.accepted_sources(obscode, day):
            if s.role == "authoritative":
                return s
        return None

    def provenance_class(self, obscode: str, day: date, today: date) -> ProvenanceClass:
        """ARCHIVAL or NEW, from the authoritative entry's provenance mode (pinned feature)."""
        entry = self.authoritative(obscode, day)
        if entry is None or entry.provenance_mode == "new_only":
            return ProvenanceClass.NEW
        if entry.provenance_mode == "archive_first":
            return ProvenanceClass.ARCHIVAL
        cutoff = today - timedelta(days=entry.archive_after_days)
        return ProvenanceClass.ARCHIVAL if day <= cutoff else ProvenanceClass.NEW


def _overlap(a: SourceEntry, b: SourceEntry) -> bool:
    a_end = date.max if a.coverage_end == "open" else a.coverage_end
    b_end = date.max if b.coverage_end == "open" else b.coverage_end
    return a.coverage_start <= b_end and b.coverage_start <= a_end


def load_registry(path: Path | str | None = None) -> Registry:
    """Load a registry file; the packaged one by default."""
    if path is None:
        return _packaged()
    with Path(path).open("rb") as fh:
        return Registry.model_validate(tomllib.load(fh))


@lru_cache(maxsize=1)
def _packaged() -> Registry:
    text = resources.files("archcheck.registry").joinpath("obscodes.toml").read_text()
    return Registry.model_validate(tomllib.loads(text))

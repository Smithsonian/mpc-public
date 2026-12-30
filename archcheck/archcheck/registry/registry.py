"""Load and query the registry, ``obscodes.toml``: which archives can check each obscode.

Each ``[[source]]`` entry links one obscode to one adapter, with its role
(authoritative or fallback), priority, status (``active`` or ``testing``) and
coverage dates, and optionally ``sub_id_pattern``: a regular expression that
the WHOLE obsSubID must match. A detection source (for example the Rubin
PPDB) uses it, because it can only look up IDs of one form. The file's header
explains each field.

Two authoritative sources for one obscode may cover the same dates only if
their ``sub_id_pattern`` values differ. Then a source with a pattern that
matches is preferred to a source without a pattern. Patterns of one obscode
should not match the same IDs.
"""

from __future__ import annotations

import re
import tomllib
from datetime import date
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from archcheck.models import Reason


class SourceEntry(BaseModel):
    """One registry entry linking an obscode to an adapter."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    obscode: str
    adapter: str
    role: Literal["authoritative", "fallback"]
    priority: int
    status: Literal["active", "testing"]
    coverage_start: date
    coverage_end: date | Literal["open"]
    # Authoritative only. True if the archive holds every telescope that
    # reports under this obscode, so that "no exposure" means the observation
    # is wrong. If False, the source can only confirm (README rule 2).
    covers_all_telescopes: bool = False
    # Authoritative only. True if several telescopes report under this obscode
    # (for example 568). Then the start or end of one telescope's exposure could be
    # the middle of another's, so a start or end time is not rejected (README
    # rule 2).
    shared_site: bool = False
    sub_id_pattern: str | None = Field(
        default=None,
        description=(
            "If given, use this source only for observations whose whole obsSubID"
            " matches this regular expression"
        ),
    )
    docs_url: str = ""
    contact: str = ""

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.role == "authoritative") != (self.priority == 0) or self.priority < 0:
            raise ValueError(
                f"{self.obscode}/{self.adapter}: the priority must be 0 for the"
                " authoritative source and 1, 2, ... for fallbacks"
            )
        if self.covers_all_telescopes and self.role != "authoritative":
            raise ValueError(
                f"{self.obscode}/{self.adapter}: covers_all_telescopes is only"
                " for the authoritative source"
            )
        if self.shared_site and self.role != "authoritative":
            raise ValueError(
                f"{self.obscode}/{self.adapter}: shared_site is only"
                " for the authoritative source"
            )
        if self.shared_site and self.covers_all_telescopes:
            raise ValueError(
                f"{self.obscode}/{self.adapter}: a shared_site entry cannot also"
                " say covers_all_telescopes"
            )
        if self.coverage_end != "open" and self.coverage_end < self.coverage_start:
            raise ValueError(
                f"{self.obscode}/{self.adapter}: coverage ends before it starts"
            )
        if self.sub_id_pattern is not None:
            try:
                re.compile(self.sub_id_pattern)
            except re.error as exc:
                raise ValueError(
                    f"{self.obscode}/{self.adapter}: bad sub_id_pattern: {exc}"
                ) from exc
        return self

    def accepts(self, obs_sub_id: str) -> bool:
        """True if this source can be used for an observation with this obsSubID."""
        if self.sub_id_pattern is None:
            return True
        return re.fullmatch(self.sub_id_pattern, obs_sub_id) is not None

    def covers(self, day: date) -> bool:
        """True if ``day`` lies in this entry's coverage."""
        end = date.max if self.coverage_end == "open" else self.coverage_end
        return self.coverage_start <= day <= end


class Registry(BaseModel):
    """The whole registry file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    registry_version: str
    source: tuple[SourceEntry, ...] = ()

    @model_validator(mode="after")
    def _validate(self) -> Self:
        # For one obscode and date, the order of the sources must be clear.
        for i, a in enumerate(self.source):
            for b in self.source[i + 1 :]:
                if a.obscode != b.obscode or not _overlap(a, b):
                    continue
                if a.adapter == b.adapter:
                    raise ValueError(f"{a.obscode}: {a.adapter} is listed twice")
                if a.role == b.role == "authoritative":
                    if a.sub_id_pattern != b.sub_id_pattern:
                        continue  # they take different obsSubIDs

                    raise ValueError(
                        f"{a.obscode}: overlapping authoritative entries"
                        f" {a.adapter}, {b.adapter}"
                    )
                if a.priority == b.priority:
                    raise ValueError(
                        f"{a.obscode}: {a.adapter} and {b.adapter} have the same"
                        f" priority ({a.priority}) for the same dates"
                    )
        return self

    def sources_for(
        self, obscode: str, day: date, obs_sub_id: str = ""
    ) -> tuple[SourceEntry, ...]:
        """The sources to ask for one observation, authoritative first.

        Empty when no active authoritative source covers the date and accepts
        the obsSubID. Fallbacks that are not active, do not cover the date, or
        do not accept the obsSubID, are left out.
        """
        hits = [
            s
            for s in self.source
            if s.obscode == obscode and s.covers(day) and s.accepts(obs_sub_id)
        ]
        auth = sorted(
            (s for s in hits if s.role == "authoritative"),
            key=lambda s: s.sub_id_pattern is None,
        )
        if not auth or auth[0].status != "active":
            return ()
        fallbacks = sorted(
            (s for s in hits if s.role == "fallback" and s.status == "active"),
            key=lambda s: s.priority,
        )
        return (auth[0], *fallbacks)

    def not_checkable_reason(
        self, obscode: str, day: date, obs_sub_id: str = ""
    ) -> Reason:
        """Why ``sources_for`` is empty for this observation."""
        entries = [s for s in self.source if s.obscode == obscode]
        if not entries:
            return Reason.NO_ADAPTER
        auth = [s for s in entries if s.role == "authoritative" and s.covers(day)]
        if not auth:
            return Reason.OUT_OF_COVERAGE
        if not any(s.accepts(obs_sub_id) for s in auth):
            return Reason.UNSUPPORTED_ID
        return Reason.NOT_VALIDATED


def _overlap(a: SourceEntry, b: SourceEntry) -> bool:
    a_end = date.max if a.coverage_end == "open" else a.coverage_end
    b_end = date.max if b.coverage_end == "open" else b.coverage_end
    return a.coverage_start <= b_end and b.coverage_start <= a_end


def load_registry(path: Path | str | None = None) -> Registry:
    """Load a registry file. By default, load the packaged one."""
    if path is None:
        return _packaged()
    with Path(path).open("rb") as fh:
        return Registry.model_validate(tomllib.load(fh))


@lru_cache(maxsize=1)
def _packaged() -> Registry:
    text = resources.files("archcheck.registry").joinpath("obscodes.toml").read_text()
    return Registry.model_validate(tomllib.loads(text))

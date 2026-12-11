"""Load and query the registry: archive sources plus routing rules.

There are two kinds of entry:

* ``[[source]]``: one per (obscode, adapter). It says which archive an adapter
  reads. It also gives the role (authoritative or fallback), the status and
  the date coverage.
* ``[[route]]``: an ordered list of rules for each obscode. For one
  observation, the rules decide whether to check it and where. A rule can
  match on:

  - program code(s);
  - an optional window of observation dates;
  - an optional window of age. Age is measured back from the time the MPC
    received the submission.

  The first matching rule wins. Its action is one of:

  - ``check``: check against the named sources, or against all the sources of
    the obscode;
  - ``exempt``: accept without an archive check, for example a survey's own
    live pipeline;
  - ``not_accepted``.

An obscode may have sources but no ``[[route]]``. Then it gets one implicit
rule, ``<obscode>:default``, that checks every program against all its
sources. An observation that matches no rule is NOT_ACCEPTED.

Submitters state their own program codes in each submission. So an ``exempt``
rule is only as safe as the link that the MPC makes between program codes and
authenticated submitters.
"""

from __future__ import annotations

import re
import tomllib
from datetime import date, datetime, timedelta
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

ANY_PROGRAM = "*"


class SourceEntry(BaseModel):
    """One registry entry linking an obscode to an adapter."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    obscode: str
    adapter: str
    role: Literal["authoritative", "fallback"]
    priority: int
    status: Literal["proposed", "shadow", "active", "suspended", "retired"]
    coverage_start: date
    coverage_end: date | Literal["open"]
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


class RouteRule(BaseModel):
    """One routing rule. Rules for an obscode are tried in file order."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    obscode: str
    programs: tuple[str, ...] = (ANY_PROGRAM,)
    sub_id_pattern: str | None = Field(
        default=None,
        description=(
            "If given, match only observations whose whole obsSubID matches this"
            " regular expression"
        ),
    )
    action: Literal["check", "exempt", "not_accepted"]
    sources: tuple[str, ...] = Field(
        default=(),
        description="Adapters to check against; empty means all of the obscode's sources",
    )
    obs_date_from: date | None = None
    obs_date_to: date | None = None
    min_age_days: float | None = Field(
        default=None,
        description="Match only observations at least this old when received (archive horizon)",
    )
    max_age_days: float | None = Field(
        default=None,
        description="Match only observations younger than this when received",
    )
    resubmit_after_age_days: float | None = Field(
        default=None,
        description="not_accepted only: tell the submitter when the data could be checked",
    )
    note: str = ""

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.programs:
            raise ValueError(f"route {self.id}: programs must not be empty")
        if self.sub_id_pattern is not None:
            try:
                re.compile(self.sub_id_pattern)
            except re.error as exc:
                raise ValueError(f"route {self.id}: bad sub_id_pattern: {exc}") from exc
        if self.sources and self.action != "check":
            raise ValueError(f"route {self.id}: sources only apply to action 'check'")
        if self.resubmit_after_age_days is not None and self.action != "not_accepted":
            raise ValueError(
                f"route {self.id}: resubmit_after_age_days only applies to 'not_accepted'"
            )
        return self

    def matches(
        self,
        program_code: str,
        obs_time: datetime,
        received: datetime,
        obs_sub_id: str = "",
    ) -> bool:
        """True if this rule applies to an observation."""
        if ANY_PROGRAM not in self.programs and program_code not in self.programs:
            return False
        if self.sub_id_pattern is not None and not re.fullmatch(
            self.sub_id_pattern, obs_sub_id
        ):
            return False
        day = obs_time.date()
        if self.obs_date_from is not None and day < self.obs_date_from:
            return False
        if self.obs_date_to is not None and day > self.obs_date_to:
            return False
        age_days = (received - obs_time).total_seconds() / 86400.0
        if self.min_age_days is not None and age_days < self.min_age_days:
            return False
        return not (self.max_age_days is not None and age_days >= self.max_age_days)


class Route(BaseModel):
    """What the registry decided for one observation."""

    model_config = ConfigDict(frozen=True)

    rule: RouteRule | None
    sources: tuple[SourceEntry, ...] = ()
    resubmit_after: datetime | None = None

    @property
    def action(self) -> Literal["check", "exempt", "not_accepted"]:
        """``check`` only when an authoritative source covers the date."""
        if self.rule is None:
            return "not_accepted"
        if self.rule.action == "check":
            ok = bool(self.sources) and self.sources[0].role == "authoritative"
            return "check" if ok else "not_accepted"
        return self.rule.action

    @property
    def rule_id(self) -> str | None:
        """The matched rule's id, or None if no rule matched."""
        return self.rule.id if self.rule else None


class Registry(BaseModel):
    """The whole registry file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    registry_version: str
    source: tuple[SourceEntry, ...]
    route: tuple[RouteRule, ...] = ()

    @model_validator(mode="after")
    def _validate(self) -> Self:
        ids = [r.id for r in self.route]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate route ids: {sorted(dupes)}")
        for rule in self.route:
            known = {s.adapter for s in self.source if s.obscode == rule.obscode}
            missing = set(rule.sources) - known
            if missing:
                raise ValueError(
                    f"route {rule.id}: no [[source]] for {rule.obscode} named {sorted(missing)}"
                )
        for rule in self.rules():
            if rule.action == "check":
                _one_authoritative(self._candidates(rule))
        return self

    def rules(self, obscode: str | None = None) -> list[RouteRule]:
        """Rules in evaluation order, including implicit defaults."""
        explicit = {r.obscode for r in self.route}
        implicit = [
            RouteRule(id=f"{code}:default", obscode=code, action="check")
            for code in dict.fromkeys(s.obscode for s in self.source)
            if code not in explicit
        ]
        out = list(self.route) + implicit
        return out if obscode is None else [r for r in out if r.obscode == obscode]

    def _candidates(self, rule: RouteRule) -> list[SourceEntry]:
        return [
            s
            for s in self.source
            if s.obscode == rule.obscode
            and s.status != "retired"
            and (not rule.sources or s.adapter in rule.sources)
        ]

    def accepted_sources(
        self, obscode: str, day: date, rule: RouteRule | None = None
    ) -> list[SourceEntry]:
        """Return the active entries for ``obscode`` on ``day``, authoritative first.

        If ``rule`` names sources, only those sources are returned.
        """
        hits = [
            s
            for s in self.source
            if s.obscode == obscode
            and s.status == "active"
            and s.covers(day)
            and (rule is None or not rule.sources or s.adapter in rule.sources)
        ]
        return sorted(hits, key=lambda s: s.priority)

    def resolve(
        self,
        obscode: str,
        program_code: str,
        obs_time: datetime,
        received: datetime,
        obs_sub_id: str = "",
    ) -> Route:
        """Apply the first matching rule to one observation."""
        for rule in self.rules(obscode):
            if not rule.matches(program_code, obs_time, received, obs_sub_id):
                continue
            if rule.action == "check":
                srcs = self.accepted_sources(obscode, obs_time.date(), rule)
                return Route(rule=rule, sources=tuple(srcs))
            resubmit = None
            if rule.resubmit_after_age_days is not None:
                resubmit = obs_time + timedelta(days=rule.resubmit_after_age_days)
            return Route(rule=rule, resubmit_after=resubmit)
        return Route(rule=None)


def _one_authoritative(entries: list[SourceEntry]) -> None:
    auth = [s for s in entries if s.role == "authoritative"]
    for i, a in enumerate(auth):
        for b in auth[i + 1 :]:
            if _overlap(a, b):
                raise ValueError(
                    f"{a.obscode}: overlapping authoritative entries {a.adapter}, {b.adapter}"
                    " (give each its own [[route]] with sources = [...])"
                )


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

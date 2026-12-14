"""Settings and credential lookup. No secret is ever stored in the repository.

Credential lookup order for adapter ``name``:

1. An explicit argument to the adapter.
2. The environment variable ``ARCHCHECK_<NAME>_TOKEN``.
3. ``[<name>] token = "..."`` in a credentials file outside the repo:
   ``$ARCHCHECK_CREDENTIALS`` or ``~/.config/archcheck/credentials.toml``.
"""

from __future__ import annotations

import math
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from archcheck._version import __version__

DEFAULT_CREDENTIALS = Path("~/.config/archcheck/credentials.toml")


def user_agent() -> str:
    """User-Agent sent to every archive. Set the contact with ``ARCHCHECK_CONTACT``."""
    contact = os.environ.get(
        "ARCHCHECK_CONTACT", "https://github.com/Smithsonian/mpc-public"
    )
    return f"archcheck/{__version__} (Minor Planet Center; {contact})"


def resolve_credential(name: str) -> str | None:
    """Return the credential for adapter ``name``, or None if none is configured."""
    env = os.environ.get(f"ARCHCHECK_{name.upper()}_TOKEN")
    if env:
        return env
    path = Path(
        os.environ.get("ARCHCHECK_CREDENTIALS", str(DEFAULT_CREDENTIALS))
    ).expanduser()
    if not path.is_file():
        return None
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    section = data.get(name)
    if isinstance(section, dict):
        token = section.get("token")
        return str(token) if token else None
    return None


@dataclass(frozen=True)
class Settings:
    """Tolerances and policy settings. The defaults are starting values that the MPC can tune."""

    time_tolerance_s: float = 1.0
    edge_margin_deg: float = 10.0 / 3600.0
    retry_after_hours: float = 6.0
    night_gap_hours: float = 4.0
    max_split_depth: int = 6
    max_fallback_calls: int = 200
    # A source that is down (SourceUnavailable) this many times in one batch
    # is not asked again in that batch. A credential failure stops it at once.
    max_source_failures: int = 2

    def __post_init__(self) -> None:
        """Refuse values that would make the checks wrong (for example a negative tolerance)."""
        for name in (
            "time_tolerance_s",
            "edge_margin_deg",
            "retry_after_hours",
            "night_gap_hours",
        ):
            value = getattr(self, name)
            if not (math.isfinite(value) and value >= 0):
                raise ValueError(f"Settings.{name} must be a number >= 0, not {value}")
        if self.max_split_depth < 0:
            raise ValueError("Settings.max_split_depth must be >= 0")
        if self.max_fallback_calls < 0:
            raise ValueError("Settings.max_fallback_calls must be >= 0")
        if self.max_source_failures < 1:
            raise ValueError("Settings.max_source_failures must be >= 1")

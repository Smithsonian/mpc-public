"""Archive adapters. Add new adapters to ``ADAPTER_CLASSES``."""

from archcheck.adapters.base import ArchiveAdapter

# No archive is registered yet. Each adapter adds itself here, and to the
# registry (archcheck/registry/obscodes.toml).
ADAPTER_CLASSES: dict[str, type[ArchiveAdapter]] = {}

__all__ = [
    "ADAPTER_CLASSES",
    "ArchiveAdapter",
]

"""Archive adapters. Add new adapters to ``ADAPTER_CLASSES``."""

from archcheck.adapters.base import ArchiveAdapter
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter

ADAPTER_CLASSES: dict[str, type[ArchiveAdapter]] = {
    NoirlabArchiveAdapter.name: NoirlabArchiveAdapter,
}

__all__ = ["ADAPTER_CLASSES", "ArchiveAdapter", "NoirlabArchiveAdapter"]

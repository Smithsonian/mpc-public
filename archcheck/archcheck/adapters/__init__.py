"""Archive adapters. Add new adapters to ``ADAPTER_CLASSES``."""

from archcheck.adapters.base import ArchiveAdapter
from archcheck.adapters.datalab_nsc import DatalabNscAdapter
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter

ADAPTER_CLASSES: dict[str, type[ArchiveAdapter]] = {
    NoirlabArchiveAdapter.name: NoirlabArchiveAdapter,
    DatalabNscAdapter.name: DatalabNscAdapter,
}

__all__ = [
    "ADAPTER_CLASSES",
    "ArchiveAdapter",
    "DatalabNscAdapter",
    "NoirlabArchiveAdapter",
]

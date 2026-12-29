"""Archive adapters. Add new adapters to ``ADAPTER_CLASSES``."""

from archcheck.adapters.base import ArchiveAdapter
from archcheck.adapters.cadc_ssois import CadcSsoisAdapter
from archcheck.adapters.datalab_nsc import DatalabNscAdapter
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter

ADAPTER_CLASSES: dict[str, type[ArchiveAdapter]] = {
    NoirlabArchiveAdapter.name: NoirlabArchiveAdapter,
    DatalabNscAdapter.name: DatalabNscAdapter,
    CadcSsoisAdapter.name: CadcSsoisAdapter,
}

__all__ = [
    "ADAPTER_CLASSES",
    "ArchiveAdapter",
    "CadcSsoisAdapter",
    "DatalabNscAdapter",
    "NoirlabArchiveAdapter",
]

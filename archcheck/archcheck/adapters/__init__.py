"""Archive adapters. Add new adapters to ``ADAPTER_CLASSES``."""

from archcheck.adapters.base import ArchiveAdapter
from archcheck.adapters.cadc_cfht import CadcCfhtAdapter
from archcheck.adapters.cadc_ssois import CadcSsoisAdapter
from archcheck.adapters.cadc_subaru import CadcSubaruAdapter
from archcheck.adapters.datalab_nsc import DatalabNscAdapter
from archcheck.adapters.mast_hst import MastHstAdapter
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter
from archcheck.adapters.rubin_ppdb import RubinPpdbAdapter
from archcheck.adapters.smoka_hsc import SmokaHscAdapter

ADAPTER_CLASSES: dict[str, type[ArchiveAdapter]] = {
    NoirlabArchiveAdapter.name: NoirlabArchiveAdapter,
    DatalabNscAdapter.name: DatalabNscAdapter,
    CadcSsoisAdapter.name: CadcSsoisAdapter,
    CadcCfhtAdapter.name: CadcCfhtAdapter,
    CadcSubaruAdapter.name: CadcSubaruAdapter,
    RubinPpdbAdapter.name: RubinPpdbAdapter,
    MastHstAdapter.name: MastHstAdapter,
    SmokaHscAdapter.name: SmokaHscAdapter,
}

__all__ = [
    "ADAPTER_CLASSES",
    "ArchiveAdapter",
    "CadcCfhtAdapter",
    "CadcSsoisAdapter",
    "CadcSubaruAdapter",
    "DatalabNscAdapter",
    "MastHstAdapter",
    "NoirlabArchiveAdapter",
    "RubinPpdbAdapter",
    "SmokaHscAdapter",
]

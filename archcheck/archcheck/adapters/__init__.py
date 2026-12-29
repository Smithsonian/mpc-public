"""Archive adapters. Add new adapters to ``ADAPTER_CLASSES``."""

from archcheck.adapters.base import ArchiveAdapter
from archcheck.adapters.cadc_cfht import CadcCfhtAdapter
from archcheck.adapters.cadc_ssois import CadcSsoisAdapter
from archcheck.adapters.datalab_nsc import DatalabNscAdapter
from archcheck.adapters.mast_hst import MastHstAdapter
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter
from archcheck.adapters.rubin_dp2 import RubinDp2Adapter
from archcheck.adapters.rubin_ppdb import RubinPpdbAdapter

ADAPTER_CLASSES: dict[str, type[ArchiveAdapter]] = {
    NoirlabArchiveAdapter.name: NoirlabArchiveAdapter,
    DatalabNscAdapter.name: DatalabNscAdapter,
    CadcSsoisAdapter.name: CadcSsoisAdapter,
    CadcCfhtAdapter.name: CadcCfhtAdapter,
    RubinPpdbAdapter.name: RubinPpdbAdapter,
    RubinDp2Adapter.name: RubinDp2Adapter,
    MastHstAdapter.name: MastHstAdapter,
}

__all__ = [
    "ADAPTER_CLASSES",
    "ArchiveAdapter",
    "CadcCfhtAdapter",
    "CadcSsoisAdapter",
    "DatalabNscAdapter",
    "MastHstAdapter",
    "NoirlabArchiveAdapter",
    "RubinDp2Adapter",
    "RubinPpdbAdapter",
]

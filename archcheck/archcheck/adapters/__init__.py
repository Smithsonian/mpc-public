"""Archive adapters. Add new adapters to ``ADAPTER_CLASSES``."""

from archcheck.adapters.base import ArchiveAdapter
from archcheck.adapters.cadc_cfht import CadcCfhtAdapter
from archcheck.adapters.cadc_ssois import CadcSsoisAdapter
from archcheck.adapters.datalab_nsc import DatalabNscAdapter
from archcheck.adapters.fink_ztf import FinkZtfAdapter
from archcheck.adapters.irsa_ztf import IrsaZtfAdapter
from archcheck.adapters.mast_hst import MastHstAdapter
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter
from archcheck.adapters.rubin_ppdb import RubinPpdbAdapter

ADAPTER_CLASSES: dict[str, type[ArchiveAdapter]] = {
    NoirlabArchiveAdapter.name: NoirlabArchiveAdapter,
    DatalabNscAdapter.name: DatalabNscAdapter,
    CadcSsoisAdapter.name: CadcSsoisAdapter,
    CadcCfhtAdapter.name: CadcCfhtAdapter,
    RubinPpdbAdapter.name: RubinPpdbAdapter,
    MastHstAdapter.name: MastHstAdapter,
    IrsaZtfAdapter.name: IrsaZtfAdapter,
    FinkZtfAdapter.name: FinkZtfAdapter,
}

__all__ = [
    "ADAPTER_CLASSES",
    "ArchiveAdapter",
    "CadcCfhtAdapter",
    "CadcSsoisAdapter",
    "DatalabNscAdapter",
    "FinkZtfAdapter",
    "IrsaZtfAdapter",
    "MastHstAdapter",
    "NoirlabArchiveAdapter",
    "RubinPpdbAdapter",
]

"""The packaged registry's entries for W84 (DECam)."""

from datetime import date

from conftest import all_active

from archcheck.models import Reason
from archcheck.registry import load_registry


def test_packaged_registry_has_w84_in_order():
    srcs = all_active("W84").sources_for("W84", date(2019, 3, 5))
    assert [s.adapter for s in srcs] == ["noirlab_archive", "datalab_nsc", "cadc_ssois"]
    assert srcs[0].role == "authoritative"


def test_w84_before_decam_is_out_of_coverage():
    reg = all_active("W84")
    assert reg.sources_for("W84", date(2010, 1, 1)) == ()
    assert reg.not_checkable_reason("W84", date(2010, 1, 1)) is Reason.OUT_OF_COVERAGE


def test_packaged_registry_has_no_active_source():
    # Every source is "testing" until it has a reviewed validation record and
    # a period in shadow mode (review D13).
    assert [s.adapter for s in load_registry().source if s.status == "active"] == []

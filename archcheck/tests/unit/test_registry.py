from datetime import date

import pytest
from pydantic import ValidationError

from archcheck.registry import Registry, load_registry

ENTRY = {
    "obscode": "W84",
    "adapter": "a",
    "role": "authoritative",
    "priority": 0,
    "tier": "public",
    "status": "active",
    "coverage_start": "2012-09-01",
    "coverage_end": "open",
}


def test_packaged_registry_has_w84():
    reg = load_registry()
    srcs = reg.accepted_sources("W84", date(2019, 3, 5))
    assert [s.adapter for s in srcs] == ["noirlab_archive", "datalab_nsc", "cadc_ssois"]
    assert srcs[0].role == "authoritative"


def test_unknown_obscode_and_out_of_coverage_are_empty():
    reg = load_registry()
    assert reg.accepted_sources("ZZZ", date(2019, 3, 5)) == []
    assert reg.accepted_sources("W84", date(2010, 1, 1)) == []


def test_only_active_entries_count():
    reg = Registry(registry_version="t", source=(dict(ENTRY, status="proposed"),))
    assert reg.accepted_sources("W84", date(2019, 1, 1)) == []


def test_fallbacks_sorted_after_authoritative():
    reg = Registry(
        registry_version="t",
        source=(
            dict(ENTRY, adapter="fb2", role="fallback", priority=2),
            dict(ENTRY, adapter="fb1", role="fallback", priority=1),
            ENTRY,
        ),
    )
    assert [s.adapter for s in reg.accepted_sources("W84", date(2019, 1, 1))] == [
        "a",
        "fb1",
        "fb2",
    ]


def test_overlapping_authoritative_rejected():
    with pytest.raises(ValidationError):
        Registry(registry_version="t", source=(ENTRY, dict(ENTRY, adapter="b")))


def test_priority_must_match_role():
    with pytest.raises(ValidationError):
        Registry(registry_version="t", source=(dict(ENTRY, priority=1),))


def test_packaged_registry_routes_w84_explicitly():
    reg = load_registry()
    assert [r.id for r in reg.rules("W84")] == ["W84:all"]


def test_obscode_without_routes_gets_implicit_default():
    reg = Registry(registry_version="t", source=(ENTRY,))
    assert [r.id for r in reg.rules("W84")] == ["W84:default"]

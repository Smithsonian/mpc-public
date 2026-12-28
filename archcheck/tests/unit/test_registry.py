from datetime import date

import pytest
from pydantic import ValidationError

from archcheck.models import Reason
from archcheck.registry import Registry, load_registry

ENTRY = {
    "obscode": "T01",
    "adapter": "a",
    "role": "authoritative",
    "priority": 0,
    "status": "active",
    "coverage_start": "2012-09-01",
    "coverage_end": "open",
}
DAY = date(2019, 3, 5)


def reg(*entries):
    return Registry(registry_version="t", source=entries)


def test_packaged_registry_loads():
    assert load_registry().registry_version


FALLBACK = dict(ENTRY, adapter="b", role="fallback", priority=1)


@pytest.mark.parametrize(
    "entries",
    [
        (ENTRY, dict(FALLBACK, priority=-1)),
        (dict(ENTRY, coverage_start="2020-01-01", coverage_end="2019-01-01"),),
        (ENTRY, FALLBACK, FALLBACK),
    ],
    ids=["negative fallback priority", "coverage ends before it starts", "duplicate"],
)
def test_bad_registry_entries_are_refused(entries):
    with pytest.raises(ValueError):
        reg(*entries)


def test_active_authoritative_source_covering_the_date_is_used():
    assert [s.adapter for s in reg(ENTRY).sources_for("T01", DAY)] == ["a"]


def test_fallbacks_follow_the_authoritative_source_in_priority_order():
    r = reg(
        dict(ENTRY, adapter="fb2", role="fallback", priority=2),
        dict(ENTRY, adapter="fb1", role="fallback", priority=1),
        ENTRY,
    )
    assert [s.adapter for s in r.sources_for("T01", DAY)] == ["a", "fb1", "fb2"]


def test_fallbacks_in_testing_are_left_out():
    r = reg(
        ENTRY, dict(ENTRY, adapter="fb", role="fallback", priority=1, status="testing")
    )
    assert [s.adapter for s in r.sources_for("T01", DAY)] == ["a"]


@pytest.mark.parametrize(
    ("entries", "obscode", "day", "reason"),
    [
        ((ENTRY,), "ZZZ", DAY, Reason.NO_ADAPTER),
        ((ENTRY,), "T01", date(2010, 1, 1), Reason.OUT_OF_COVERAGE),
        ((dict(ENTRY, coverage_end="2015-01-01"),), "T01", DAY, Reason.OUT_OF_COVERAGE),
        ((dict(ENTRY, status="testing"),), "T01", DAY, Reason.NOT_VALIDATED),
        # A fallback alone cannot check: it can never reject.
        (
            (dict(ENTRY, role="fallback", priority=1),),
            "T01",
            DAY,
            Reason.OUT_OF_COVERAGE,
        ),
    ],
)
def test_not_checkable_reasons(entries, obscode, day, reason):
    r = reg(*entries)
    assert r.sources_for(obscode, day) == ()
    assert r.not_checkable_reason(obscode, day) is reason


def test_authoritative_sources_may_follow_each_other_in_time():
    r = reg(
        dict(ENTRY, coverage_end="2015-12-31"),
        dict(ENTRY, adapter="b", coverage_start="2016-01-01"),
    )
    assert [s.adapter for s in r.sources_for("T01", date(2017, 1, 1))] == ["b"]


def test_overlapping_authoritative_rejected():
    with pytest.raises(ValidationError, match="overlapping"):
        reg(ENTRY, dict(ENTRY, adapter="b"))


def test_priority_must_match_role():
    with pytest.raises(ValidationError):
        reg(dict(ENTRY, priority=1))


@pytest.mark.parametrize("status", ["proposed", "shadow", "retired"])
def test_only_active_and_testing_statuses(status):
    with pytest.raises(ValidationError):
        reg(dict(ENTRY, status=status))


def test_only_an_authoritative_source_covers_all_telescopes():
    with pytest.raises(ValueError, match="only for the authoritative source"):
        reg(ENTRY, dict(FALLBACK, covers_all_telescopes=True))


def test_covers_all_telescopes_is_false_unless_stated():
    assert reg(ENTRY).source[0].covers_all_telescopes is False


PPDB = dict(ENTRY, adapter="ppdb", sub_id_pattern="AB-[0-9]+")


def test_sub_id_pattern_must_match_the_whole_id():
    r = reg(PPDB)
    assert [s.adapter for s in r.sources_for("T01", DAY, "AB-12")] == ["ppdb"]
    for other in ("AB-12-A", "", "XAB-12"):
        assert r.sources_for("T01", DAY, other) == ()
        assert r.not_checkable_reason("T01", DAY, other) is Reason.UNSUPPORTED_ID


def test_bad_sub_id_pattern_rejected():
    with pytest.raises(ValidationError, match="sub_id_pattern"):
        reg(dict(PPDB, sub_id_pattern="("))


def test_authoritative_sources_may_overlap_with_different_id_patterns():
    r = reg(PPDB, ENTRY)
    assert [s.adapter for s in r.sources_for("T01", DAY, "AB-12")] == ["ppdb"]
    assert [s.adapter for s in r.sources_for("T01", DAY, "other")] == ["a"]


def test_out_of_coverage_comes_before_unsupported_id():
    r = reg(PPDB)
    assert (
        r.not_checkable_reason("T01", date(2010, 1, 1), "x") is Reason.OUT_OF_COVERAGE
    )


def test_packaged_x05_ppdb_takes_only_alert_production_ids():
    r = load_registry()
    day = date(2026, 6, 1)
    assert r.not_checkable_reason("X05", day, "LSST-AP-DS-123") is Reason.NOT_VALIDATED
    for sub_id in ("LSST-AP-DS-123-A", "LSST-AP-DS-123-B", ""):
        assert r.not_checkable_reason("X05", day, sub_id) is Reason.UNSUPPORTED_ID


def test_a_time_tolerance_is_positive_and_only_for_the_official_source():
    assert reg(dict(ENTRY, time_tolerance_s=0.005)).source[0].time_tolerance_s == 0.005
    with pytest.raises(ValidationError):
        reg(dict(ENTRY, time_tolerance_s=0.0))
    with pytest.raises(ValidationError, match="only for the authoritative"):
        reg(
            ENTRY,
            dict(
                ENTRY,
                adapter="fb",
                role="fallback",
                priority=1,
                covers_all_telescopes=False,
                time_tolerance_s=1.0,
            ),
        )

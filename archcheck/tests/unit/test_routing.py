"""Routing on obscode + program code + observation date + age at receipt.

The ATLAS and Rubin registries here are examples of Matt's cases
(Dec 9 2026). The obscodes, program codes and adapter names are placeholders.
They are not real MPC assignments.
"""

from datetime import UTC, datetime, timedelta

import pytest
from conftest import FakeArchive, mid_exposure
from pydantic import ValidationError

from archcheck import Checker, Decision, Reason, make_tracklet
from archcheck.registry import Registry

NOW = datetime(2026, 12, 9, 12, tzinfo=UTC)
OLD = "2025-03-01T06:00:00"  # well past a 30-day horizon
RECENT = "2026-12-08T06:00:00"  # one day before receipt
POS = (10.0, 5.0)


def source(code, adapter, role="authoritative", priority=0, **kw):
    return {
        "obscode": code,
        "adapter": adapter,
        "role": role,
        "priority": priority,
        "status": "active",
        "coverage_start": "2015-01-01",
        "coverage_end": "open",
        **kw,
    }


def archive(label, mid_times, obscode):
    """A fake archive with one 30 s exposure at POS for each mid-time."""
    exposures = [
        mid_exposure(label, t, POS, eid=f"{label}-{i}") for i, t in enumerate(mid_times)
    ]
    return FakeArchive(label, exposures, obscodes=(obscode,))


def check(checker, code, time, prog=""):
    return checker.check_observation(
        code, time, *POS, program_code=prog, now=NOW, received=NOW
    )


# ---------------------------------------------------------------- ATLAS-style


ATLAS = Registry(
    registry_version="t",
    source=(source("T08", "atlas_archive"),),
    route=(
        {
            "id": "T08:survey-live",
            "obscode": "T08",
            "programs": ["AT"],
            "action": "exempt",
            "max_age_days": 30,
            "note": "survey's own live pipeline",
        },
        {"id": "T08:archive", "obscode": "T08", "action": "check", "min_age_days": 30},
        {
            "id": "T08:too-recent",
            "obscode": "T08",
            "action": "not_accepted",
            "resubmit_after_age_days": 30,
        },
    ),
)


@pytest.fixture
def atlas():
    arch = archive("atlas_archive", [OLD], "T08")
    return Checker(registry=ATLAS, adapters={"atlas_archive": arch}), arch


def test_survey_live_submission_is_exempt_without_archive_call(atlas):
    c, arch = atlas
    r = check(c, "T08", RECENT, prog="AT")
    assert (r.decision, r.reason, r.route) == (
        Decision.EXEMPT,
        Reason.EXEMPT,
        "T08:survey-live",
    )
    assert arch.calls == 0


def test_survey_archival_submission_is_checked(atlas):
    c, arch = atlas
    r = check(c, "T08", OLD, prog="AT")
    assert (r.decision, r.route) == (Decision.PASS, "T08:archive")
    assert arch.calls == 1


def test_other_team_archival_data_is_checked(atlas):
    c, _ = atlas
    r = check(c, "T08", OLD, prog="ZZ")
    assert (r.decision, r.route) == (Decision.PASS, "T08:archive")


def test_other_team_archival_miss_is_rejected(atlas):
    c, _ = atlas
    r = check(c, "T08", "2025-03-02T06:00:00", prog="ZZ")
    assert (r.decision, r.reason, r.route) == (
        Decision.REJECT,
        Reason.NO_EXPOSURE,
        "T08:archive",
    )


def test_other_team_recent_data_not_accepted_with_resubmit_date(atlas):
    c, arch = atlas
    r = check(c, "T08", RECENT, prog="ZZ")
    assert (r.decision, r.route) == (Decision.NOT_ACCEPTED, "T08:too-recent")
    assert r.resubmit_after is not None and r.resubmit_after.startswith("2027-01-07")
    assert arch.calls == 0


def test_absolute_date_cutoff():
    reg = Registry(
        registry_version="t",
        source=(source("T08", "atlas_archive"),),
        route=(
            {
                "id": "T08:before-2026",
                "obscode": "T08",
                "action": "check",
                "obs_date_to": "2025-12-31",
            },
            {"id": "T08:live", "obscode": "T08", "action": "exempt"},
        ),
    )
    c = Checker(registry=reg, adapters={"atlas_archive": archive("a", [OLD], "T08")})
    assert check(c, "T08", OLD).route == "T08:before-2026"
    assert check(c, "T08", RECENT).decision is Decision.EXEMPT


def test_mixed_tracklet_rollup(atlas):
    c, _ = atlas
    trk = make_tracklet(
        "T08",
        [RECENT, RECENT],
        [POS[0]] * 2,
        [POS[1]] * 2,
        tracklet_id="x",
        program_code="AT",
    )
    assert c.check_tracklet(trk, now=NOW).decision is Decision.EXEMPT


def test_received_defaults_to_now(atlas):
    c, _ = atlas
    later = NOW + timedelta(days=60)
    r = c.check_observation("T08", RECENT, *POS, program_code="AT", now=later)
    assert r.route == "T08:archive"


# ---------------------------------------------------------------- Rubin-style


RUBIN = Registry(
    registry_version="t",
    source=(source("X05", "archive_1"), source("X05", "archive_2")),
    route=(
        {
            "id": "X05:prog1",
            "obscode": "X05",
            "programs": ["1"],
            "action": "check",
            "sources": ["archive_1"],
        },
        {
            "id": "X05:prog2",
            "obscode": "X05",
            "programs": ["2"],
            "action": "check",
            "sources": ["archive_2"],
        },
    ),
)


def test_program_codes_route_to_different_archives():
    a1 = archive("archive_1", [OLD], "X05")
    a2 = archive("archive_2", [], "X05")
    c = Checker(registry=RUBIN, adapters={"archive_1": a1, "archive_2": a2})
    r1 = check(c, "X05", OLD, prog="1")
    r2 = check(c, "X05", OLD, prog="2")
    assert (r1.decision, r1.decided_by, r1.route) == (
        Decision.PASS,
        "archive_1",
        "X05:prog1",
    )
    assert (r2.decision, r2.decided_by, r2.route) == (
        Decision.REJECT,
        "archive_2",
        "X05:prog2",
    )
    assert (a1.calls, a2.calls) == (1, 1)


def test_unrouted_program_not_accepted():
    c = Checker(registry=RUBIN, adapters={})
    r = check(c, "X05", OLD, prog="3")
    assert (r.decision, r.route) == (Decision.NOT_ACCEPTED, None)


def test_two_authoritative_sources_need_separate_routes():
    with pytest.raises(ValidationError, match="overlapping authoritative"):
        Registry(
            registry_version="t",
            source=(source("X05", "archive_1"), source("X05", "archive_2")),
        )


# ---------------------------------------------------------------- validation


def test_route_naming_unknown_source_refused():
    with pytest.raises(ValidationError, match="no \\[\\[source\\]\\]"):
        Registry(
            registry_version="t",
            source=(source("X05", "archive_1"),),
            route=(
                {"id": "r", "obscode": "X05", "action": "check", "sources": ["nope"]},
            ),
        )


def test_duplicate_route_ids_refused():
    rule = {"id": "r", "obscode": "X05", "action": "exempt"}
    with pytest.raises(ValidationError, match="duplicate"):
        Registry(registry_version="t", source=(), route=(rule, rule))


def test_packaged_w84_results_record_route():
    from archcheck.registry import load_registry

    c = Checker(registry=load_registry(), adapters={})
    r = c.check_observation("ZZZ", OLD, *POS, now=NOW)
    assert r.route is None and r.decision is Decision.NOT_ACCEPTED


def test_sub_id_pattern_must_match_the_whole_id():
    from archcheck.registry.registry import RouteRule

    rule = RouteRule(id="r", obscode="X05", action="check", sub_id_pattern="AB-[0-9]+")
    t = datetime(2026, 1, 1, tzinfo=UTC)
    assert rule.matches("", t, t, "AB-12")
    assert not rule.matches("", t, t, "AB-12-A")
    assert not rule.matches("", t, t, "")
    with pytest.raises(ValueError, match="sub_id_pattern"):
        RouteRule(id="r", obscode="X05", action="check", sub_id_pattern="(")

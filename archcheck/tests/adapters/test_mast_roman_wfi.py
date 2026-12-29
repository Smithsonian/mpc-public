"""mast_roman_wfi on answers recorded from MAST on 2026-12-12.

The cassette README says which query gave each answer, and what the live
service showed.
"""

import copy
import json
from datetime import UTC, datetime

import pytest
from conftest import (
    FakeResponse,
    FakeTransport,
    all_active,
    cassette,
    exposure_times,
    make_client,
    registry_for,
)

from archcheck import Checker, Decision, Reason
from archcheck.adapters.base import ArchiveAPIError, ResultTruncated
from archcheck.adapters.mast_roman_wfi import (
    DETECTOR_REACH_DEG,
    SEARCH_URL,
    MastRomanWfiAdapter,
    parse_s_region,
)
from archcheck.models import SkyRegion, TimeWindow
from archcheck.timing import parse_utc

# Three exposures of 294.11 s (16:20:28, 16:25:38, 16:30:48 UTC), each with
# detectors WFI01, WFI02, WFI10 and WFI11 in the region, plus 12 mosaic rows.
TWO = cassette("mast_roman_wfi", "search_two_exposures")
HOUR = cassette("mast_roman_wfi", "search_dataset_k")
EMPTY = cassette("mast_roman_wfi", "search_empty")
# 14 imaging rows, 18 spectral rows and 49 mosaic rows (2026-10-30).
MIXED = cassette("mast_roman_wfi", "search_mixed_kinds")
NOW = datetime(2026, 12, 12, tzinfo=UTC)

FIRST = "r0108301001001001001_0001_wfi01_f146"
START = "2026-09-30T16:20:28.491"
END = "2026-09-30T16:25:25.763"
MID = "2026-09-30T16:22:57.127"  # the middle of START and END (297.272 s)
# The pointing hardly moves between the three exposures.
ON_WFI01 = (303.135, -19.96)  # 43 arcsec inside WFI01
IN_THE_GAP = (303.1165, -19.96)  # about 19 arcsec from both WFI01 and WFI10
NEAR_EDGE = (303.1206, -19.96)  # 5 arcsec outside WFI01: inside the edge margin
# Holds the start of the first exposure only.
WINDOW = TimeWindow(
    start_mjd=parse_utc("2026-09-30T16:20:00"), end_mjd=parse_utc("2026-09-30T16:25:00")
)
# The region of the query that recorded TWO.
REGION = SkyRegion(ra_deg=303.12, dec_deg=-19.96, radius_deg=0.02)


def answered_for(answer, low, high):
    """The rows of ``answer`` that start in [low, high], as MAST answers that range.

    MAST selects rows on their start time, so this is the answer it gives for
    a shorter range. A test that asks for a shorter window needs it: the
    adapter refuses rows outside the range it sent.
    """
    out = copy.deepcopy(answer)
    out["results"] = [
        r for r in out["results"] if low <= r["exposure_start_time"][:19] <= high
    ]
    out["totalResults"] = len(out["results"])
    return out


# The first exposure and the mosaic rows (which carry the start of their first
# exposure, 16:20:28). This is what MAST gives for WINDOW, and for the range
# the planner sends for an observation at MID (starts up to 16:22:57).
FIRST_ONLY = answered_for(TWO, "2026-09-30T16:00:00", "2026-09-30T16:23:00")


def roman(*bodies, status=200):
    t = FakeTransport([FakeResponse(status, b) for b in bodies], repeat_last=True)
    return MastRomanWfiAdapter(http=make_client(t)), t


def changed(answer, **row_changes):
    """A copy of ``answer`` with fields of row FIRST changed (None removes one)."""
    out = copy.deepcopy(answer)
    (row,) = [r for r in out["results"] if r["fileSetName"] == FIRST]
    for key, value in row_changes.items():
        if value is None:
            del row[key]
        else:
            row[key] = value
    return out


# ---------------------------------------------------------------- reading rows


def test_reads_one_exposure_per_detector():
    a, _ = roman(FIRST_ONLY)
    exposures = a.find_exposures("289", WINDOW, REGION)
    # The window holds the first exposure only. Four of its detectors are in
    # the region. The mosaic rows are left out.
    assert sorted((e.exposure_id, e.ccd) for e in exposures) == [
        ("r0108301001001001001_0001", f"WFI{n:02d}") for n in (1, 2, 10, 11)
    ]
    (e,) = [e for e in exposures if e.ccd == "WFI01"]
    assert (e.time_native, e.time_format, e.time_scale, e.time_convention) == (
        "2026-09-30T16:20:28.4910000",
        "isot",
        "UTC",
        "START",
    )
    # The length is exposure_time + one read, which is end - start.
    assert e.exptime_s == pytest.approx(294.10974 + 3.16247)
    fp = e.coverage.footprint
    assert fp.kind == "polygon" and len(fp.vertices) == 4
    assert e.coverage.level == "detector"
    assert e.extra == {
        "fileSetName": FIRST,
        "exposure_type": "WFI_IMAGE",
        "exposure_end_time": "2026-09-30T16:25:25.7630000",
        "exposure_time": 294.10974,
        "exposure_frame_time": 3.16247,
    }
    t = exposure_times(e)
    assert (t.start_utc, t.mid_utc) == (START, MID)
    assert parse_utc(t.start_utc) + e.exptime_s / 86400.0 == pytest.approx(
        parse_utc(END), abs=0.002 / 86400.0
    )


def test_exposure_outside_the_window_is_left_out_here():
    # The service gets a wider range (see the next test). The exact window is
    # applied by the base class, on the exposure start.
    a, _ = roman(answered_for(TWO, "2026-09-30T16:24:58", "2026-09-30T16:30:02"))
    late = TimeWindow(
        start_mjd=parse_utc("2026-09-30T16:25:00"),
        end_mjd=parse_utc("2026-09-30T16:30:00"),
    )
    assert {e.exposure_id for e in a.find_exposures("289", late, REGION)} == {
        "r0108301001001001001_0002"
    }


def test_a_time_that_ends_in_z_is_read():
    a, _ = roman(
        changed(FIRST_ONLY, exposure_start_time="2026-09-30T16:20:28.4910000Z")
    )
    (e,) = [e for e in a.find_exposures("289", WINDOW, REGION) if e.ccd == "WFI01"]
    assert exposure_times(e).start_utc == START


def test_only_single_imaging_exposures_are_kept():
    # The recorded answer also holds spectral exposures and mosaics. Both are
    # out of scope.
    a, _ = roman(MIXED)
    window = TimeWindow(
        start_mjd=parse_utc("2026-10-30T09:50:00"),
        end_mjd=parse_utc("2026-10-30T10:20:00"),
    )
    region = SkyRegion(ra_deg=268.81, dec_deg=65.29, radius_deg=0.02)
    exposures = a.find_exposures("289", window, region)
    assert len(exposures) == 14
    assert {e.extra["exposure_type"] for e in exposures} == {"WFI_IMAGE"}


@pytest.mark.parametrize("category", ["microlensing", "spectra"])
def test_other_categories_listed_by_the_service_are_left_out(category):
    # The service lists these categories. None was seen in an answer yet.
    a, _ = roman(changed(FIRST_ONLY, dataset_category=category))
    exposures = a.find_exposures("289", WINDOW, REGION)
    assert FIRST not in {e.extra["fileSetName"] for e in exposures}
    assert len(exposures) == 3


def test_a_row_outside_the_range_sent_is_an_error():
    # MAST ignores a condition on a column it does not know (checked live).
    # Then rows from any date come back. That must not pass as an answer.
    a, _ = roman(changed(FIRST_ONLY, exposure_start_time="2026-10-08T16:20:28.4910000"))
    with pytest.raises(ArchiveAPIError, match="did not apply the time condition"):
        a.find_exposures("289", WINDOW, REGION)


def test_end_time_is_one_read_after_start_plus_exposure_time():
    # Live finding (2026-12-12): end - start = exposure_time + 3.162 s on every
    # row: one read, exposure_frame_time. So the adapter gives exposure_time +
    # exposure_frame_time as the length, and the mid-time is the middle of
    # start and end. The other candidates are 1.58 s
    # from it, inside the 2 s tolerance for 289, until the MPC decides
    # (TODO.md).
    for row in HOUR["results"]:
        start = parse_utc(row["exposure_start_time"])
        end = parse_utc(row["exposure_end_time"])
        extra = (end - start) * 86400.0 - row["exposure_time"]
        assert extra == pytest.approx(row["exposure_frame_time"], abs=0.002)


@pytest.mark.parametrize(
    "change",
    [{"exposure_type": "WFI_NEW_MODE"}, {"dataset_category": "visit"}],
    ids=["unknown exposure type", "unknown dataset category"],
)
def test_a_kind_of_row_that_is_not_known_is_an_error(change):
    # Leaving such a row out without a word could reject real data.
    a, _ = roman(changed(FIRST_ONLY, **change))
    with pytest.raises(ArchiveAPIError, match="unknown"):
        a.find_exposures("289", WINDOW, REGION)


@pytest.mark.parametrize(
    "change",
    [
        {"s_region": ""},
        {"exposure_start_time": ""},
        {"exposure_time": "long"},
        {"exposure_frame_time": None},
        {"exposure_end_time": ""},
        {"detector": ""},
        {"exposure_time": None},
    ],
    ids=[
        "no outline",
        "no time",
        "bad exposure time",
        "no read time",
        "no end time",
        "no detector",
        "no column",
    ],
)
def test_a_row_that_cannot_be_read_raises_rather_than_dropping(change):
    a, _ = roman(changed(FIRST_ONLY, **change))
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("289", WINDOW, REGION)


# ---------------------------------------------------------------- outlines


@pytest.mark.parametrize(
    "text",
    [
        "POLYGON ICRS 10.0 20.0 10.1 20.0 10.1 20.1 10.0 20.1",
        "POLYGON 10.0 20.0 10.1 20.0 10.1 20.1 10.0 20.1",
        "polygon icrs 10.0 20.0 10.1 20.0 10.1 20.1 10.0 20.1",
        "POLYGON ICRS 10.0 20.0 10.1 20.0 10.1 20.1 10.0 20.1 10.0 20.0",
        "POLYGON FK5 10.0 20.0 10.1 20.0 10.1 20.1 10.0 20.1",
        "POLYGON J2000 10.0 20.0 10.1 20.0 10.1 20.1 10.0 20.1",
    ],
    ids=["with frame", "no frame", "lower case", "closed ring", "FK5", "J2000"],
)
def test_outline_forms_that_are_read(text):
    fp = parse_s_region(text)
    assert fp.kind == "polygon"
    assert fp.vertices[:4] == ((10.0, 20.0), (10.1, 20.0), (10.1, 20.1), (10.0, 20.1))


@pytest.mark.parametrize(
    "text",
    [
        "CIRCLE ICRS 10.0 20.0 0.1",
        "POLYGON ICRS 10.0 20.0 10.1 20.0 10.1",
        "POLYGON ICRS 10.0 20.0 10.1 20.0",
        "POLYGON ICRS 10.0 20.0 10.1 north 10.1 20.1",
        "POLYGON ICRS 10.0 20.0 10.0 20.0 10.0 20.0",
        "",
        # A word that is not a frame name is never skipped, even if it is all
        # letters. With "nan" skipped, these six numbers would make a wrong
        # outline without any error.
        "POLYGON nan 10.0 20.0 10.1 20.0 10.1 20.1",
        "POLYGON inf 10.0 20.0 10.1 20.0 10.1 20.1",
        "POLYGON NaN 10.0 20.0 10.1 20.0 10.1 20.1",
        "POLYGON GALACTIC 10.0 20.0 10.1 20.0 10.1 20.1 10.0 20.1",
    ],
    ids=[
        "circle",
        "odd count",
        "two corners",
        "not a number",
        "no area",
        "empty",
        "nan first",
        "inf first",
        "NaN first",
        "other frame",
    ],
)
def test_outlines_that_are_refused(text):
    with pytest.raises(ArchiveAPIError):
        parse_s_region(text)


# ---------------------------------------------------------------- the query


def test_query_is_bounded_in_time_sky_and_rows():
    a, t = roman(EMPTY)
    assert a.find_exposures("289", WINDOW, REGION) == []
    (req,) = t.requests
    assert (req["method"], req["url"]) == ("POST", SEARCH_URL)
    assert req["params"] is None
    body = req["json"]
    assert body["limit"] == a.max_rows_per_query and body["offset"] == 0
    assert body["skip_count"] is False  # so that totalResults is filled
    assert body["target"] == ["303.12 -19.96"]
    assert body["radius_units"] == "arcseconds"
    assert body["radius"] == pytest.approx((0.02 + DETECTOR_REACH_DEG) * 3600.0)
    # Whole seconds, 2 s wider at each end than the window the base class
    # sends, which ends 120 s after the planned window (query_window).
    assert body["conditions"] == [
        {"exposure_start_time": "2026-09-30 16:19:58..2026-09-30 16:27:02"}
    ]
    for column in (
        "fileSetName",
        "detector",
        "exposure_time",
        "s_region",
        "exposure_end_time",
    ):
        assert column in body["select_cols"]


def test_no_token_is_sent():
    a, t = roman(EMPTY)
    a.find_exposures("289", WINDOW, REGION)
    names = {k.lower() for k in t.requests[0]["headers"]}
    assert names == {"user-agent", "accept"}


def test_largest_cone_stays_within_30_arcmin():
    # astroquery refuses a larger cone for this service.
    reach = MastRomanWfiAdapter.max_region_deg / 2.0 + DETECTOR_REACH_DEG
    assert reach * 60.0 <= 30.0


# ---------------------------------------------------------------- cut-off answers


def cut_off(answer, **changes):
    out = copy.deepcopy(answer)
    for key, value in changes.items():
        if key == "used_limit":
            out["search_params"]["limit"] = value
        else:
            out[key] = value
    return out


@pytest.mark.parametrize(
    "answer",
    [
        cut_off(TWO, totalResults=25),
        cut_off(TWO, used_limit=24),
        cut_off(TWO, used_limit=3),
    ],
    ids=["more rows exist", "the service used a lower limit", "limit below the rows"],
)
def test_a_cut_off_answer_is_truncation(answer):
    a, _ = roman(answer)
    with pytest.raises(ResultTruncated):
        a.find_exposures("289", WINDOW, REGION)


def test_rows_at_our_own_limit_is_truncation():
    a, _ = roman(TWO)
    a.max_rows_per_query = 24
    with pytest.raises(ResultTruncated):
        a.find_exposures("289", WINDOW, REGION)


@pytest.mark.parametrize(
    "answer",
    [
        {k: v for k, v in TWO.items() if k != "totalResults"},
        cut_off(TWO, totalResults="24"),
        cut_off(TWO, results={"rows": []}),
        cut_off(TWO, results=[FIRST], totalResults=1),
        [TWO],
    ],
    ids=[
        "no count",
        "count is text",
        "results is not a list",
        "a row is not an object",
        "answer is a list",
    ],
)
def test_an_answer_with_another_shape_is_an_api_error(answer):
    # Without the count, a cut-off answer could not be seen.
    a, _ = roman(answer)
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("289", WINDOW, REGION)


def test_an_answer_that_does_not_repeat_the_limit_is_still_read():
    # search_params repeats the request. Without it, our own limit is used.
    answer = {k: v for k, v in FIRST_ONLY.items() if k != "search_params"}
    a, _ = roman(answer)
    assert len(a.find_exposures("289", WINDOW, REGION)) == 4


def test_bad_query_is_an_api_error():
    # Recorded: MAST answers a request it cannot read with HTTP 422.
    a, _ = roman(cassette("mast_roman_wfi", "search_bad_query"), status=422)
    with pytest.raises(ArchiveAPIError):
        a.find_exposures("289", WINDOW, REGION)


# ---------------------------------------------------------------- the registry


def test_packaged_registry_keeps_289_in_testing():
    # Not checkable until the adapter has been checked against live answers.
    c = Checker(registry=registry_for("289"), adapters={})
    r = c.check_observation("289", MID, *ON_WFI01, now=NOW)
    assert (r.decision, r.reason) == (Decision.NOT_CHECKABLE, Reason.NOT_VALIDATED)


# ---------------------------------------------------------------- end to end, with 289 active


def check(time, position, answer=FIRST_ONLY):
    a, _ = roman(answer)
    c = Checker(registry=all_active("289"), adapters={"mast_roman_wfi": a})
    return c.check_observation("289", time, *position, now=NOW)


def at(offset_s):
    """A reported time ``offset_s`` after the mid-time of the first exposure."""
    return parse_utc(MID) + offset_s / 86400.0


def test_mid_time_on_a_detector_passes():
    r = check(MID, ON_WFI01)
    assert (r.decision, r.reason, r.decided_by) == (
        Decision.PASS,
        Reason.MID_MATCH,
        "mast_roman_wfi",
    )
    assert (r.match.exposure.exposure_id, r.match.exposure.ccd) == (
        "r0108301001001001001_0001",
        "WFI01",
    )


def test_start_time_is_rejected():
    r = check(START, ON_WFI01)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.START_TIME)


def test_end_time_is_rejected():
    r = check(END, ON_WFI01)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.END_TIME)


def test_position_between_two_detectors_is_rejected():
    r = check(MID, IN_THE_GAP)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.NO_EXPOSURE)


def test_position_just_outside_a_detector_passes():
    r = check(MID, NEAR_EDGE)
    assert (r.decision, r.reason) == (Decision.PASS, Reason.MID_MATCH)


@pytest.mark.parametrize(
    ("offset_s", "decision"),
    [(1.581, Decision.PASS), (-1.581, Decision.PASS), (3.2, Decision.REJECT)],
    ids=[
        "middle of the science reads",
        "start + exposure_time / 2",
        "one read late",
    ],
)
def test_the_289_time_tolerance_covers_half_a_read(offset_s, decision):
    # TEMPORARY: 2 s for 289 (README.md rule 17). The archive gives no
    # mid-time, and the two other reasonable mid-times are half a read
    # (1.581 s) from the middle of start and end, which archcheck uses. Both
    # must pass; one read (3.2 s) must not. When the MPC defines the reported
    # time for Roman, change this test with the tolerance. The result records
    # the tolerance that was used.
    r = check(at(offset_s), ON_WFI01)
    assert r.decision is decision
    assert r.time_tolerance_s == 2.0


def test_an_empty_answer_rejects():
    # This is why the adapter must never give an empty list in place of an error.
    r = check(MID, ON_WFI01, answer=EMPTY)
    assert (r.decision, r.reason) == (Decision.REJECT, Reason.NO_EXPOSURE)


def test_a_bad_row_gives_unverified_not_reject():
    r = check(
        MID, ON_WFI01, answer=changed(FIRST_ONLY, s_region="CIRCLE ICRS 303.1 -19.9 1")
    )
    assert (r.decision, r.reason) == (Decision.UNVERIFIED, Reason.API_ERROR)


def test_the_cassettes_are_valid_json_with_the_documented_keys():
    for answer in (TWO, HOUR, EMPTY, MIXED):
        assert set(json.loads(json.dumps(answer))) == {
            "messages",
            "search_params",
            "totalResults",
            "info",
            "results",
        }

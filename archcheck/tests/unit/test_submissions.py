"""Reading ADES PSV, ADES XML and MPC 80-column submissions."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import FakeResponse, FakeTransport, cassette, make_client

from archcheck import Checker, Decision, Reason
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter
from archcheck.submissions import read_submission

DATA = Path(__file__).parents[1] / "data" / "submissions"
NOW = datetime(2026, 12, 9, tzinfo=UTC)

# DECam fixture: raw c4d_140428_080931_ori, start 08:07:52.434684, 40 s.
RA, DEC = 227.5251615214173, -27.026013823449265
MID, START = "2014-04-28T08:08:12.434", "2014-04-28T08:07:52.434"


def psv(rows: list[str]) -> str:
    head = "# version=2022\n# observatory\n! mpcCode W84\n"
    cols = "provID|trkID|obsID|mode|stn|prog|obsTime|ra|dec|astCat"
    return head + cols + "\n" + "\n".join(rows) + "\n"


def mpc80(
    desig: str, prog: str, note2: str, mjd_day: str, ra: str, dec: str, stn: str
) -> str:
    line = f"{'':5}{desig:7}{'':1}{prog:1}{note2:1}{mjd_day:17}{ra:12}{dec:12}{'':9}{'':6}{'':6}{stn:3}"
    assert len(line) == 80, len(line)
    return line


# ---------------------------------------------------------------- the MPC samples


@pytest.mark.parametrize("name", ["mpc_goodsubmit.psv", "mpc_goodsubmit.xml"])
def test_mpc_samples_read_the_same(name):
    r = read_submission(DATA / name, submission_id="s")
    assert r.format == ("ades-psv" if name.endswith("psv") else "ades-xml")
    assert r.skipped == []
    obs = sorted(
        (o for t in r.tracklets for o in t.observations), key=lambda o: o.dec_deg
    )
    assert [(t.obscode, len(t.observations)) for t in r.tracklets] == [("F51", 1)] * 4
    assert [(o.ra_deg, o.dec_deg) for o in obs] == [
        (0.1, -30.0),
        (0.1, 30.0),
        (0.1, 30.0),  # written "+0.1|+30.0" in the PSV
        (0.0, 90.0),
    ]
    assert obs[0].time_utc == "2016-08-29T12:32:34.000"


# ---------------------------------------------------------------- PSV details


def test_psv_ids_program_and_trkid_are_kept():
    text = psv(
        [
            f"K14H00A|t1|o1|CCD|W84|1|{MID}Z|{RA}|{DEC}|Gaia3",
            f"K14H00A|t1|o2|CCD|W84|1|2014-04-28T09:08:12Z|{RA}|{DEC}|Gaia3",
        ]
    )
    (t,) = read_submission(text).tracklets
    assert (t.tracklet_id, t.obscode) == ("t1", "W84")
    assert [o.obs_id for o in t.observations] == ["o1", "o2"]
    assert {o.program_code for o in t.observations} == {"1"}


def test_psv_without_trkid_splits_on_gaps():
    rows = [
        f"K14H00A|||CCD|W84||{t}Z|{RA}|{DEC}|Gaia3"
        for t in ("2014-04-28T08:00:00", "2014-04-28T09:00:00", "2014-04-29T08:00:00")
    ]
    r = read_submission(psv(rows), submission_id="s")
    assert [len(t.observations) for t in r.tracklets] == [2, 1]
    assert r.tracklets[0].observations[0].obs_id == "s:line 5"


def test_psv_offset_row_is_skipped_with_reason():
    text = (
        "# version=2022\nprovID|stn|obsTime|ra|dec|deltaRA|deltaDec\n"
        f"K14H00A|W84|{MID}Z|||1.0|2.0\n"
    )
    r = read_submission(text)
    assert r.tracklets == [] and r.skipped == [
        ("line 3", "offset observation (deltaRA/deltaDec)")
    ]


def test_psv_row_with_wrong_field_count_raises():
    with pytest.raises(ValueError, match="line 5"):
        read_submission(psv([f"K14H00A|t1|o1|CCD|W84|1|{MID}Z|{RA}"]))


# ---------------------------------------------------------------- XML details


def test_xml_non_optical_record_is_skipped():
    text = (
        '<ades version="2022"><obsBlock><obsData>'
        "<radar><permID>1</permID></radar>"
        f"<optical><provID>K14H00A</provID><stn>W84</stn><obsTime>{MID}Z</obsTime>"
        f"<ra>{RA}</ra><dec>{DEC}</dec><prog>1</prog></optical>"
        "</obsData></obsBlock></ades>"
    )
    r = read_submission(text)
    assert r.skipped == [("record 1", "<radar> record, not optical")]
    assert r.n_observations == 1 and r.tracklets[0].observations[0].program_code == "1"


def test_xml_with_doctype_is_refused():
    with pytest.raises(ValueError, match="DOCTYPE"):
        read_submission('<!DOCTYPE ades [<!ENTITY x "y">]><ades version="2022"/>')


# ---------------------------------------------------------------- MPC 80-column


def test_mpc80_reads_time_position_station_and_program():
    line = mpc80(
        "K14H00A", "1", "C", "2014 04 28.339030", "15 10 06.039", "-27 01 33.65", "W84"
    )
    r = read_submission(line + "\n")
    assert r.format == "mpc80"
    (o,) = r.tracklets[0].observations
    assert (o.obscode, o.program_code) == ("W84", "1")
    assert o.time_utc.startswith(
        "2014-04-28T08:08:12.19"
    )  # 0.339030 d, 1e-6 d precision
    assert o.ra_deg == pytest.approx(RA, abs=1e-5)
    assert o.dec_deg == pytest.approx(DEC, abs=1e-5)


def test_mpc80_second_lines_are_skipped_with_reason():
    first = mpc80(
        "K14H00A", " ", "S", "2014 04 28.339030", "15 10 06.039", "-27 01 33.65", "C51"
    )
    second = mpc80("K14H00A", " ", "s", "2014 04 28.339030", "", "", "C51")
    r = read_submission(first + "\n" + second + "\n")
    assert r.n_observations == 1
    assert r.skipped == [("line 2", "second line of a satellite observation")]


def test_mpc80_bad_date_raises():
    line = mpc80("K14H00A", " ", "C", "2014 04", "15 10 06.039", "-27 01 33.65", "W84")
    with pytest.raises(ValueError, match="line 1"):
        read_submission(line)


# ---------------------------------------------------------------- end to end


def test_psv_submission_checked_against_recorded_noirlab_answer():
    text = psv(
        [
            f"K14H00A|t1|mid|CCD|W84||{MID}Z|{RA}|{DEC}|Gaia3",
            f"K14H00A|t2|start|CCD|W84||{START}Z|{RA}|{DEC}|Gaia3",
            f"K14H00A|t3|off|CCD|W84||{MID}Z|{RA + 5}|{DEC}|Gaia3",
        ]
    )
    body = cassette("noirlab_archive", "find_fixture_exposure")
    t = FakeTransport([FakeResponse(200, body)], repeat_last=True)
    c = Checker(
        adapters={"noirlab_archive": NoirlabArchiveAdapter(http=make_client(t))}
    )
    batch = c.check_batch(read_submission(text).tracklets, now=NOW)
    got = {
        o.obs_id: (o.decision, o.reason)
        for t in batch.tracklets
        for o in t.observations
    }
    assert got == {
        "mid": (Decision.PASS, Reason.MID_MATCH),
        "start": (Decision.REJECT, Reason.START_TIME),
        "off": (Decision.REJECT, Reason.NO_EXPOSURE),
    }


def test_cli_prints_one_line_per_observation(tmp_path, monkeypatch, capsys):
    import archcheck.__main__ as cli

    path = tmp_path / "sub.psv"
    path.write_text(psv([f"K14H00A|t1|mid|CCD|W84||{MID}Z|{RA}|{DEC}|Gaia3"]))
    body = cassette("noirlab_archive", "find_fixture_exposure")
    t = FakeTransport([FakeResponse(200, body)], repeat_last=True)
    adapters = {"noirlab_archive": NoirlabArchiveAdapter(http=make_client(t))}
    monkeypatch.setattr(cli, "Checker", lambda: Checker(adapters=adapters))
    assert cli.main([str(path)]) == 0
    out = capsys.readouterr().out
    assert "mid: PASS MID_MATCH by noirlab_archive [c4d_140428_080931_ori]" in out


def test_mpc80_low_precision_position_is_read():
    # RA "hh mm.mm" and Dec "dd mm.m" are valid at low precision.
    line = mpc80("K14H00A", " ", "C", "2014 04 28.33903", "15 10.10", "-27 01.6", "W84")
    (o,) = read_submission(line + "\n").tracklets[0].observations
    assert o.ra_deg == pytest.approx(15 * (15 + 10.10 / 60))
    assert o.dec_deg == pytest.approx(-(27 + 1.6 / 60))


def test_psv_bad_ra_names_the_line():
    with pytest.raises(ValueError, match="line 5: unreadable ra or dec"):
        read_submission(psv([f"K14H00A|t1|o1|CCD|W84|1|{MID}Z|15h10m|{DEC}|Gaia3"]))


def test_psv_bad_time_names_the_line():
    with pytest.raises(ValueError, match="line 5: unreadable time"):
        read_submission(psv([f"K14H00A|t1|o1|CCD|W84|1|yesterday|{RA}|{DEC}|Gaia3"]))


def test_cli_received_offset_is_converted_to_utc():
    import archcheck.__main__ as cli

    assert cli._utc("2026-01-01T00:00+05:00") == datetime(2025, 12, 31, 19, tzinfo=UTC)
    assert cli._utc("2026-01-01T00:00") == datetime(2026, 1, 1, tzinfo=UTC)


def test_cli_help_has_a_description(capsys):
    import archcheck.__main__ as cli

    with pytest.raises(SystemExit):
        cli.main(["--help"])
    assert "Check a submission file from the command line." in capsys.readouterr().out

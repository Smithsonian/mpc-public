"""Reading ADES PSV and ADES XML submissions."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import FakeResponse, FakeTransport, all_active, cassette, make_client

from archcheck import Checker, Decision, Reason
from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter
from archcheck.submissions import parse_submission, read_submission

DATA = Path(__file__).parents[1] / "data" / "submissions"
NOW = datetime(2026, 12, 9, tzinfo=UTC)

# DECam fixture: raw c4d_140428_080931_ori, start 08:07:52.434684, 40 s.
RA, DEC = 227.5251615214173, -27.026013823449265
MID, START = "2014-04-28T08:08:12.434", "2014-04-28T08:07:52.434"


def psv(rows: list[str]) -> str:
    head = "# version=2022\n# observatory\n! mpcCode W84\n"
    cols = "provID|trkID|obsID|mode|stn|prog|obsTime|ra|dec|astCat"
    return head + cols + "\n" + "\n".join(rows) + "\n"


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
    assert obs[0].mjd_utc == pytest.approx(57629.52261574, abs=1e-8)  # 12:32:34


# ---------------------------------------------------------------- PSV details


def test_psv_ids_program_and_trkid_are_kept():
    text = psv(
        [
            f"K14H00A|t1|o1|CCD|W84|1|{MID}Z|{RA}|{DEC}|Gaia3",
            f"K14H00A|t1|o2|CCD|W84|1|2014-04-28T09:08:12Z|{RA}|{DEC}|Gaia3",
        ]
    )
    (t,) = parse_submission(text).tracklets
    assert (t.tracklet_id, t.obscode) == ("t1", "W84")
    assert [o.obs_id for o in t.observations] == ["o1", "o2"]
    assert {o.program_code for o in t.observations} == {"1"}


def test_psv_without_trkid_splits_on_gaps():
    rows = [
        f"K14H00A|||CCD|W84||{t}Z|{RA}|{DEC}|Gaia3"
        for t in ("2014-04-28T08:00:00", "2014-04-28T09:00:00", "2014-04-29T08:00:00")
    ]
    r = parse_submission(psv(rows), submission_id="s")
    assert [len(t.observations) for t in r.tracklets] == [2, 1]
    assert r.tracklets[0].observations[0].obs_id == "s:5"


def test_psv_offset_row_is_skipped_with_reason():
    text = (
        "# version=2022\nprovID|stn|obsTime|ra|dec|deltaRA|deltaDec\n"
        f"K14H00A|W84|{MID}Z|||1.0|2.0\n"
    )
    r = parse_submission(text)
    assert r.tracklets == [] and r.skipped == [
        ("line 3", "offset observation (deltaRA/deltaDec)")
    ]


def test_psv_row_with_wrong_field_count_raises():
    with pytest.raises(ValueError, match="line 5"):
        parse_submission(psv([f"K14H00A|t1|o1|CCD|W84|1|{MID}Z|{RA}"]))


# ---------------------------------------------------------------- XML details


def test_xml_non_optical_record_is_skipped():
    text = (
        '<ades version="2022"><obsBlock><obsData>'
        "<radar><permID>1</permID></radar>"
        f"<optical><provID>K14H00A</provID><stn>W84</stn><obsTime>{MID}Z</obsTime>"
        f"<ra>{RA}</ra><dec>{DEC}</dec><prog>1</prog></optical>"
        "</obsData></obsBlock></ades>"
    )
    r = parse_submission(text)
    assert r.skipped == [("record 1", "<radar> record, not optical")]
    assert r.n_observations == 1 and r.tracklets[0].observations[0].program_code == "1"


def test_xml_with_doctype_is_refused():
    with pytest.raises(ValueError, match="DOCTYPE"):
        parse_submission('<!DOCTYPE ades [<!ENTITY x "y">]><ades version="2022"/>')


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
        registry=all_active("W84"),
        adapters={"noirlab_archive": NoirlabArchiveAdapter(http=make_client(t))},
    )
    batch = c.check_batch(parse_submission(text).tracklets, now=NOW)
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
    monkeypatch.setattr(
        cli, "Checker", lambda: Checker(registry=all_active("W84"), adapters=adapters)
    )
    assert cli.main([str(path)]) == 0
    out = capsys.readouterr().out
    assert "mid: PASS MID_MATCH by noirlab_archive [c4d_140428_080931_ori]" in out


def test_psv_bad_ra_names_the_line():
    with pytest.raises(ValueError, match="line 5: unreadable ra or dec"):
        parse_submission(psv([f"K14H00A|t1|o1|CCD|W84|1|{MID}Z|15h10m|{DEC}|Gaia3"]))


def test_psv_bad_time_names_the_line():
    with pytest.raises(ValueError, match="line 5: obsTime 'yesterday'"):
        parse_submission(psv([f"K14H00A|t1|o1|CCD|W84|1|yesterday|{RA}|{DEC}|Gaia3"]))


def test_psv_time_that_does_not_exist_names_the_line():
    row = f"K14H00A|t1|o1|CCD|W84|1|2014-04-28T09:58:99Z|{RA}|{DEC}|Gaia3"
    with pytest.raises(ValueError, match="line 5: unreadable time"):
        parse_submission(psv([row]))


def test_cli_help_has_a_description(capsys):
    import archcheck.__main__ as cli

    with pytest.raises(SystemExit):
        cli.main(["--help"])
    assert "Check a submission file from the command line." in capsys.readouterr().out


# ---------------------------------------------------------------- bad input is refused


def test_80_column_text_is_refused_not_read_as_psv():
    # "|" is a real program code; in column 14 it used to make the line look like PSV.
    line = "     K15A00A |C2015 01 01.12345 10 00 00.00 +10 00 00.0          20.0 G      568"
    with pytest.raises(ValueError, match="not ADES PSV or XML"):
        parse_submission(line + "\n")


def test_80_column_file_with_header_lines_is_refused():
    with pytest.raises(ValueError, match="not ADES"):
        parse_submission("COD 568\nCON A. Person\n----- end -----\n")


@pytest.mark.parametrize(
    "bad", ["2014-04-28", "2014-04-28T08:08", "2014-04-28 08:08:12"]
)
def test_obs_time_must_be_a_full_date_and_time(bad):
    with pytest.raises(ValueError, match=r"line 5: obsTime .* full date and time"):
        parse_submission(psv([f"K14H00A|t1|o1|CCD|W84|1|{bad}|{RA}|{DEC}|Gaia3"]))


@pytest.mark.parametrize(
    ("ra", "dec"), [(587.5, 0.0), (360.0, 0.0), (-1.0, 0.0), (10.0, 91.0)]
)
def test_position_out_of_range_is_refused(ra, dec):
    with pytest.raises(ValueError, match=r"line 5: ra .* out of range"):
        parse_submission(psv([f"K14H00A|t1|o1|CCD|W84|1|{MID}Z|{ra}|{dec}|Gaia3"]))


def test_header_without_dec_is_refused():
    text = (
        "# version=2022\nprovID|stn|obsTime|ra|decl\n"
        + f"K14H00A|W84|{MID}Z|{RA}|{DEC}\n"
    )
    with pytest.raises(ValueError, match=r"line 2: .*lacks ra and dec"):
        parse_submission(text)


def test_optical_row_without_position_is_refused():
    with pytest.raises(ValueError, match="line 5: no ra"):
        parse_submission(psv([f"K14H00A|t1|o1|CCD|W84|1|{MID}Z||{DEC}|Gaia3"]))


def test_repeated_obs_id_is_refused():
    rows = [
        f"K14H00A|t1|o1|CCD|W84|1|{MID}Z|{RA}|{DEC}|Gaia3",
        f"K14H00A|t1|o1|CCD|W84|1|{START}Z|{RA}|{DEC}|Gaia3",
    ]
    with pytest.raises(
        ValueError, match="line 6: observation id 'o1' is already used at line 5"
    ):
        parse_submission(psv(rows))


def test_occultation_and_radar_are_skipped_with_reason():
    text = (
        "# version=2022\nprovID|mode|stn|obsTime|ra|dec\n"
        f"K14H00A|OCC|W84|{MID}Z|{RA}|{DEC}\n"
        "# radar\npermID|trx|rcv|obsTime|delay\n"
        f"433|-14|-14|{MID}Z|12.5\n"
    )
    r = parse_submission(text)
    assert r.tracklets == []
    assert r.skipped == [
        ("line 3", "occultation observation"),
        ("line 6", "radar observation"),
    ]


# ---------------------------------------------------------------- files and grouping


def test_byte_order_mark_is_allowed(tmp_path):
    for name in ("mpc_goodsubmit.psv", "mpc_goodsubmit.xml"):
        path = tmp_path / name
        path.write_bytes(b"\xef\xbb\xbf" + (DATA / name).read_bytes())
        assert read_submission(path).n_observations == 4
        assert read_submission(str(path)).n_observations == 4  # a str is a path


def test_trksub_tracklets_of_one_object_stay_apart():
    text = (
        "# version=2022\nprovID|trkSub|stn|obsTime|ra|dec\n"
        "2015 AB|t1|W84|2015-01-01T01:00:00Z|10.0|5.0\n"
        "2015 AB|t1|W84|2015-01-01T01:10:00Z|10.1|5.0\n"
        "2015 AB|t2|W84|2015-01-01T01:20:00Z|10.2|5.0\n"
    )
    r = parse_submission(text)
    assert [(t.tracklet_id, len(t.observations)) for t in r.tracklets] == [
        ("W84:t1", 2),
        ("W84:t2", 1),
    ]


def test_default_obs_ids_have_no_spaces():
    r = parse_submission(psv([f"K14H00A|||CCD|W84||{MID}Z|{RA}|{DEC}|Gaia3"]))
    assert r.tracklets[0].observations[0].obs_id == "sub:5"


def test_cli_reports_an_unreadable_file_without_a_traceback(tmp_path, capsys):
    import archcheck.__main__ as cli

    path = tmp_path / "sub.txt"
    path.write_text("COD 568\n")
    assert cli.main([str(path)]) == 2
    assert cli.main([str(tmp_path / "missing.psv")]) == 2
    err = capsys.readouterr().err
    assert err.count("error: ") == 2 and "Traceback" not in err


def test_default_id_that_clashes_with_a_given_obs_id_is_refused():
    rows = [
        f"K14H00A|t1||CCD|W84|1|{MID}Z|{RA}|{DEC}|Gaia3",
        f"K14H00A|t1|sub:5|CCD|W84|1|{START}Z|{RA}|{DEC}|Gaia3",
    ]
    with pytest.raises(ValueError, match="line 6: observation id 'sub:5'"):
        parse_submission(psv(rows))


def test_tracklet_ids_are_unique_when_a_trksub_has_several_objects():
    # The MPC sample has four objects under trkSub "aa".
    r = read_submission(DATA / "mpc_goodsubmit.psv")
    ids = [t.tracklet_id for t in r.tracklets]
    assert len(set(ids)) == len(ids) == 4
    assert ids[0] == "F51:aa:1234456:-"


def test_one_object_per_trksub_keeps_the_short_id():
    rows = [f"K14H00A|t1|o1|CCD|W84|1|{MID}Z|{RA}|{DEC}|Gaia3"]
    assert parse_submission(psv(rows)).tracklets[0].tracklet_id == "t1"


def test_bad_xml_is_a_value_error():
    with pytest.raises(ValueError, match="not valid ADES XML"):
        parse_submission('<ades version="2022"><obsBlock><obsData><optical>')


def test_xml_after_a_blank_line_is_read():
    text = '\n  <?xml version="1.0"?>' + xml_doc(xml_optical(permID="433"))
    assert parse_submission(text).n_observations == 1


def test_byte_order_mark_in_text_is_removed():
    text = "\ufeff" + (DATA / "mpc_goodsubmit.psv").read_text()
    assert parse_submission(text).n_observations == 4


def test_cli_reports_bad_xml_without_a_traceback(tmp_path, capsys):
    import archcheck.__main__ as cli

    path = tmp_path / "sub.xml"
    path.write_text('<ades version="2022"><obsData><optical>')
    assert cli.main([str(path)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: not valid ADES XML") and "Traceback" not in err


# ---------------------------------------------------------------- review of #120 by PerezHz


def xml_optical(**fields: str) -> str:
    body = {"stn": "W84", "obsTime": f"{MID}Z", "ra": str(RA), "dec": str(DEC)}
    body.update(fields)
    return (
        "<optical>" + "".join(f"<{k}>{v}</{k}>" for k, v in body.items()) + "</optical>"
    )


def xml_doc(*records: str) -> str:
    return (
        '<ades version="2022"><obsBlock><obsData>'
        + "".join(records)
        + "</obsData></obsBlock></ades>"
    )


def test_art_sat_identifies_the_object():
    rows = (
        "# version=2022\nartSat|stn|obsTime|ra|dec\n"
        f"1998-067A|W84|{MID}Z|{RA}|{DEC}\n"
        f"1998-067B|W84|{START}Z|{RA}|{DEC}\n"
    )
    r = parse_submission(rows)
    assert len(r.tracklets) == 2


def test_record_without_object_or_tracklet_id_is_refused():
    text = f"# version=2022\nstn|obsTime|ra|dec\nW84|{MID}Z|{RA}|{DEC}\n"
    with pytest.raises(ValueError, match="line 3: no object"):
        parse_submission(text)


def test_trksub_alone_is_enough():
    text = f"# version=2022\ntrkSub|stn|obsTime|ra|dec\nx1|W84|{MID}Z|{RA}|{DEC}\n"
    assert parse_submission(text).tracklets[0].tracklet_id == "W84:x1"


def test_repeated_psv_field_is_refused():
    text = (
        "# version=2022\npermID|stn|obsTime|ra|ra|dec\n"
        f"433|W84|{MID}Z|{RA}|{RA + 5}|{DEC}\n"
    )
    with pytest.raises(ValueError, match=r"line 2: field named twice.*'ra'"):
        parse_submission(text)


def test_repeated_xml_field_is_refused():
    rec = xml_optical(permID="433").replace(
        "</optical>", f"<ra>{RA + 5}</ra></optical>"
    )
    with pytest.raises(ValueError, match=r"record 1: field named twice.*'ra'"):
        parse_submission(xml_doc(rec))


def test_unknown_xml_record_type_is_refused():
    rec = xml_optical(permID="433").replace("optical>", "optcial>")
    with pytest.raises(ValueError, match="record 1: unknown record type <optcial>"):
        parse_submission(xml_doc(rec))


@pytest.mark.parametrize(
    ("cols", "values", "reason"),
    [
        ("deltaRA|deltaDec", "1.0|2.0", "offset observation (deltaRA/deltaDec)"),
        ("dist|pa", "1.0|45.0", "offset observation (dist/pa)"),
    ],
)
def test_both_offset_forms_are_skipped_in_psv(cols, values, reason):
    text = f"# version=2022\npermID|stn|obsTime|{cols}\n433|W84|{MID}Z|{values}\n"
    r = parse_submission(text)
    assert r.tracklets == [] and r.skipped == [("line 3", reason)]


@pytest.mark.parametrize("values", ["1.0|", "|2.0"])
def test_offset_with_one_component_is_refused(values):
    text = f"# version=2022\npermID|stn|obsTime|ra|dec|deltaRA|deltaDec\n433|W84|{MID}Z|||{values}\n"
    with pytest.raises(ValueError, match="line 3: no ra"):
        parse_submission(text)


@pytest.mark.parametrize(
    "text",
    [
        "permID|stn|obsTime|ra|dec\n",
        '<ades version="2022"><obsBlock><obsDta>'
        + xml_optical(permID="433")
        + "</obsDta></obsBlock></ades>",
    ],
)
def test_file_with_no_records_is_refused(text):
    with pytest.raises(ValueError, match="no observation records"):
        parse_submission(text)


def test_file_with_only_skipped_records_is_read():
    text = f"# version=2022\npermID|mode|stn|obsTime|ra|dec\n433|OCC|W84|{MID}Z|{RA}|{DEC}\n"
    r = parse_submission(text)
    assert r.tracklets == [] and len(r.skipped) == 1


def test_psv_and_xml_give_the_same_result():
    rows = [
        # (object field, value, trkSub, obsSubID, time, ra offset)
        ("permID", "433", "", "a", MID, 0.0),
        ("permID", "433", "", "b", START, 0.001),
        ("provID", "2014 HA1", "", "c", MID, 0.002),
        ("artSat", "1998-067A", "", "d", MID, 0.003),
        ("", "", "t9", "e", MID, 0.004),
    ]
    cols = [
        "permID",
        "provID",
        "artSat",
        "trkSub",
        "obsSubID",
        "stn",
        "obsTime",
        "ra",
        "dec",
        "deltaRA",
        "deltaDec",
    ]
    psv_lines = ["# version=2022", "|".join(cols)]
    xml_records = []
    for field, value, trk, sub, time, dra in rows:
        f = {c: "" for c in cols}
        if field:
            f[field] = value
        f.update(
            trkSub=trk,
            obsSubID=sub,
            stn="W84",
            obsTime=f"{time}Z",
            ra=str(RA + dra),
            dec=str(DEC),
        )
        psv_lines.append("|".join(f[c] for c in cols))
        xml_records.append(
            "<optical>"
            + "".join(f"<{k}>{v}</{k}>" for k, v in f.items() if v)
            + "</optical>"
        )
    # An offset record: skipped by both readers.
    psv_lines.append(f"433|||||W84|{MID}Z|||1.0|2.0")
    xml_records.append(
        f"<optical><permID>433</permID><stn>W84</stn><obsTime>{MID}Z</obsTime>"
        "<deltaRA>1.0</deltaRA><deltaDec>2.0</deltaDec></optical>"
    )
    psv_text = "\n".join(psv_lines) + "\n"
    xml_text = xml_doc(*xml_records)

    def summary(r):
        return sorted(
            (t.tracklet_id, o.obs_sub_id, round(o.mjd_utc, 9), o.ra_deg, o.dec_deg)
            for t in r.tracklets
            for o in t.observations
        )

    a, b = parse_submission(psv_text), parse_submission(xml_text)
    assert summary(a) == summary(b)
    assert len(a.tracklets) == 4  # 433 (2 observations), 2014 HA1, the satellite, t9
    assert [reason for _, reason in a.skipped] == [reason for _, reason in b.skipped]
    assert [reason for _, reason in a.skipped] == [
        "offset observation (deltaRA/deltaDec)"
    ]


def test_obs_sub_id_stays_with_its_observation_after_sorting():
    # Written out of time order, without trkSub, so the gap rule sorts them.
    text = (
        "# version=2022\npermID|obsSubID|stn|obsTime|ra|dec\n"
        f"433|late|W84|2014-04-28T09:00:00Z|{RA + 0.1}|{DEC}\n"
        f"433|early|W84|2014-04-28T08:00:00Z|{RA}|{DEC}\n"
    )
    (t,) = parse_submission(text).tracklets
    got = [(o.obs_sub_id, o.ra_deg) for o in t.observations]
    assert got == [("early", pytest.approx(RA)), ("late", pytest.approx(RA + 0.1))]

"""Tracklet grouping: the Python readers must group observations exactly as
the C command-line tool does.

Rule (digest2.c main loop, d2ades.c parse_nodes): read the file in order;
each run of *consecutive* valid observations with the same key is one
tracklet.  A tracklet ends when the key changes or when a record cannot be
used.  A key that reappears later starts a new tracklet.

In the ``parse_*`` dicts, repeat runs are keyed ``"<key>#2"``, ``"<key>#3"``...
``classify_file`` reports the plain designation for every run, as C does.
"""

import subprocess
from pathlib import Path

import pytest

from digest2 import Digest2
from digest2.observation import (
    DESIG_MAX,
    _runs_to_dict,
    parse_ades_psv,
    parse_ades_xml,
    parse_mpc80_file,
    read_ades_psv_tracklets,
    read_ades_xml_tracklets,
    read_mpc80_tracklets,
)

# ---------------------------------------------------------------------------
# Fixture data
# ---------------------------------------------------------------------------

A1 = "     K16S99K 1C2022 12 25.38496508 32 36.283+17 10 35.94         21.98GV     G96"
A2 = "     K16S99K 1C2022 12 25.39527308 32 35.635+17 10 37.27         21.72GV     G96"
A3 = "     K16S99K 1C2022 12 25.40040208 32 35.473+17 10 37.38         21.31GV     G96"
B1 = "     K16S99L 1C2022 12 25.38496508 33 36.283+17 10 35.94         21.98GV     G96"
B2 = "     K16S99L 1C2022 12 25.39527308 33 35.635+17 10 37.27         21.72GV     G96"
# Same designation as A, but note2 'X' is not a valid observation type.
BAD = "     K16S99K 1X2022 12 25.39527308 32 35.635+17 10 37.27         21.72GV     G96"
# Satellite observation + second line with a mismatched obscode (rejected).
S1 = "     K16S99K 1S2022 12 25.38496508 32 36.283+17 10 35.94         21.98GV     C51"
S1_BADPOS = "     K16S99K 1s2022 12 25.38496508 1 - 6000.0000 + 1000.0000 + 1000.0000         G96"

A = "     K16S99K"
B = "     K16S99L"


def _sat_second_line(desig, xyz_km, obscode="C51", date="2022 12 25.38496"):
    """A well-formed note2 's' line (geocentric position in km)."""
    line = [" "] * 80

    def put(col, text):  # 1-based column, as in the MPC format description
        line[col - 1:col - 1 + len(text)] = text

    put(1, desig.rjust(12))
    put(15, "s")
    put(16, date)
    put(33, "1")
    for col, value in zip((35, 47, 59), xyz_km):
        put(col, f"{value:+11.4f}")
    put(78, obscode)
    return "".join(line)


# Satellite (note2 'S') observations of K16S99K from C51.
SAT = [
    "     K16S99K 1S2022 12 25.38496508 32 36.283+17 10 35.94         21.98GV     C51",
    "     K16S99K 1S2022 12 25.39527308 32 35.635+17 10 37.27         21.72GV     C51",
    "     K16S99K 1S2022 12 25.40040208 32 35.473+17 10 37.38         21.31GV     C51",
]
SAT_POS = (5634.1234, 2345.6789, 1234.5678)
SAT_S = _sat_second_line("K16S99K", SAT_POS)
# Second line for a DIFFERENT object at the same station.
OTHER_S = _sat_second_line("K16S99L", (-4000.0, 5000.0, -1000.0))


def _write(tmp_path, name, lines):
    p = tmp_path / name
    p.write_text("\n".join(lines) + "\n")
    return str(p)


def _optical(trksub=None, provid=None, permid=None,
             time="2022-12-25T09:14:20.991Z", ra="128.151180", dec="17.176650",
             stn="G96"):
    ids = "".join(
        f"<{tag}>{val}</{tag}>"
        for tag, val in (("permID", permid), ("provID", provid), ("trkSub", trksub))
        if val is not None
    )
    return (
        f"<optical>{ids}<mode>CCD</mode><stn>{stn}</stn><obsTime>{time}</obsTime>"
        f"<ra>{ra}</ra><dec>{dec}</dec><rmsRA>0.3</rmsRA><rmsDec>0.3</rmsDec>"
        f"<mag>21.8</mag><band>G</band></optical>"
    )


T_EARLY = dict(time="2022-12-25T09:14:20.991Z", ra="128.151180", dec="17.176650")
T_MID = dict(time="2022-12-25T09:29:11.606Z", ra="128.148480", dec="17.177020")
T_LATE = dict(time="2022-12-25T09:36:34.740Z", ra="128.147800", dec="17.177050")


def _write_xml(tmp_path, name, opticals):
    p = tmp_path / name
    p.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<ades version="2017">\n'
                 + "\n".join(opticals) + "\n</ades>\n")
    return str(p)


PSV_HEADER = "permID|provID|trkSub|mode|stn|obsTime|ra|dec|rmsRA|rmsDec|mag|band"


def _psv_row(trksub, time, ra="313.91113", dec="1.52319"):
    return f"None|None|{trksub}|CCD|D29|{time}|{ra}|{dec}|None|None|20.5|R"


def _shape(runs):
    """[(desig, n_obs), ...] for a list of runs."""
    return [(d, len(obs)) for d, obs in runs]


# ---------------------------------------------------------------------------
# MPC 80-column
# ---------------------------------------------------------------------------

class TestMpc80Grouping:

    def test_repeated_designation_is_separate_tracklet(self, tmp_path):
        f = _write(tmp_path, "t.obs", [A1, A2, B1, B2, A2, A3])
        assert _shape(read_mpc80_tracklets(f)) == [(A, 2), (B, 2), (A, 2)]
        d = parse_mpc80_file(f)
        assert list(d) == [A, B, A + "#2"]
        assert d[A + "#2"][1].mjd > d[A][1].mjd

    def test_three_runs_numbered_in_file_order(self, tmp_path):
        f = _write(tmp_path, "t.obs", [A1, A2, B1, B2, A1, A2, B1, B2, A2, A3])
        assert list(parse_mpc80_file(f)) == [A, B, A + "#2", B + "#2", A + "#3"]

    def test_no_repeats_dict_unchanged(self, tmp_path):
        f = _write(tmp_path, "t.obs", [A1, A2, A3, B1, B2])
        d = parse_mpc80_file(f)
        assert list(d) == [A, B]
        assert [len(v) for v in d.values()] == [3, 2]

    @pytest.mark.parametrize("breaker", [BAD, "", "a short line"],
                             ids=["invalid-line", "blank-line", "short-line"])
    def test_unusable_line_ends_tracklet(self, tmp_path, breaker):
        f = _write(tmp_path, "t.obs", [A1, A2, breaker, A2, A3])
        assert _shape(read_mpc80_tracklets(f)) == [(A, 2), (A, 2)]

    def test_rejected_second_line_ends_tracklet(self, tmp_path):
        # The 's' line's obscode (G96) does not match the S line's (C51),
        # so it is rejected and, as in C, the tracklet ends there.
        f = _write(tmp_path, "t.obs", [A1, S1, S1_BADPOS, A2, A3])
        assert _shape(read_mpc80_tracklets(f)) == [(A, 2), (A, 2)]

    def test_second_line_for_other_designation_ends_tracklet(self, tmp_path):
        # The 's' line belongs to K16S99L, same station: it must not set the
        # observer position of the preceding K16S99K observation.
        f = _write(tmp_path, "t.obs", [SAT[0], OTHER_S, SAT[1], SAT_S])
        runs = read_mpc80_tracklets(f)
        assert _shape(runs) == [(A, 1), (A, 1)]
        first = runs[0][1][0]
        assert not first.spacebased
        assert first.earth_obs == [0.0, 0.0, 0.0]
        assert runs[1][1][0].spacebased

    def test_second_line_for_same_designation_is_applied(self, tmp_path):
        f = _write(tmp_path, "t.obs", [SAT[0], SAT_S, SAT[1], SAT_S])
        runs = read_mpc80_tracklets(f)
        assert _shape(runs) == [(A, 2)]
        assert all(o.spacebased for o in runs[0][1])

    def test_second_line_with_no_open_tracklet_is_ignored(self, tmp_path):
        f = _write(tmp_path, "t.obs", [S1_BADPOS, A1, A2])
        assert _shape(read_mpc80_tracklets(f)) == [(A, 2)]


# ---------------------------------------------------------------------------
# ADES XML
# ---------------------------------------------------------------------------

class TestAdesXmlGrouping:

    def test_repeated_trksub_is_separate_tracklet(self, tmp_path):
        f = _write_xml(tmp_path, "t.xml", [
            _optical("T1", **T_EARLY), _optical("T1", **T_MID),
            _optical("T2", **T_EARLY), _optical("T2", **T_MID),
            _optical("T1", **T_MID), _optical("T1", **T_LATE),
        ])
        assert _shape(read_ades_xml_tracklets(f)) == [("T1", 2), ("T2", 2), ("T1", 2)]
        assert list(parse_ades_xml(f)) == ["T1", "T2", "T1#2"]

    def test_trksub_takes_precedence_over_provid(self, tmp_path):
        # Same provID throughout, but trkSub changes: two tracklets.
        f = _write_xml(tmp_path, "t.xml", [
            _optical("T1", provid="2016 SK99", **T_EARLY),
            _optical("T1", provid="2016 SK99", **T_MID),
            _optical("T2", provid="2016 SK99", **T_MID),
            _optical("T2", provid="2016 SK99", **T_LATE),
        ])
        assert _shape(read_ades_xml_tracklets(f)) == [("T1", 2), ("T2", 2)]

    def test_falls_back_to_provid_then_permid(self, tmp_path):
        f = _write_xml(tmp_path, "t.xml", [
            _optical(provid="2016 SK99", **T_EARLY),
            _optical(provid="2016 SK99", **T_MID),
            _optical(permid="433", **T_MID),
            _optical(permid="433", **T_LATE),
        ])
        assert _shape(read_ades_xml_tracklets(f)) == [("2016 SK99", 2), ("433", 2)]

    def test_fallback_key_longer_than_12_characters(self, tmp_path):
        f = _write_xml(tmp_path, "t.xml", [
            _optical(provid="C/2023 A123-B", **T_EARLY),
            _optical(provid="C/2023 A123-B", **T_MID),
        ])
        assert _shape(read_ades_xml_tracklets(f)) == [("C/2023 A123-B", 2)]

    def test_key_longer_than_desig_max_is_truncated(self, tmp_path):
        long_key = "X" * (DESIG_MAX + 7)
        f = _write_xml(tmp_path, "t.xml", [
            _optical(provid=long_key, **T_EARLY),
            _optical(provid=long_key, **T_MID),
        ])
        assert _shape(read_ades_xml_tracklets(f)) == [("X" * DESIG_MAX, 2)]

    def test_record_without_any_key_ends_tracklet(self, tmp_path):
        f = _write_xml(tmp_path, "t.xml", [
            _optical("T1", **T_EARLY), _optical("T1", **T_MID),
            _optical(**T_MID),
            _optical("T1", **T_MID), _optical("T1", **T_LATE),
        ])
        assert _shape(read_ades_xml_tracklets(f)) == [("T1", 2), ("T1", 2)]

    def test_unparseable_record_ends_tracklet(self, tmp_path):
        # Which records count as unparseable is not identical in C and Python
        # (e.g. C reads a non-numeric RA as 0); this tests only that a record
        # the Python parser rejects ends the tracklet.
        f = _write_xml(tmp_path, "t.xml", [
            _optical("T1", **T_EARLY), _optical("T1", **T_MID),
            _optical("T1", ra="not-a-number", time=T_MID["time"], dec=T_MID["dec"]),
            _optical("T1", **T_MID), _optical("T1", **T_LATE),
        ])
        assert _shape(read_ades_xml_tracklets(f)) == [("T1", 2), ("T1", 2)]


# ---------------------------------------------------------------------------
# ADES PSV
# ---------------------------------------------------------------------------

class TestAdesPsvGrouping:

    def test_repeated_trksub_is_separate_tracklet_each_sorted(self, tmp_path):
        f = _write(tmp_path, "t.psv", [
            PSV_HEADER,
            _psv_row("T1", "2022-07-26T17:22:00.077Z"),
            _psv_row("T1", "2022-07-26T16:41:16.426Z"),
            _psv_row("T2", "2022-07-26T16:41:16.426Z"),
            _psv_row("T2", "2022-07-26T17:22:00.077Z"),
            _psv_row("T1", "2022-07-26T18:22:00.077Z"),
            _psv_row("T1", "2022-07-26T18:01:00.000Z"),
        ])
        runs = read_ades_psv_tracklets(f)
        assert _shape(runs) == [("T1", 2), ("T2", 2), ("T1", 2)]
        for _, obs in runs:
            assert obs[0].mjd < obs[1].mjd
        assert list(parse_ades_psv(f)) == ["T1", "T2", "T1#2"]

    @pytest.mark.parametrize("trailing", ["", "|"], ids=["no-trailing-pipe", "trailing-pipe"])
    def test_blank_final_field_does_not_end_tracklet(self, tmp_path, trailing):
        header = PSV_HEADER + "|remarks" + trailing
        rows = [
            _psv_row("T1", "2022-07-26T16:41:16.426Z") + "|ok" + trailing,
            _psv_row("T1", "2022-07-26T17:01:38.208Z") + "|" + trailing,
            _psv_row("T1", "2022-07-26T17:22:00.077Z") + "|ok" + trailing,
        ]
        f = _write(tmp_path, "t.psv", [header] + rows)
        assert _shape(read_ades_psv_tracklets(f)) == [("T1", 3)]

    def test_comments_and_metadata_do_not_end_tracklet(self, tmp_path):
        f = _write(tmp_path, "t.psv", [
            PSV_HEADER,
            _psv_row("T1", "2022-07-26T16:41:16.426Z"),
            "# a comment",
            "! mpcCode G96",
            "",
            _psv_row("T1", "2022-07-26T17:22:00.077Z"),
        ])
        assert _shape(read_ades_psv_tracklets(f)) == [("T1", 2)]


# ---------------------------------------------------------------------------
# _runs_to_dict
# ---------------------------------------------------------------------------

class TestRunsToDict:

    def test_suffix_does_not_collide_with_real_key(self):
        runs = [("X", [1]), ("X#2", [2]), ("Y", [3]), ("X", [4])]
        d = _runs_to_dict(runs)
        assert d == {"X": [1], "X#2": [2], "Y": [3], "X#3": [4]}


# ---------------------------------------------------------------------------
# classify_file
# ---------------------------------------------------------------------------

class TestClassifyFileGrouping:

    def test_repeated_designation_scored_separately(
            self, tmp_path, model_path, obscodes_path, empty_config_path):
        f = _write(tmp_path, "t.obs", [A1, A2, B1, B2, A2, A3])
        with Digest2(model_path=model_path, obscodes_path=obscodes_path,
                     config_path=empty_config_path) as d2:
            results = d2.classify_file(f, max_workers=1)
            separately = [d2.classify_tracklet(obs)
                          for _, obs in read_mpc80_tracklets(f)]
        # Plain designations, file order, one result per run.
        assert [r.designation for r in results] == ["K16S99K", "K16S99L", "K16S99K"]
        for r, s in zip(results, separately):
            assert r.noid.NEO == s.noid.NEO
            assert r.noid.MB1 == s.noid.MB1


# ---------------------------------------------------------------------------
# Parity with the C command-line tool (skipped if it has not been built)
# ---------------------------------------------------------------------------

_C_CLASSES = ["NEO", "MB1", "MB2"]


def _c_binary():
    data_dir = Path(__file__).resolve().parents[1] / "digest2"
    binary = data_dir / "digest2"
    if not binary.exists():
        pytest.skip(f"digest2 binary not found at {binary}")
    return binary, data_dir


def _c_results(path, tmp_path):
    """Run the C tool in repeatable mode; return sorted (desig, NEO, MB1, MB2)."""
    binary, data_dir = _c_binary()
    config = tmp_path / "c.config"
    config.write_text("repeatable\nnoid\n" + "\n".join(_C_CLASSES) + "\n")
    r = subprocess.run([str(binary), "-c", str(config), path], cwd=data_dir,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    n = len(_C_CLASSES)
    rows = []
    after_notice = False
    for line in r.stdout.splitlines()[1:]:
        # C prints a notice for each tracklet it does not score ("... skipped.",
        # "... out of order.", "... shows no motion.") followed by a row of zero
        # scores.  Python reports nothing for these, so skip both lines.
        if line.rstrip().endswith("."):
            after_notice = True
            continue
        if after_notice:
            after_notice = False
            continue
        # Row: <designation, may contain spaces> <RMS> <one score per class>
        parts = line.split()
        if len(parts) < n + 2:
            continue
        rows.append((" ".join(parts[:-(n + 1)]), *parts[-n:]))
    return sorted(rows)


def _py_results(path, model_path, obscodes_path, tmp_path):
    config = tmp_path / "py.config"
    config.write_text("repeatable\n")
    with Digest2(model_path=model_path, obscodes_path=obscodes_path,
                 config_path=str(config), repeatable=True) as d2:
        results = d2.classify_file(path, classes=_C_CLASSES, max_workers=1)
    return sorted(
        (r.designation, *(f"{r.noid[c]:.0f}" for c in _C_CLASSES)) for r in results
    )


@pytest.mark.parametrize("name,content", [
    ("interleave.obs", [A1, A2, B1, B2, A2, A3]),
    ("invalid_line.obs", [A1, A2, BAD, A2, A3]),
    ("blank_line.obs", [A1, A2, "", A2, A3]),
])
def test_c_parity_mpc80(tmp_path, model_path, obscodes_path, name, content):
    f = _write(tmp_path, name, content)
    c = _c_results(f, tmp_path)
    assert len(c) == 3 if name == "interleave.obs" else len(c) == 2
    assert _py_results(f, model_path, obscodes_path, tmp_path) == c


def test_c_parity_second_line_for_other_designation(tmp_path, model_path, obscodes_path):
    # Two 2-observation satellite tracklets of K16S99K, separated by an 's'
    # line that belongs to K16S99L at the same station.  Both readers must
    # end the first tracklet there and not apply K16S99L's position.
    content = [SAT[0], SAT_S, SAT[1], SAT_S, OTHER_S, SAT[1], SAT_S, SAT[2], SAT_S]
    f = _write(tmp_path, "sat.obs", content)
    c = _c_results(f, tmp_path)
    assert [row[0] for row in c] == ["K16S99K", "K16S99K"]
    assert _py_results(f, model_path, obscodes_path, tmp_path) == c


@pytest.mark.parametrize("name,opticals", [
    ("interleave.xml", [
        _optical("T1", **T_EARLY), _optical("T1", **T_MID),
        _optical("T2", ra="128.401180", time=T_EARLY["time"], dec=T_EARLY["dec"]),
        _optical("T2", ra="128.398480", time=T_MID["time"], dec=T_MID["dec"]),
        _optical("T1", **T_MID), _optical("T1", **T_LATE),
    ]),
    # Before this change the C tool crashed on records without trkSub.
    ("provid_only.xml", [
        _optical(provid="2016SK99", **T_EARLY), _optical(provid="2016SK99", **T_MID),
    ]),
    # A fallback key longer than 12 characters (C used to truncate the stored
    # key, so every observation became a separate tracklet).
    ("long_provid.xml", [
        _optical(provid="C/2023 A123-B", **T_EARLY),
        _optical(provid="C/2023 A123-B", **T_MID),
    ]),
])
def test_c_parity_ades_xml(tmp_path, model_path, obscodes_path, name, opticals):
    f = _write_xml(tmp_path, name, opticals)
    c = _c_results(f, tmp_path)
    assert c, "C tool produced no results"
    assert _py_results(f, model_path, obscodes_path, tmp_path) == c

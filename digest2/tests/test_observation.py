"""Tests for observation parsing (digest2.observation)."""

import math
import tempfile
import warnings
from pathlib import Path

import pytest

from digest2.observation import (
    Observation,
    _date_to_mjd,
    _iso_to_mjd,
    _update_magnitude,
    parse_mpc80,
    parse_mpc80_file,
    parse_ades_psv,
)


class TestDateToMjd:
    """Test MJD conversion."""

    def test_known_date(self):
        """Test a known date: 2000 Jan 1.5 = MJD 51544.5 (J2000.0)."""
        mjd = _date_to_mjd(2000, 1, 1.5)
        assert abs(mjd - 51544.5) < 0.001

    def test_december_date(self):
        """Test December date (exercises C-style integer division)."""
        # 2022 Dec 25.0
        mjd = _date_to_mjd(2022, 12, 25.0)
        # Expected: MJD 59938.0 (approximately)
        assert abs(mjd - 59938.0) < 1.0

    def test_matches_c_code(self):
        """Test that MJD calculation matches C code exactly.

        C code: z = year + (month - 14) / 12 uses truncation toward zero.
        For month=12: (12-14)/12 = -2/12 = 0 in C, -1 in Python floor division.
        """
        # Verify C-style division is used
        mjd = _date_to_mjd(2022, 12, 25.384965)
        assert abs(mjd - 59938.384965) < 0.001


class TestIsoToMjd:
    """Test ISO 8601 to MJD conversion."""

    def test_known_date_with_z(self):
        """2022-12-25T09:14:20.544Z -> MJD ~59938.385."""
        mjd = _iso_to_mjd("2022-12-25T09:14:20.544Z")
        # 9h 14m 20.544s = 0.38498 days
        expected = 59938.0 + (9 + 14 / 60.0 + 20.544 / 3600.0) / 24.0
        assert abs(mjd - expected) < 0.0001

    def test_known_date_without_z(self):
        """Same date without trailing Z."""
        mjd = _iso_to_mjd("2022-12-25T09:14:20.544")
        expected = 59938.0 + (9 + 14 / 60.0 + 20.544 / 3600.0) / 24.0
        assert abs(mjd - expected) < 0.0001

    def test_midnight(self):
        """Midnight should give integer MJD."""
        mjd = _iso_to_mjd("2022-12-25T00:00:00Z")
        assert abs(mjd - 59938.0) < 0.0001

    def test_j2000(self):
        """J2000.0 = 2000-01-01T12:00:00 -> MJD 51544.5."""
        mjd = _iso_to_mjd("2000-01-01T12:00:00Z")
        assert abs(mjd - 51544.5) < 0.0001


class TestUpdateMagnitude:
    """Test band correction."""

    def test_v_band_no_correction(self):
        assert _update_magnitude("V", 21.0) == 21.0

    def test_g_band_correction(self):
        assert abs(_update_magnitude("G", 21.0) - 21.24) < 0.001

    def test_r_band_correction(self):
        assert abs(_update_magnitude("r", 21.0) - 21.23) < 0.001

    def test_zero_mag_no_correction(self):
        assert _update_magnitude("B", 0.0) == 0.0

    def test_unknown_band(self):
        # Default correction is -0.8
        assert abs(_update_magnitude("X", 21.0) - 20.2) < 0.001


class TestObservation:
    """Test Observation dataclass."""

    def test_create(self):
        obs = Observation(mjd=59938.0, ra=128.15, dec=17.18)
        assert obs.mjd == 59938.0
        assert obs.mag == 0.0
        assert obs.obscode == "500"

    def test_ra_rad(self):
        obs = Observation(mjd=59938.0, ra=180.0, dec=0.0)
        assert abs(obs.ra_rad - math.pi) < 1e-10

    def test_dec_rad(self):
        obs = Observation(mjd=59938.0, ra=0.0, dec=90.0)
        assert abs(obs.dec_rad - math.pi / 2) < 1e-10

    def test_to_tuple(self):
        obs = Observation(mjd=59938.0, ra=128.15, dec=17.18, mag=21.5,
                          obscode="G96", rms_ra=0.5, rms_dec=0.3)
        t = obs.to_tuple(site_index=1696)
        assert t[0] == 59938.0  # mjd
        assert abs(t[1] - math.radians(128.15)) < 1e-10  # ra_rad
        assert abs(t[2] - math.radians(17.18)) < 1e-10  # dec_rad
        assert t[3] == 21.5  # vmag
        assert t[4] == 1696  # site
        assert t[5] == 0.5  # rmsRA
        assert t[6] == 0.3  # rmsDec
        assert t[7] == 0  # spacebased


class TestParseMpc80:
    """Test MPC 80-column line parsing."""

    def test_parse_sample_line(self):
        line = "     K16S99K 1C2022 12 25.38496508 32 36.283+17 10 35.94         21.98GV     G96"
        obs = parse_mpc80(line)
        assert obs is not None
        assert abs(obs.mjd - 59938.384965) < 0.001
        assert abs(obs.ra - 128.15118) < 0.001
        assert abs(obs.dec - 17.17665) < 0.001
        assert obs.band == "G"
        assert obs.obscode == "G96"
        # Magnitude corrected from G band: 21.98 + 0.24 = 22.22
        assert abs(obs.mag - 22.22) < 0.01

    def test_parse_short_line(self):
        obs = parse_mpc80("too short")
        assert obs is None

    def test_parse_non_optical(self):
        # Note2 field (col 14) must be C, S, or B
        line = "     K16S99K 1X2022 12 25.38496508 32 36.283+17 10 35.94         21.98GV     G96"
        obs = parse_mpc80(line)
        assert obs is None

    def test_parse_negative_declination(self):
        line = "     K16S99K 1C2022 12 25.38496508 32 36.283-17 10 35.94         21.98GV     G96"
        obs = parse_mpc80(line)
        assert obs is not None
        assert obs.dec < 0


class TestParseMpc80File:
    """Test MPC 80-column file parsing."""

    def test_parse_sample_file(self, sample_obs_path):
        tracklets = parse_mpc80_file(sample_obs_path)
        assert len(tracklets) == 1

        # Get the single tracklet
        desig = list(tracklets.keys())[0]
        assert "K16S99K" in desig

        obs_list = tracklets[desig]
        assert len(obs_list) == 3

    def test_parse_empty_file(self, tmp_path):
        f = tmp_path / "empty.obs"
        f.write_text("")
        tracklets = parse_mpc80_file(str(f))
        assert len(tracklets) == 0

    def test_parse_multiple_objects(self, tmp_path):
        content = (
            "     K16S99K 1C2022 12 25.38496508 32 36.283+17 10 35.94         21.98GV     G96\n"
            "     K16S99K 1C2022 12 25.39527308 32 35.635+17 10 37.27         21.72GV     G96\n"
            "     K16S99L 1C2022 12 25.38496508 33 36.283+17 10 35.94         21.98GV     G96\n"
            "     K16S99L 1C2022 12 25.39527308 33 35.635+17 10 37.27         21.72GV     G96\n"
        )
        f = tmp_path / "multi.obs"
        f.write_text(content)
        tracklets = parse_mpc80_file(str(f))
        assert len(tracklets) == 2


class TestParseAdesPsv:
    """Test ADES PSV file parsing against real-world format variants."""

    # Minimal header — the function accesses fields by name so extra columns are ignored
    _HEADER = "permID|provID|trkSub|mode|stn|obsTime|ra|dec|rmsRA|rmsDec|mag|band"

    def test_groups_by_trksub_sorted_by_mjd(self, tmp_path):
        """Two observations for the same trkSub in reverse time order come out MJD-sorted.
        Uses comet-fragment-style header (no leading !, no trailing |)."""
        content = (
            f"{self._HEADER}\n"
            "# comment\n"
            "! mpcCode G96\n"
            "None|None|J81E35N|CCD|D29|2022-07-26T17:22:00.077Z|313.90775|1.52200|None|None|20.6|R\n"
            "None|None|J81E35N|CCD|D29|2022-07-26T16:41:16.426Z|313.91454|1.52442|None|None|20.6|R\n"
        )
        f = tmp_path / "test.psv"
        f.write_text(content)
        tracklets = parse_ades_psv(str(f))

        obs_list = tracklets["J81E35N"]
        assert len(obs_list) == 2
        assert obs_list[0].mjd < obs_list[1].mjd
        assert abs(obs_list[0].ra - 313.91454) < 1e-5

    def test_exclamation_obstype_header(self, tmp_path):
        """Handles full ADES spec header starting with '!Obstype|...' (ades_example.txt format)."""
        content = (
            "!permID|provID|trkSub|mode|stn|obsTime|ra|dec|rmsRA|rmsDec|mag|band\n"
            "5157|None|None|UNK|675|1954-04-08T09:00:30.240Z|213.27217|-13.68703|None|None|None|None\n"
            "5157|None|None|UNK|675|1954-04-08T09:17:15.072Z|213.26975|-13.68650|None|None|None|None\n"
        )
        f = tmp_path / "test.psv"
        f.write_text(content)
        tracklets = parse_ades_psv(str(f))

        # trkSub="None" and provID="None" → falls back to permID="5157"
        assert "5157" in tracklets
        assert len(tracklets["5157"]) == 2

    def test_none_string_fields_default_to_zero(self, tmp_path):
        """Literal 'None' in rmsRA/rmsDec/mag (standard in MPC PSV files) → 0.0."""
        content = (
            f"{self._HEADER}\n"
            "None|None|J81E35N|CCD|D29|2022-07-26T17:01:38.208Z|313.91113|1.52319|None|None|None|V\n"
        )
        f = tmp_path / "test.psv"
        f.write_text(content)
        obs = parse_ades_psv(str(f))["J81E35N"][0]
        assert obs.rms_ra == 0.0
        assert obs.rms_dec == 0.0
        assert obs.mag == 0.0

    def test_band_correction_applied(self, tmp_path):
        """Non-V band magnitude is corrected to V-band (R band: +0.4)."""
        content = (
            f"{self._HEADER}\n"
            "None|None|J81E35N|CCD|D29|2022-07-26T17:01:38.208Z|313.91113|1.52319|None|None|20.5|R\n"
        )
        f = tmp_path / "test.psv"
        f.write_text(content)
        obs = parse_ades_psv(str(f))["J81E35N"][0]
        assert abs(obs.mag - 20.9) < 0.001

    def test_malformed_row_skipped(self, tmp_path):
        """Row with wrong field count is skipped; valid rows still parsed."""
        content = (
            f"{self._HEADER}\n"
            "None|None|J81E35N|CCD|D29|2022-07-26T17:01:38.208Z|313.91113|1.52319|None|None|20.5|R\n"
            "BROKEN_ROW\n"
            "None|None|J81E35N|CCD|D29|2022-07-26T17:22:00.077Z|313.90775|1.52200|None|None|20.6|R\n"
        )
        f = tmp_path / "test.psv"
        f.write_text(content)
        with pytest.warns(UserWarning, match="line 3: 1 fields, but the header has 12"):
            assert len(parse_ades_psv(str(f))["J81E35N"]) == 2


class TestParseAdesPsvEmptyLastField:
    """Issue #134: rows whose last field (remarks) is empty were dropped silently."""

    @staticmethod
    def _parse(tmp_path, text):
        f = tmp_path / "issue134.psv"
        f.write_text(text)
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # a skipped row would fail the test
            return parse_ades_psv(str(f))

    @staticmethod
    def _rows():
        from conftest import ISSUE_134_PSV

        header, *rows = ISSUE_134_PSV.splitlines()
        return header, rows

    def test_empty_remarks_rows_are_read(self, tmp_path):
        from conftest import ISSUE_134_PSV

        obs = self._parse(tmp_path, ISSUE_134_PSV)["K20C03D"]
        assert [round(o.ra, 6) for o in obs] == [216.673558, 216.664646, 216.65635]

    def test_filled_remarks_rows_are_read(self, tmp_path):
        header, rows = self._rows()
        text = "\n".join([header] + [r + "a remark" for r in rows]) + "\n"
        assert len(self._parse(tmp_path, text)["K20C03D"]) == 3

    def test_mixed_remarks_keep_every_row(self, tmp_path):
        # Before the fix only the rows with a remark were read, and the
        # tracklet was scored on 2 observations of 3 with no warning.
        header, rows = self._rows()
        text = "\n".join([header, rows[0] + "x", rows[1], rows[2] + "y"]) + "\n"
        assert len(self._parse(tmp_path, text)["K20C03D"]) == 3

    def test_no_remarks_column_and_no_trailing_delimiter(self, tmp_path):
        header, rows = self._rows()
        lines = [header.removesuffix("|remarks")] + [r.removesuffix("|") for r in rows]
        text = "\n".join(lines) + "\n"
        assert len(self._parse(tmp_path, text)["K20C03D"]) == 3

    def test_trailing_delimiter_after_a_filled_remark(self, tmp_path):
        header, rows = self._rows()
        text = "\n".join([header] + [r + "x|" for r in rows]) + "\n"
        assert len(self._parse(tmp_path, text)["K20C03D"]) == 3

    def test_blank_lines_are_ignored(self, tmp_path):
        from conftest import ISSUE_134_PSV

        text = "\n" + ISSUE_134_PSV.replace("\n2020", "\n\n2020", 1) + "\n"
        assert len(self._parse(tmp_path, text)["K20C03D"]) == 3

    def test_pipe_inside_remarks_warns(self, tmp_path):
        header, rows = self._rows()
        text = "\n".join([header, rows[0] + "a|b", rows[1], rows[2]]) + "\n"
        f = tmp_path / "issue134.psv"
        f.write_text(text)
        with pytest.warns(UserWarning, match="line 2: 33 fields, but the header has 32"):
            assert len(parse_ades_psv(str(f))["K20C03D"]) == 2

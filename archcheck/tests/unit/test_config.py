import pytest

from archcheck import config
from archcheck.config import Settings


def test_env_credential(monkeypatch, tmp_path):
    monkeypatch.setenv("ARCHCHECK_CREDENTIALS", str(tmp_path / "none.toml"))
    monkeypatch.setenv("ARCHCHECK_FOO_TOKEN", "abc")
    assert config.resolve_credential("foo") == "abc"


def test_file_credential(monkeypatch, tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[foo]\ntoken = "xyz"\n')
    monkeypatch.delenv("ARCHCHECK_FOO_TOKEN", raising=False)
    monkeypatch.setenv("ARCHCHECK_CREDENTIALS", str(p))
    assert config.resolve_credential("foo") == "xyz"
    assert config.resolve_credential("bar") is None


def test_no_credential(monkeypatch, tmp_path):
    monkeypatch.delenv("ARCHCHECK_FOO_TOKEN", raising=False)
    monkeypatch.setenv("ARCHCHECK_CREDENTIALS", str(tmp_path / "missing.toml"))
    assert config.resolve_credential("foo") is None


@pytest.mark.parametrize(
    "changes",
    [
        {"time_tolerance_s": -1.0},
        {"time_tolerance_s": float("nan")},
        {"edge_margin_deg": -1.0},
        {"edge_margin_deg": float("inf")},
        {"retry_after_hours": -1.0},
        {"night_gap_hours": -1.0},
        {"max_split_depth": -1},
        {"max_fallback_calls": -1},
        {"max_source_failures": 0},
    ],
    ids=lambda c: "{}={}".format(*next(iter(c.items()))),
)
def test_bad_settings_are_refused(changes):
    with pytest.raises(ValueError):
        Settings(**changes)

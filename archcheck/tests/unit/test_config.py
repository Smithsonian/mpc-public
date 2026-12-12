from archcheck import config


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

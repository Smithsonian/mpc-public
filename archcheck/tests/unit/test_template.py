"""The adapter template and every adapter share one public surface."""

import ast
from pathlib import Path

import pytest

from archcheck.adapters import ADAPTER_CLASSES

ROOT = Path(__file__).parents[2]
FORBIDDEN_IMPORTS = {
    "requests",
    "httpx",
    "urllib",
    "socket",
    "threading",
    "archcheck.verdicts",
    # Times are converted only in archcheck.timing, called from the base class.
    "astropy.time",
    "archcheck.timing",
}


@pytest.mark.parametrize("name", sorted(ADAPTER_CLASSES))
def test_adapter_declares_conventions(name):
    cls = ADAPTER_CLASSES[name]
    assert cls.name == name
    assert cls.time_scale in {"UTC", "TAI", "TT", "TDB"}
    assert cls.time_convention in {"START", "MID"}
    assert cls.time_format in {"isot", "mjd", "btjd"}
    assert cls.allowed_hosts


@pytest.mark.parametrize("name", sorted(ADAPTER_CLASSES))
def test_adapter_has_no_forbidden_imports(name):
    tree = ast.parse((ROOT / "archcheck" / "adapters" / f"{name}.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods = {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            mods = {node.module or ""}
        else:
            continue
        assert not {
            m
            for m in mods
            if m.split(".")[0] in FORBIDDEN_IMPORTS or m in FORBIDDEN_IMPORTS
        }, mods
        assert "os" not in mods


def test_template_parses():
    ast.parse((ROOT / "templates" / "adapter_template.py").read_text())

"""ARCHIVES.md must list every registered source as the registry has it."""

import re
from pathlib import Path

from archcheck.registry import load_registry

DOC = Path(__file__).parents[2] / "ARCHIVES.md"


def _section_2_rows() -> set[tuple[str, str, int, str, str]]:
    text = DOC.read_text()
    section = text.split("## 2. ", 1)[1].split("\n## 3. ", 1)[0]
    rows = set()
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 7 or not re.match(r"^[A-Z0-9]{3}\b", cells[0]):
            continue
        role, priority = (x.strip() for x in cells[1].split(","))
        rows.add(
            (cells[0].split()[0], role, int(priority), cells[2].strip("`"), cells[6])
        )
    return rows


def test_every_registry_source_is_documented_with_its_order():
    expected = {
        (
            s.obscode,
            "official" if s.role == "authoritative" else "fallback",
            s.priority,
            s.adapter,
            s.status,
        )
        for s in load_registry().source
        if s.status != "retired"
    }
    assert _section_2_rows() == expected

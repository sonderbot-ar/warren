"""Backlog #862 item 1: the range cells are built by name, so a new field cannot land in the
wrong slot silently. A `**` dict is allowed: Python refuses an unknown or repeated name."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BUILDERS = [
    ("domains/evaluation/track_record.py", "RangeCell"),
    ("domains/evaluation/run_ranges.py", "Cell"),
]


def calls(source: str, name: str) -> list[ast.Call]:
    tree = ast.parse(source)
    return [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name
    ]  # fmt: skip


@pytest.mark.parametrize(("path", "name"), BUILDERS)
def test_every_cell_is_built_by_keyword(path, name):
    found = calls((ROOT / path).read_text(), name)
    assert found, f"no {name}(...) in {path}: the scan would pass on nothing"
    bad = [c.lineno for c in found if c.args]  # a positional or a *spread
    assert not bad, f"{path} builds {name} positionally on lines {bad}"


def test_the_scan_catches_a_positional_build():
    src = "Cell(1, 2, pool=3)\nCell(*xs)\nCell(a=1, **more)\nRangeCell(1)\n"
    assert [bool(c.args) for c in calls(src, "Cell")] == [True, True, False]

"""Backlog #845: `run_ranges` reads a cell at the edge by `ranges_report.edge_read`."""

from datetime import date

import pytest

from domains.analysis.coded import RANGE_NOTE_CODES
from domains.evaluation import ranges_report as RR
from domains.evaluation import run_ranges as RN
from tests.evaluation.test_ranges_report_845 import thick
from tests.evaluation.test_run_ranges import cell, quarter_rows

D = date(2030, 6, 1)


def codes(c):
    return [n.code for n in c.notes]


def test_one_quarter_off_reads_the_perfect_low_end():
    rows = thick(24, off={5})
    c = cell(RN.coverage_cells(rows, "AAA", D))
    perfect = RR.perfect_bound(24, "inside")[0]
    assert c.interval[0] > perfect  # the bootstrap's, unchanged, surer than perfect
    assert c.bound == [pytest.approx(perfect), c.interval[1]]
    (note,) = [n for n in c.notes if n.code == "surer_than_perfect"]
    assert note.params == {"side": "inside", "n_calendar_quarters": 24, "perfect_low": perfect,
                           "low": c.bound[0], "high": c.bound[1]}  # fmt: skip
    assert "at least 88%" in note.text and "the other end is still the resampled one" in note.text
    assert c.target_in_interval is False  # 80% is below 88%: still ruled out
    assert "all_or_none" not in codes(c)


def test_a_cell_with_many_misses_keeps_the_bootstrap():
    c = cell(RN.coverage_cells(thick(24, per=1, off=set(range(0, 24, 4))), "AAA", D))
    assert c.bound is None
    assert "surer_than_perfect" not in codes(c) and "all_or_none" not in codes(c)


def test_the_all_inside_note_gains_the_block_count():
    c = cell(RN.coverage_cells(quarter_rows("AAA", 24), "AAA", D))
    (note,) = [n for n in c.notes if n.code == "all_or_none"]
    assert (note.params["n_blocks"], note.params["target_in_blocks"]) == (6, True)
    assert "an 80% range is not ruled out" in note.text
    assert c.target_in_interval is False  # read on k, not on blocks
    sixty = cell(RN.coverage_cells(quarter_rows("AAA", 60), "AAA", D))
    (note,) = [n for n in sixty.notes if n.code == "all_or_none"]
    assert (note.params["n_blocks"], note.params["target_in_blocks"]) == (15, False)
    assert "an 80% range is still ruled out" in note.text


def test_the_outside_note_mirrors():
    c = cell(RN.coverage_cells(thick(24, off={5}, inside=False), "AAA", D))
    (note,) = [n for n in c.notes if n.code == "surer_than_perfect"]
    assert note.params["side"] == "outside" and "perfect_high" in note.params
    assert "at most 12%" in note.text and "high end" in note.text


def test_the_new_code_is_catalogued():
    assert "surer_than_perfect" in RANGE_NOTE_CODES

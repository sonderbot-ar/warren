"""Backlog #845 item 3: `track_record`'s range cells are read at the edge as `run_ranges`'s
are (`ranges_report.edge_read`, `run_ranges.edge_note`)."""

import pytest

from domains.evaluation import ranges_report as RR
from domains.evaluation import track_record as T
from tests.evaluation.test_ranges_report_845 import thick


def codes(c):
    return [n.code for n in c.notes]


def test_a_judged_all_inside_cell_is_read_by_the_bound():
    rows = thick(14)
    c = T.range_cell(rows, thick(14, per=1, off={0, 1, 2, 3, 4, 5}), rows, None)
    assert c.interval == [1.0, 1.0]  # the bootstrap's, unchanged
    assert c.bound == list(RR.all_or_none_bound(14, True))
    assert codes(c) == ["all_or_none"]
    assert c.target_in_interval is False  # 80% < 0.05^(1/14) = 0.807
    # the others' share, 8 of 14 (0.57), is outside the bound too
    assert c.differs_from_others is True


def test_differs_from_others_reads_the_bound():
    rows = thick(12)
    others = thick(12, per=10, off={0, 1})  # 118 of 120 = 0.983: inside 0.78–1, outside [1, 1]
    c = T.range_cell(rows, others, rows, None)
    assert c.interval == [1.0, 1.0] and c.bound[0] == pytest.approx(0.05 ** (1 / 12))
    assert c.differs_from_others is False
    assert c.target_in_interval is True  # 0.779 ≤ 0.80


def test_a_few_scored_all_inside_cell_keeps_all_inside():
    rows = thick(11)
    c = T.range_cell(rows, [], rows, None)
    assert c.missing.code == "few_scored"
    assert codes(c) == ["all_inside"] and c.bound is None


def test_one_quarter_off_reads_no_surer_than_none():
    rows = thick(24, off={5})
    c = T.range_cell(rows, [], rows, None)
    perfect = RR.perfect_bound(24, "inside")[0]
    assert c.interval[0] > perfect
    assert c.bound == [pytest.approx(perfect), c.interval[1]]
    assert codes(c) == ["surer_than_perfect"]


def test_many_misses_keep_the_bootstrap():
    rows = thick(24, per=1, off=set(range(0, 24, 4)))
    c = T.range_cell(rows, [], rows, None)
    assert c.bound is None and codes(c) == []
    assert c.target_in_interval == (c.interval[0] <= 0.8 <= c.interval[1])

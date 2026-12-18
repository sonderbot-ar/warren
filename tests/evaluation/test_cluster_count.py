"""Backlog #862 item 2: a cell's `n_clusters` and the `k` of its edge read are one count of the
scored rows' calendar quarters (`ranges_report.n_clusters`), on `run_ranges`'s and
`track_record`'s cells alike; unscored rows passed to `coverage_cells` change nothing."""

from dataclasses import asdict
from datetime import date

import pytest

from domains.evaluation import ranges_report as RR
from domains.evaluation import run_ranges as RN
from domains.evaluation import track_record as T
from tests.evaluation.test_ranges_report_845 import thick
from tests.evaluation.test_run_ranges import cell, row

D = date(2030, 6, 1)
EDGE_CODES = {"all_or_none", "surer_than_perfect"}

CASES = {
    "all inside": lambda: thick(14),
    "all outside": lambda: thick(14, inside=False),
    "surer than perfect": lambda: thick(24, off={5}),
    "surer than perfect, outside": lambda: thick(24, off={5}, inside=False),
}


def edge_k(c) -> int:
    (note,) = [n for n in c.notes if n.code in EDGE_CODES]
    return note.params["n_calendar_quarters"]


@pytest.mark.parametrize("case", CASES)
def test_run_ranges_cell_and_its_edge_count_the_same_quarters(case):
    rows = CASES[case]()
    c = cell(RN.coverage_cells(rows, "AAA", D))
    edge = RR.edge_read(rows, RR.cluster_bootstrap(rows))
    assert edge is not None
    assert edge.k == c.n_clusters == edge_k(c) == RR.n_clusters(rows)


@pytest.mark.parametrize("case", CASES)
def test_track_record_cell_and_its_edge_count_the_same_quarters(case):
    rows = CASES[case]()
    c = T.range_cell(rows, [], rows, None)
    edge = RR.edge_read(rows, RR.cluster_bootstrap(rows))
    assert edge is not None
    assert edge.k == c.n_clusters == edge_k(c) == RR.n_clusters(rows)
    assert c.wilson_n == c.n_clusters


def test_an_unjudged_cell_has_no_edge_note_and_the_same_count():
    rows = thick(11)  # fewer than 12 scored quarters: few_scored
    for c in (cell(RN.coverage_cells(rows, "AAA", D)), T.range_cell(rows, [], rows, None)):
        assert c.missing is not None and c.missing.code == "few_scored"
        assert not EDGE_CODES & {n.code for n in c.notes}
        assert c.n_clusters == RR.n_clusters(rows) == 11


def unscored(period, period_end, sid):
    """A row with no actual yet: in its own calendar quarter, and flagged as a basis change."""
    return row("AAA", period, period_end, sid=sid) | {"status": "no_actual", "actual": None}


@pytest.mark.parametrize("case", CASES)
def test_unscored_rows_change_no_coverage_cell(case):
    rows = CASES[case]()
    extra = [
        unscored("FY2030Q1", "2030-03-28", "late1"),  # a calendar quarter of its own
        unscored("FY2018Q1", "2018-03-28", "late2"),  # one the scored rows already have
    ]
    flags = {("late1", "FY2030Q1", "revenue"), ("late2", "FY2018Q1", "revenue")}
    flags |= {(r["subject_id"], r["period"], "revenue") for r in rows[:3]}
    plain = RN.coverage_cells(rows, "AAA", D, flags)
    mixed = RN.coverage_cells(rows + extra, "AAA", D, flags)
    assert [asdict(c) for c in mixed] == [asdict(c) for c in plain]
    c = cell(mixed, scope="company")
    assert c.basis_changes == 3 and c.n_clusters == RR.n_clusters(rows)

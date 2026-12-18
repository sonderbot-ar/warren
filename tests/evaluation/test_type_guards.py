"""The guards the wider type check added to `domains/evaluation` (backlog #917 part 4): each keeps
the old answer where the code already ruled a case out, and names what is missing otherwise."""

from datetime import date

import numpy as np
import pytest

from domains.analysis.reported import Coded
from domains.analysis.schemas import Assumption
from domains.evaluation import ranges as R
from domains.evaluation import streak, track_record
from domains.evaluation.guidance import _index


def _row(name: str, period: str, value: float | None) -> Assumption:
    return Assumption(name=name, period=period, value=value, source="user", method="test")


def test_a_choice_of_method_has_no_number_in_the_guidance_index():
    rows = [_row("revenue_growth", "FY2024Q1", 0.02), _row("terminal_method", "-", None)]
    assert _index(rows) == {("revenue_growth", "FY2024Q1"): 0.02}


def test_p10_p50_p90_is_draw_percentiles_at_the_range_percentiles():
    rng = np.random.default_rng(7)
    pool = rng.normal(size=40)
    idx = rng.integers(0, 40, 1000)
    x = pool[idx]
    assert R.p10_p50_p90(x, idx, 40) == R.draw_percentiles(x, idx, 40)
    assert len(R.p10_p50_p90(x, idx, 40)) == 3


def test_a_build_reproduction_starts_with_its_own_empty_list():
    a = R.BuildReproduction("b1", "then", "now")
    b = R.BuildReproduction("b2", "then", "now")
    a.mismatches.append("x")
    assert a.mismatches == ["x"] and b.mismatches == [] and b.ok


def test_within_difference_reads_the_same_shares():
    on = [{"ticker": "AAA", "p10": 0, "actual": 1, "p90": 2}] * 2
    off = [{"ticker": "AAA", "p10": 0, "actual": 3, "p90": 2}]
    assert streak.within_difference(on, off) == -1.0
    assert streak._share([]) is None and streak._share_of(on) == 1.0


def test_where_held_gives_the_result_or_the_gap():
    gap = Coded("no_range", {}, "no range")
    made = date(2024, 1, 1)
    assert track_record._where_held(track_record.RangeHeld(made, 1.0, 2.0, "inside")) == "inside"
    assert track_record._where_held(track_record.RangeHeld(made, None, None, None, gap)) == (
        "no_range"
    )
    with pytest.raises(ValueError, match="2024-01-01 has neither a result nor a gap"):
        track_record._where_held(track_record.RangeHeld(made, None, None, None))

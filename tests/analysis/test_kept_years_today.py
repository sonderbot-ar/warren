"""Backlog #489: an older run's tax years against today's rule (`kept_years_differ_today`)."""

import json

import pytest

from domains.analysis import financial_math as fm
from domains.analysis import math_engine
from domains.analysis.inputs import KEPT_YEARS_TODAY, inputs_behind
from domains.analysis.runs import run_baseline
from domains.analysis.schemas import SINGLE
from tests.analysis.conftest import AS_OF, CHOICES
from tests.analysis.test_loss_year_tax import years_set

TAX_CELLS = ("tax_rate", "debt_tax_rate")
ALL = ["FY2017", "FY2018", "FY2019"]


def _run(conn):
    return run_baseline(conn, "TST", AS_OF, choices=CHOICES, today=AS_OF)


def _notes(conn, run_id):
    answer = inputs_behind(conn, run_id, [("value_per_share", SINGLE)])
    return {c.name: c.notes for c in answer.cells if c.name in TAX_CELLS}


def _today(conn, run_id):
    found = {
        name: [n for n in notes if n.code == KEPT_YEARS_TODAY]
        for name, notes in _notes(conn, run_id).items()
    }
    return found


def _history(conn, run_id, item, label):
    return conn.execute(
        "SELECT value FROM assumptions WHERE run_id = ? AND name = ? AND period = ?",
        (run_id, f"history:{item}", label),
    ).fetchone()["value"]


def _rate(conn, run_id):
    return conn.execute(
        "SELECT value FROM assumptions WHERE run_id = ? AND name = 'debt_tax_rate'", (run_id,)
    ).fetchone()["value"]


def _as_before_393(conn, run_id, pooled=ALL):
    """Store the run as the engine did before #393 and #400: the tax rows pool `pooled` (every
    window year by default) and no kept-years note."""
    rate = fm.pooled_ratio(
        [_history(conn, run_id, "tax", y) for y in pooled],
        [_history(conn, run_id, "pretax", y) for y in pooled],
    )
    conn.execute(
        "UPDATE assumptions SET value = ? WHERE run_id = ? AND name IN (?, ?)",
        (rate, run_id, *TAX_CELLS),
    )
    conn.execute(
        "DELETE FROM run_notes WHERE run_id = ? AND code IN (?, ?)",
        (run_id, *math_engine.KEPT_YEARS_NOTES),
    )
    return rate


@pytest.fixture
def loss_company(make_company, tax_years):
    p17, t17 = tax_years[2017]
    p18, t18 = tax_years[2018]
    loss = -p18 / 3
    return make_company(years_set({2017: (p17, t17), 2018: (p18, t18), 2019: (loss, 0.05 * loss)}))


def test_a_fresh_run_never_gets_the_note(company, loss_company):
    for conn in (company, loss_company):
        run_id = _run(conn)
        assert _today(conn, run_id) == {"tax_rate": [], "debt_tax_rate": []}


def test_an_older_run_that_pooled_a_loss_year_says_what_today_keeps(loss_company):
    conn = loss_company
    run_id = _run(conn)
    fresh = _rate(conn, run_id)
    old = _as_before_393(conn, run_id)
    found = _today(conn, run_id)
    for name in TAX_CELLS:
        (note,) = found[name]
        assert _notes(conn, run_id)[name][0] is not None
        assert _notes(conn, run_id)[name][0].code == KEPT_YEARS_TODAY  # first on the cell
        p = note.params
        assert p["period"] == "FY2017-FY2019"
        assert p["run_years"] == ALL and p["today_years"] == ["FY2017", "FY2018"]
        assert p["today_method"] == "years_sum_ratio_kept_years"
        assert p["loss_years"] == ["FY2019"] and p["outside_years"] == []
        assert p["run_value"] == pytest.approx(old, abs=1e-12)
        assert p["today_value"] == pytest.approx(fresh, abs=1e-12)
        assert p["today_rate"] == p["today_value"] and p["today_clipped"] is False
        assert p["today_run_id"] is None  # no other run of the date yet
        json.dumps(p)  # strict JSON for the app


def test_the_note_offers_the_run_made_under_todays_rule(loss_company):
    conn = loss_company
    run_id = _run(conn)
    _as_before_393(conn, run_id)
    newer = _run(conn)
    note = _today(conn, run_id)["tax_rate"][0]
    assert note.params["today_run_id"] == newer
    assert _today(conn, newer)["tax_rate"] == []


def test_an_outside_year_is_named_with_its_rate_and_the_bounds(make_company, tax_years):
    p17, t17 = tax_years[2017]
    p18, t18 = tax_years[2018]
    p19, _ = tax_years[2019]
    conn = make_company(years_set({2017: (p17, t17), 2018: (p18, t18), 2019: (p19, 0.8 * p19)}))
    run_id = _run(conn)
    fresh = _rate(conn, run_id)
    _as_before_393(conn, run_id)
    p = _today(conn, run_id)["tax_rate"][0].params
    assert p["today_years"] == ["FY2017", "FY2018"] and p["loss_years"] == []
    assert p["outside_years"] == ["FY2019"] and p["outside_rates"] == [pytest.approx(0.8)]
    assert (p["low"], p["high"]) == math_engine.TAX_RATE_BOUNDS
    assert p["today_value"] == pytest.approx(fresh, abs=1e-12)


def test_a_run_between_393_and_400_reads_its_years_from_its_own_note(make_company, tax_years):
    # FY2019 a loss (left out since #393), FY2017 at 80% (left out since #400)
    p17, _ = tax_years[2017]
    p18, t18 = tax_years[2018]
    loss = -p18 / 3
    conn = make_company(
        years_set({2017: (p17, 0.8 * p17), 2018: (p18, t18), 2019: (loss, 0.05 * loss)})
    )
    run_id = _run(conn)
    fresh = _rate(conn, run_id)
    old_kept = ["FY2017", "FY2018"]
    rate = _as_before_393(conn, run_id, old_kept)
    params = {"period": "FY2017-FY2019", "loss_years": ["FY2019"], "kept_years": old_kept}
    conn.execute(
        "INSERT INTO run_notes (run_id, position, code, params, text) "
        "SELECT ?, max(position) + 1, ?, ?, ? FROM run_notes",
        (run_id, "tax_rate_loss_year_left_out", json.dumps(params), "FY2019 was a loss year"),
    )
    p = _today(conn, run_id)["tax_rate"][0].params
    assert p["run_years"] == old_kept and p["today_years"] == ["FY2018"]
    assert p["loss_years"] == ["FY2019"] and p["outside_years"] == ["FY2017"]
    assert p["run_value"] == pytest.approx(rate, abs=1e-12)
    assert p["today_value"] == pytest.approx(fresh, abs=1e-12)


def test_a_window_today_puts_on_the_statutory_rate_names_the_law(loss_company, monkeypatch):
    conn = loss_company
    run_id = _run(conn)
    _as_before_393(conn, run_id)
    monkeypatch.setattr(math_engine, "uses_statutory_tax", lambda pretax, revenue: True)
    p = _today(conn, run_id)["tax_rate"][0].params
    law = math_engine.statutory_rate(math_engine.TAX_JURISDICTION, AS_OF)
    assert p["today_method"] == "statutory_tax_rate" and p["today_years"] == []
    assert p["today_value"] == law.rate and p["law"] == law.law
    assert p["floor"] == math_engine.PRETAX_MARGIN_FLOOR
    assert p["pretax_margin"] == pytest.approx(p["pretax_sum"] / p["revenue_sum"])


def test_the_engine_and_the_note_share_the_statutory_switch():
    floor = math_engine.PRETAX_MARGIN_FLOOR
    assert math_engine.uses_statutory_tax(floor * 100.0, 100.0)
    assert not math_engine.uses_statutory_tax(floor * 100.0 + 1e-6, 100.0)
    assert math_engine.uses_statutory_tax(0.0, 0.0)


def test_a_what_if_tax_rate_gets_no_note_but_the_debt_tax_rate_keeps_it(loss_company):
    from domains.analysis.whatif import Change, revalue

    conn = loss_company
    run_id = _run(conn)
    _as_before_393(conn, run_id)
    child = revalue(conn, run_id, [Change("tax_rate", value=0.2)]).run_id
    found = _today(conn, child)
    assert found["tax_rate"] == []
    assert [n.params["run_years"] for n in found["debt_tax_rate"]] == [ALL]


def test_a_missing_stored_figure_gives_no_note(loss_company):
    conn = loss_company
    run_id = _run(conn)
    _as_before_393(conn, run_id)
    conn.execute(
        "DELETE FROM assumptions WHERE run_id = ? AND name = 'history:revenue' AND period = ?",
        (run_id, "FY2018"),
    )
    assert _today(conn, run_id)["tax_rate"] == []

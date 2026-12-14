"""Backlog #846: `choices_differ`, when a run's owner method choices differ from those of the
origins whose misses build its range (`docs/designs/backlog-846-choices-differ.md`)."""

from datetime import date

import pytest

from domains.analysis.coded import RANGE_NOTE_CODES
from domains.analysis.whatif import Change, revalue
from domains.evaluation import ranges as R
from domains.evaluation import run_ranges as RN
from tests.evaluation.conftest import CHOICES
from tests.evaluation.test_run_ranges import N, add_origin

TODAY = date(2020, 6, 30)
ON = date(2019, 5, 1)


@pytest.fixture
def run(company):
    """A stored baseline run on 2019-05-01 (the origin `test_run_ranges` builds)."""
    assert R.build_origin(company, "TST", ON, TODAY, CHOICES, TODAY) == "built"
    return company.execute("SELECT run_id FROM forecast_origins").fetchone()["run_id"]


_N = iter(range(1, 10_000))


def twin(conn, run, edit=None, drop=None, root=False):
    """A separate stored run with `run`'s rows (a what-if: an origin's run is read as it is,
    with no walk to a parent); `root` makes it a run built from data, so make it last, after
    every other what-if of `run`. `edit`: {name: value}
    rewrites that choice's stored text; `drop`: a choice whose row is deleted."""
    other = revalue(conn, run, [Change("beta", value=1 + next(_N) / 100)]).run_id
    if root:
        conn.execute("UPDATE runs SET parent_run_id = NULL WHERE run_id = ?", (other,))
    for name, value in (edit or {}).items():
        (method,) = conn.execute(
            "SELECT method FROM assumptions WHERE run_id = ? AND name = ?", (other, name)
        ).fetchone()
        new = value + method[method.index(": set by ") :] if value is not None else "garbled"
        conn.execute(
            "UPDATE assumptions SET method = ? WHERE run_id = ? AND name = ?", (new, other, name)
        )
    if drop:
        conn.execute("DELETE FROM assumptions WHERE run_id = ? AND name = ?", (other, drop))
    conn.commit()
    return other


def origin(conn, run_id, as_of, filed):
    """An ok origin built on `run_id` with one miss filed on `filed`."""
    q = {"h": 1, "period": f"P{as_of}", "period_end": "2018-12-31", "filed": filed,
         "actual_rev": 101.0, "actual_ebit": 10.0}  # fmt: skip
    return add_origin(conn, "TST", as_of, [q], run_id=run_id)


def note(conn, run_id):
    found = [n for n in RN.run_ranges(conn, run_id, N).notes if n.code == "choices_differ"]
    return found[0] if found else None


def test_origins_with_the_runs_own_choices_give_no_note(company, run):
    origin(company, twin(company, run), date(2019, 1, 1), date(2019, 2, 1))
    assert note(company, run) is None


def test_no_origin_with_a_miss_known_by_the_runs_date_gives_no_note(company, run):
    assert note(company, run) is None  # its own origin is dated the run's day


def test_an_earlier_origin_with_another_first_year_fires_the_note(company, run):
    origin(company, twin(company, run), date(2019, 1, 1), date(2019, 2, 1))
    origin(
        company, twin(company, run, {"erp_first_year": "1995"}), date(2019, 1, 2), date(2019, 2, 1)
    )
    n = note(company, run)
    mine = CHOICES["erp_first_year"].value
    assert n.params["differs"] == [
        {"name": "erp_first_year", "run": mine,
         "origins": [{"value": mine, "n": 1}, {"value": "1995", "n": 1}]},
    ]  # fmt: skip
    assert n.params["n_origins"] == 2
    assert n.params["run_choices"] == {k: c.value for k, c in CHOICES.items()}
    assert "erp_first_year: the run's" in n.text and "1995 (1)" in n.text


def test_an_origin_whose_misses_were_not_filed_by_the_runs_date_does_not_count(company, run):
    # dated before the run, but its only miss was filed after: the range can't use it
    other = twin(company, run, {"erp_first_year": "1995"})
    origin(company, other, date(2019, 1, 1), date(2019, 6, 1))
    assert note(company, run) is None


def test_a_run_without_terminal_method_is_gordon_on_both_sides(company, run):
    origin(company, twin(company, run, drop="terminal_method"), date(2019, 1, 1), date(2019, 2, 1))
    old = twin(company, run, drop="terminal_method", root=True)
    assert note(company, old) is None  # both read gordon_fcff
    assert note(company, run).params["differs"] == [
        {"name": "terminal_method", "run": "value_driver_ronic_wacc",
         "origins": [{"value": "gordon_fcff", "n": 1}]},
    ]  # fmt: skip


def test_an_unreadable_choice_is_none_and_never_matches(company, run):
    origin(company, twin(company, run, {"erp_method": None}), date(2019, 1, 1), date(2019, 2, 1))
    bad = twin(company, run, {"erp_method": None}, root=True)
    d = note(company, bad).params["differs"]
    assert d == [{"name": "erp_method", "run": None, "origins": [{"value": None, "n": 1}]}]
    assert "not recorded" in note(company, bad).text


def test_a_what_if_reads_its_parents_choices(company, run):
    origin(company, twin(company, run), date(2019, 1, 1), date(2019, 2, 1))
    child = revalue(company, run, [Change("terminal_method", method="gordon_fcff")]).run_id
    assert note(company, child) is None  # its switch row is a change, not an owner choice
    origin(
        company, twin(company, run, {"erp_first_year": "1995"}), date(2019, 1, 2), date(2019, 2, 1)
    )
    assert note(company, child).params["run_choices"]["terminal_method"] == (
        "value_driver_ronic_wacc"
    )


def test_the_code_is_in_the_catalogue():
    assert "choices_differ" in RANGE_NOTE_CODES

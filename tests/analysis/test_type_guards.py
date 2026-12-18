"""The guards the wider type check added to `domains/analysis` (backlog #917 part 5): each keeps
the old answer where the code already ruled a case out, and names what is missing otherwise."""

from datetime import date

import pytest

from domains.analysis import dcf
from domains.analysis.__main__ import parse_change
from domains.analysis.math_engine import EngineError, resolve
from domains.analysis.misdated_facts import misdated_fact
from domains.analysis.schemas import SINGLE, Assumption
from domains.analysis.whatif import Change, RowChange
from domains.fundamentals.schemas import Fact


def _row(name: str, period: str, value: float | None) -> Assumption:
    return Assumption(name=name, period=period, value=value, source="user", method="test")


def _fact(name: str = "revenue", value: float = 100.0, **kw) -> Fact:
    fields = {
        "canonical_name": name,
        "xbrl_concept": "Revenues",
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 3, 31),
        "fiscal_year": 2024,
        "fiscal_period": "Q1",
        "value": value,
        "unit": "USD",
        "accession_no": "0000000000-24-000001",
        "filed_at": date(2024, 5, 1),
    }
    return Fact(**(fields | kw))


def test_a_row_read_as_a_number_gives_its_value_and_a_choice_names_itself():
    assert _row("beta", SINGLE, 1.1).number() == 1.1
    with pytest.raises(ValueError, match="terminal_method - is a choice of method"):
        _row("terminal_method", SINGLE, None).number()


def test_a_fact_gives_its_fiscal_period_and_filing_or_names_what_it_lacks():
    fact = _fact()
    assert fact.fiscal() == (2024, "Q1")
    assert fact.own_accession() == "0000000000-24-000001"
    with pytest.raises(ValueError, match="revenue 2024-03-31: no fiscal year or period"):
        _fact(fiscal_year=None).fiscal()
    with pytest.raises(ValueError, match="revenue 2024-03-31: a figure with no filing"):
        _fact(accession_no=None, derived=True).own_accession()


def test_the_index_leaves_out_a_choice_and_still_refuses_two_rows_for_one_key():
    rows = [_row("beta", SINGLE, 1.1), _row("terminal_method", SINGLE, None)]
    assert dcf.index_rows(rows) == {"beta": {SINGLE: 1.1}}
    with pytest.raises(dcf.DCFInputError, match="two rows for terminal_method -"):
        dcf.index_rows([*rows, _row("terminal_method", SINGLE, None)])
    with pytest.raises(dcf.DCFInputError, match="two rows for beta -"):
        dcf.index_rows([*rows, _row("beta", SINGLE, 1.2)])


def test_a_row_change_is_read_as_a_number_except_the_terminal_switch():
    number = RowChange("beta", SINGLE, 1.0, 1.2, "set")
    assert (number.before_value, number.after_value) == (1.0, 1.2)
    switch = RowChange("terminal_method", SINGLE, "gordon", "value_driver_ronic_wacc", "switch")
    with pytest.raises(ValueError, match="terminal_method - changes a method, not a number"):
        _ = switch.after_value


def test_set_and_add_build_the_same_change_as_before():
    assert parse_change("beta=1.2", "value") == Change("beta", value=1.2)
    assert parse_change("revenue_growth@FY2025Q1=0.01", "delta") == Change(
        "revenue_growth", delta=0.01, period="FY2025Q1"
    )


def test_a_fact_with_no_year_or_filing_is_never_a_listed_misdated_row():
    assert misdated_fact("interest_expense", None, "0000021344-21-000008") is None
    assert misdated_fact("interest_expense", 2019, None) is None


def test_resolve_sums_an_alternative_only_when_every_item_is_reported():
    facts = {"pretax_income": _fact("pretax_income", 80.0), "interest_expense": _fact(value=5.0)}
    found = resolve("ebit", facts.get, "FY2024")
    assert (found.value, found.fallback, len(found.facts)) == (85.0, True, 2)
    del facts["interest_expense"]
    with pytest.raises(EngineError) as e:
        resolve("ebit", facts.get, "FY2024")
    assert e.value.code == "flow_item_not_reported"

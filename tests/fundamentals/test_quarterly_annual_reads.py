"""The quarterly-annual rule in SQL keeps exactly the rows the Python rule keeps (backlog #655).

`facts.is_quarterly_annual` is applied where the facts layer reads its rows; reads that go to
`financial_facts` directly use `facts.not_quarterly_annual_sql`. The two must never drift.
"""

import itertools
import sqlite3

import pytest

from domains.fundamentals.facts import is_quarterly_annual, not_quarterly_annual_sql

FORMS = ("10-K", "10-Q", "10-K/A", "10-Q/A")
LABELS = ("FY", "Q1", "Q4", "H1", "M9", None)
STARTS = ("2024-01-01", None)  # a duration, an instant


@pytest.fixture
def table():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE financial_facts (id INTEGER PRIMARY KEY, form TEXT NOT NULL, "
        "fiscal_period TEXT, period_start TEXT, period_end TEXT NOT NULL)"
    )
    conn.executemany(
        "INSERT INTO financial_facts (form, fiscal_period, period_start, period_end) "
        "VALUES (?, ?, ?, '2024-12-31')",
        list(itertools.product(FORMS, LABELS, STARTS)),
    )
    yield conn
    conn.close()


@pytest.mark.parametrize("alias", ["", "f"])
def test_sql_keeps_what_python_keeps(table, alias):
    rows = table.execute("SELECT * FROM financial_facts").fetchall()
    assert len(rows) == len(FORMS) * len(LABELS) * len(STARTS)
    expected = {r["id"] for r in rows if not is_quarterly_annual(r)}
    name = f"financial_facts {alias}" if alias else "financial_facts"
    kept = {
        r[0]
        for r in table.execute(
            f"SELECT {alias or 'financial_facts'}.id FROM {name} "
            f"WHERE {not_quarterly_annual_sql(alias)}"
        )
    }
    assert kept == expected
    assert len(rows) - len(kept) == 2  # a 10-Q's and a 10-Q/A's FY duration, nothing else


def test_a_row_with_no_label_is_kept(table):
    """`= 'FY'` would turn the condition NULL on an unlabelled row and drop it."""
    [(count,)] = table.execute(
        "SELECT COUNT(*) FROM financial_facts WHERE fiscal_period IS NULL "
        f"AND {not_quarterly_annual_sql()}"
    ).fetchall()
    assert count == len(FORMS) * len(STARTS)

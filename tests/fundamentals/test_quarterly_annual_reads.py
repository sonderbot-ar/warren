"""The quarterly-annual rule in SQL keeps exactly the rows the Python rule keeps (backlog #655).

`facts.is_quarterly_annual` is applied where the facts layer reads its rows; reads that go to
`financial_facts` directly use `facts.not_quarterly_annual_sql`. The two must never drift.
"""

import itertools
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from domains.evaluation.cases import CONTROL_OFFSET_DAYS, Case
from domains.evaluation.harness import EvaluationError, guard_control_date, label
from domains.evaluation.past_events import fundamentals_freshness
from domains.fundamentals import ingest
from domains.fundamentals.facts import (
    QUARTERLY_FORMS,
    is_quarterly_annual,
    not_quarterly_annual_sql,
)
from domains.fundamentals.quality import _filing_link
from tests.fundamentals.conftest import TEST_CIK

# The four forms the schema stores, and the transition reports it does not admit yet (backlog
# #659): a 10-KT or 10-QT covers a change of fiscal year (#316). The test table has no CHECK, so
# the two rules are compared on forms Warren cannot store today too.
FORMS = ("10-K", "10-Q", "10-K/A", "10-Q/A", "10-KT", "10-QT", "10-KT/A", "10-QT/A")
MIGRATIONS = Path(__file__).resolve().parents[2] / "shared_kernel" / "migrations"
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


# A `CHECK (form IN (...))` list: any case, the column bare or quoted ("form", `form`, [form]).
CHECK_LIST = re.compile(
    r"\bCHECK\s*\(\s*(?:form|\"form\"|`form`|\[form\])\s+IN\s*\(([^)]*)\)", re.IGNORECASE
)
TODAYS_SCHEMA_FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A"}


def forms_in_checks(sql: str) -> set[str]:
    """Every form a single-column `CHECK (form IN (...))` list in `sql` admits.

    Scope (backlog #662): a CHECK whose condition opens with `form IN (...)`, in any case and
    with the column bare or quoted; the list is read even if `OR ...` follows it. A CHECK whose
    form list is not first (`a = 1 AND form IN (...)`), a trigger, or a table rebuilt without its
    CHECK is not seen; the pin on today's lists in the test below is the backstop that fails when
    what the parser finds changes. Forms come back as written, so a lower-case '10-q' is a new
    form the pin refuses."""
    forms: set[str] = set()
    for listed in CHECK_LIST.findall(sql):
        forms |= set(re.findall(r"'([^']+)'", listed))
    return forms


def schema_forms() -> set[str]:
    """Every form any migration's `CHECK (form IN (...))` admits, in any table."""
    forms: set[str] = set()
    for path in sorted(MIGRATIONS.glob("*.sql")):
        forms |= forms_in_checks(path.read_text())
    return forms


def test_the_schema_parser_reads_any_case_and_quoting():
    sql = """
        a TEXT CHECK (form IN ('10-K')),
        b TEXT check (form in ('10-q')),
        c TEXT CHECK(FORM IN('10-KT')),
        d TEXT CHECK ("form" IN ('20-F')),
        e TEXT CHECK (`form` IN ('40-F')),
        f TEXT CHECK ([form] IN ('6-K')),
        g TEXT CHECK (
            form IN (
                '8-K',
                'S-1'
            )
        ),
        h TEXT CHECK (form_type IN ('not-a-form')),
        i TEXT CHECK (form NOT IN ('excluded')),
        j TEXT CHECK (other IN ('other'))
    """
    assert forms_in_checks(sql) == {"10-K", "10-q", "10-KT", "20-F", "40-F", "6-K", "8-K", "S-1"}


def test_the_parity_forms_cover_every_form_warren_can_store():
    """If a migration or the ingest admits a new form (a 10-KT or 10-QT, #316), the parity test
    above must compare the two rules on it: add it to `FORMS` first (backlog #659). The pin on
    today's schema list keeps a parser that finds nothing from passing; update it with the
    migration."""
    stored = schema_forms()
    assert stored == TODAYS_SCHEMA_FORMS, (
        "the migrations' form lists changed: update TODAYS_SCHEMA_FORMS with the migration, and "
        "add any new form to FORMS so the parity test compares both rules on it (#659, #662)"
    )  # the parser still finds exactly today's lists
    assert stored | set(ingest.FORMS) | set(QUARTERLY_FORMS) <= set(FORMS), (
        "the ingest or QUARTERLY_FORMS admits a form this test does not know: add it to FORMS "
        "so the parity test compares both rules on it (#659, #662)"
    )


def test_every_quarterly_form_warren_can_store_is_in_the_rule():
    """Every form whose name starts with 10-Q that Warren can store must be in
    `QUARTERLY_FORMS`; a form left out on purpose needs this test changed, with its reason.
    Today the two quarterly forms stored are exactly the rule's. A 10-QT (a transition period
    shorter than six months, Exchange Act Rule 13a-10) is not stored yet; admitting it fails
    this test and forces the choice, made with #316, of whether its full-period figure is a
    year Warren reads."""
    stored = schema_forms() | set(ingest.FORMS)
    assert {form for form in stored if form.startswith("10-Q")} == set(QUARTERLY_FORMS)


def test_a_row_with_no_label_is_kept(table):
    """`= 'FY'` would turn the condition NULL on an unlabelled row and drop it."""
    [(count,)] = table.execute(
        "SELECT COUNT(*) FROM financial_facts WHERE fiscal_period IS NULL "
        f"AND {not_quarterly_annual_sql()}"
    ).fetchall()
    assert count == len(FORMS) * len(STARTS)


# -- the three direct reads (Step 2), on Test Corp's fixture ------------------------------------
# FY2024 10-K filed 2025-02-15 (revenue 460); 10-Qs give Q1 to Q3. Each test adds one row by hand.


def add_row(conn, form, start, end, fiscal_year, accession, filed_at, value=15.0):
    """A revenue fact labelled FY on the fixture's revenue tag."""
    [concept] = conn.execute(
        "SELECT f.xbrl_concept FROM financial_facts f JOIN concepts c USING (xbrl_concept) "
        "WHERE f.cik = ? AND c.canonical_name = 'revenue' LIMIT 1",
        (TEST_CIK,),
    ).fetchone()
    conn.execute(
        "INSERT INTO financial_facts (cik, xbrl_concept, period_start, period_end, fiscal_year, "
        "fiscal_period, value, unit, form, accession_no, filed_at) "
        "VALUES (?, ?, ?, ?, ?, 'FY', ?, 'USD', ?, ?, ?)",
        (TEST_CIK, concept, start, end, fiscal_year, value, form, accession, filed_at),
    )


def test_a_10q_year_never_marks_a_quarter_reported(ingested):
    """`fundamentals_freshness`: a year a 10-Q gives before the 10-K is out (a fixture that only
    exists to show the rule) leaves the newest quarter with revenue at Q3; a 10-K's counts."""
    conn, _ = ingested
    on = date(2025, 2, 1)  # before the FY2024 10-K (2025-02-15)
    before = fundamentals_freshness(conn, TEST_CIK, on)
    assert before["last_quarter"] == label(2024, 3)
    add_row(conn, "10-Q", "2024-01-01", "2024-12-31", 2024, "0000000123-25-000920", "2025-01-20")
    after = fundamentals_freshness(conn, TEST_CIK, on)
    assert after["last_quarter"] == before["last_quarter"]
    assert after["last_filed"] == "2025-01-20"  # the filing is still the newest 10-Q
    conn.execute("UPDATE financial_facts SET form = '10-K' WHERE accession_no = ?",
                 ("0000000123-25-000920",))  # fmt: skip
    assert fundamentals_freshness(conn, TEST_CIK, on)["last_quarter"] == label(2024, 4)


def control(day: date) -> Case:
    return Case(
        case_id=f"TST_{day}",
        ticker="TST",
        event_date=day + timedelta(days=CONTROL_OFFSET_DAYS),
        event_type="control",
        description="test",
        horizon_quarters=4,
        selected_because="test",
        source_url="https://example.com",
        scope_change="",
    )


def test_a_10q_year_is_not_a_fiscal_year_end_for_a_control(ingested):
    """`guard_control_date`: a day only a 10-Q's year ends on is not a quarter end."""
    conn, _ = ingested
    day = date(2024, 6, 15)  # no fixture period ends here
    add_row(conn, "10-Q", "2023-06-16", day.isoformat(), 2024, "0000000123-24-000920",
            "2024-08-01")  # fmt: skip
    with pytest.raises(EvaluationError, match="control rule"):
        guard_control_date(conn, TEST_CIK, control(day))
    conn.execute("UPDATE financial_facts SET form = '10-K' WHERE accession_no = ?",
                 ("0000000123-24-000920",))  # fmt: skip
    guard_control_date(conn, TEST_CIK, control(day))


def test_a_gap_link_never_points_at_a_10q_year(ingested):
    """`_filing_link`: a 10-Q's year filed before the 10-K (a fixture that only exists to show
    the order) gives way to the 10-K. A 10-Q's year-end balance (FY, no start) is still a
    filing that reported the period: the rule leaves out durations only."""
    conn, _ = ingested
    ten_k = _filing_link(conn, TEST_CIK, 2024, "FY")
    assert ten_k is not None
    add_row(conn, "10-Q", "2024-01-01", "2024-12-31", 2024, "0000000123-25-000901", "2025-01-02")
    assert _filing_link(conn, TEST_CIK, 2024, "FY") == ten_k
    conn.execute("UPDATE financial_facts SET period_start = NULL WHERE accession_no = ?",
                 ("0000000123-25-000901",))  # fmt: skip
    assert _filing_link(conn, TEST_CIK, 2024, "FY").endswith("/000000012325000901/")

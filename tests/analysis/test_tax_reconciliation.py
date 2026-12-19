"""Backlog #939: how much of each year's tax reconciliation the filings tag."""

from datetime import date

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from domains.analysis.__main__ import main
from domains.analysis.tax_reconciliation import (
    CLOSES,
    CompanyRecon,
    ReconYear,
    all_recon,
    counted_lines,
    largest_rests,
    lines,
    tagged_one_offs,
)
from domains.fundamentals.tax_reconciliation import (
    FiledTable,
    ReconLine,
    filed_tables,
    load_tags,
)
from tests.analysis.conftest import AS_OF, companyfacts

STAT = "IncomeTaxReconciliationIncomeTaxExpenseBenefitAtFederalStatutoryIncomeTaxRate"
STAT_PCT = "EffectiveIncomeTaxRateReconciliationAtFederalStatutoryIncomeTaxRate"
STATE = "IncomeTaxReconciliationStateAndLocalIncomeTaxes"
STATE_PCT = "EffectiveIncomeTaxRateReconciliationStateAndLocalIncomeTaxes"
CREDITS = "IncomeTaxReconciliationTaxCredits"
RESEARCH = "IncomeTaxReconciliationTaxCreditsResearch"
FOREIGN_CREDIT = "IncomeTaxReconciliationTaxCreditsForeign"
IMPAIRMENT_PCT = "EffectiveIncomeTaxRateReconciliationNondeductibleExpenseImpairmentLosses"
END = date(2019, 12, 31)


def line(tag: str, value: float, unit: str = "USD") -> ReconLine:
    return ReconLine(
        tag=tag,
        unit=unit,
        value=value,
        period_start=date(2019, 1, 1),
        period_end=END,
        form="10-K",
        accession_no="A-1",
        filed_at=date(2020, 2, 15),
        rule=load_tags().get(tag),
    )


def table(*lines_: ReconLine) -> FiledTable:
    return FiledTable(END, "A-1", "10-K", date(2020, 2, 15), tuple(lines_))


def year(tax: float, *lines_: ReconLine, pretax: float = 100.0) -> ReconYear:
    statutory, counted, unsigned, nested, unmatched = counted_lines(table(*lines_), pretax)
    return ReconYear(
        2019, END, pretax, tax, table(*lines_), True, statutory, tuple(counted), tuple(unsigned),
        tuple(nested), tuple(unmatched),
    )  # fmt: skip


# counting one table


def test_a_percent_line_is_its_share_of_pretax_and_a_credit_subtracts():
    statutory, counted, *_ = counted_lines(
        table(line(STAT_PCT, 0.21, "pure"), line(STATE, 4.0), line(RESEARCH, 2.0)), 200.0
    )
    assert statutory == pytest.approx(42.0)
    assert {c.tag: c.amount for c in counted} == {STATE: 4.0, RESEARCH: -2.0}


def test_a_cause_filed_as_amount_and_percent_counts_once_as_the_amount():
    _, counted, *_ = counted_lines(table(line(STATE_PCT, 0.05, "pure"), line(STATE, 4.0)), 100.0)
    assert [(c.tag, c.amount, c.from_percent) for c in counted] == [(STATE, 4.0, False)]


def test_a_parent_equal_to_its_sub_lines_holds_them():
    _, counted, _, nested, unmatched = counted_lines(
        table(line(CREDITS, 3.0), line(RESEARCH, 2.0), line(FOREIGN_CREDIT, 1.0)), 100.0
    )
    assert [c.tag for c in counted] == [CREDITS]
    assert (nested, unmatched) == ([FOREIGN_CREDIT, RESEARCH], [])


def test_a_parent_beside_named_sub_lines_counts_with_them():
    _, counted, _, nested, unmatched = counted_lines(
        table(line(CREDITS, 3.0), line(RESEARCH, 2.0)), 100.0
    )
    assert sorted(c.amount for c in counted) == [-3.0, -2.0]
    assert (nested, unmatched) == ([], [CREDITS])  # named, so a double count can be seen


def test_an_unlisted_tag_is_named_and_never_counted():
    tag = "IncomeTaxReconciliationSomethingNew"
    statutory, counted, unsigned, *_ = counted_lines(table(line(STAT, 21.0), line(tag, 9.0)), 100.0)
    assert (statutory, counted, unsigned) == (21.0, [], [tag])


def test_a_credit_line_filed_negative_is_read_both_ways():
    # PG FY2019: "(2.2)%" filed as -0.022 on a credit-balance tag (the #939 analyst)
    deductions = "EffectiveIncomeTaxRateReconciliationDeductions"
    y = year(18.8, line(STAT, 21.0), line(deductions, -0.022, "pure"))
    (only,) = y.lines
    assert only.ambiguous and only.amount == pytest.approx(2.2)  # the taxonomy's reading
    assert y.status == "open" and y.residual == pytest.approx(-4.4)
    assert y.status_other_reading == "closes" and y.residual_other_reading == pytest.approx(0.0)
    plain = year(25.0, line(STAT, 21.0), line(STATE, 4.0))
    assert not plain.lines[0].ambiguous and plain.status_other_reading == plain.status == "closes"


# a year's status


@pytest.mark.parametrize(
    ("tax", "status"),
    [
        (25.0, "closes"),
        (25.0 + CLOSES * 100, "closes"),
        (25.0 - CLOSES * 100, "closes"),
        (25.6, "open"),
        (24.4, "open"),
    ],
)
def test_a_table_closes_within_half_a_point(tax, status):
    y = year(tax, line(STAT, 21.0), line(STATE, 4.0))
    assert y.status == status
    assert y.residual_points == pytest.approx((tax - 25.0) / 100)


def test_a_table_without_a_statutory_line_or_no_table_at_all():
    y = year(25.0, line(STATE, 4.0))
    assert (y.status, y.residual, y.tagged_tax) == ("no_statutory", None, None)
    empty = ReconYear(2019, END, 100.0, 25.0, None, False, None)
    assert empty.status == "no_table"


def test_a_tagged_one_off_and_the_rate_without_it():
    y = year(44.0, line(STAT, 21.0), line(IMPAIRMENT_PCT, 0.2, "Rate"), line(STATE, 3.0))
    assert y.status == "closes"
    assert [o.one_off for o in y.one_offs] == ["impairment"]
    assert y.one_off_points == pytest.approx(0.2)
    assert y.rate_without_one_offs == pytest.approx(0.24)


@given(
    stat=st.floats(1, 50),
    values=st.lists(st.tuples(st.sampled_from([STATE, RESEARCH]), st.floats(-20, 20)), max_size=2),
    rest=st.floats(-30, 30),
)
def test_the_rest_is_the_tax_less_every_signed_line(stat, values, rest):
    unique = dict(values)
    signed = sum(-v if tag == RESEARCH else v for tag, v in unique.items())
    y = year(stat + signed + rest, line(STAT, stat), *(line(t, v) for t, v in unique.items()))
    assert y.residual == pytest.approx(rest, abs=1e-9)
    assume(abs(abs(rest) / 100 - CLOSES) > 1e-9)  # the edge itself is pinned above
    assert (y.status == "closes") == (abs(rest) / 100 < CLOSES)


def test_closing_lists():
    big = year(30.0, line(STAT, 21.0), line(IMPAIRMENT_PCT, 0.02, "pure"))
    small = year(25.5, line(STAT, 21.0), line(STATE, 4.0))
    company = CompanyRecon("TST", AS_OF, [big, small])
    assert [(t, y.fiscal_year) for t, y in largest_rests([company])] == [("TST", 2019)]
    assert largest_rests([company])[0][1] is big
    ((name, _, found),) = tagged_one_offs([company])
    assert (name, found.one_off) == ("TST", "impairment")


# Test Corp: the report reads a run's figures and the table filed with them


def with_table(rows: dict[str, tuple[float, str]], accn_year: int = 2019, filed: str | None = None):
    """Test Corp's company facts plus a reconciliation for FY2019, in the filing that gives the
    FY2019 tax figure (or, with `filed`, a filing of that date)."""
    doc = companyfacts()
    tax_rows = doc["facts"]["us-gaap"]["IncomeTaxExpenseBenefit"]["units"]["USD"]
    fy = [r for r in tax_rows if r["end"] == "2019-12-31" and r["fp"] == "FY"]
    newest = max(fy, key=lambda r: r["filed"])
    for tag, (value, unit) in rows.items():
        row = {
            "start": "2019-01-01",
            "end": "2019-12-31",
            "val": value,
            "form": "10-K",
            "filed": filed or newest["filed"],
            "accn": "0000000123-99-000001" if filed else newest["accn"],
            "fy": accn_year,
            "fp": "FY",
        }
        doc["facts"]["us-gaap"].setdefault(tag, {"units": {}})["units"].setdefault(unit, [])
        doc["facts"]["us-gaap"][tag]["units"][unit].append(row)
    return doc


def report(conn, doc, as_of=AS_OF):
    (c,) = all_recon(conn, as_of, "TST", documents=lambda cik: doc)
    return c


def test_test_corps_table_closes_on_the_runs_figures(company):
    doc = with_table({STAT_PCT: (0.21, "pure"), STATE_PCT: (0.04, "pure")})
    c = report(company, doc)
    y = {y.fiscal_year: y for y in c.years}[2019]
    assert y.status == "closes" and y.same_filing
    assert y.rate == pytest.approx(0.25)
    assert [x.status for x in c.years if x.fiscal_year != 2019] == ["no_table"] * (len(c.years) - 1)


def test_a_table_short_of_the_tax_is_open(company):
    c = report(company, with_table({STAT_PCT: (0.21, "pure")}))
    y = {y.fiscal_year: y for y in c.years}[2019]
    assert y.status == "open"
    assert y.residual_points == pytest.approx(0.04)


def test_a_table_filed_after_the_date_is_not_read(company):
    doc = with_table({STAT_PCT: (0.21, "pure")}, filed="2020-07-15")
    assert {y.status for y in report(company, doc).years} == {"no_table"}
    later = report(company, doc, as_of=date(2020, 12, 31))
    y = {y.fiscal_year: y for y in later.years}[2019]
    assert y.status == "open" and not y.same_filing  # the newest table, not the figure's own


def test_the_tables_reader_and_the_report_agree_on_the_date(company):
    doc = with_table({STAT_PCT: (0.21, "pure")}, filed="2020-07-15")
    assert filed_tables(doc, AS_OF) == {}


def test_lines_and_the_command(company, monkeypatch, capsys):
    import domains.analysis.__main__ as cli
    import domains.analysis.tax_reconciliation as module

    doc = with_table({STAT_PCT: (0.21, "pure"), STATE_PCT: (0.04, "pure")})
    text = lines(report(company, doc))
    assert text[0].startswith("TST   ") and "1 close within 0.5 pts" in text[0]
    assert any(t.startswith("      FY2019  25.0%  closes") for t in text)

    class Same:
        def __enter__(self):
            return company

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(cli, "get_db_connection", lambda: Same())
    monkeypatch.setattr(module, "company_facts_document", lambda cik: doc)
    assert main(["tax-reconciliation", "--ticker", "tst", "--as-of", AS_OF.isoformat()]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith(f"Tax reconciliation as tagged, known on {AS_OF.isoformat()}")
    assert "All companies: 1 of" in "\n".join(out)

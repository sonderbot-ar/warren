"""Backlog #939: how much of each year's tax reconciliation the filings tag."""

from datetime import date

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from domains.analysis.__main__ import main
from domains.analysis.tax_reconciliation import (
    CLOSES,
    LIST_FROM,
    READINGS,
    CompanyRecon,
    FsnYear,
    ReconYear,
    all_fsn,
    all_recon,
    counted_lines,
    fsn_lines,
    largest_rests,
    lines,
    tagged_one_offs,
)
from domains.fundamentals.fsn_tax import PresentedLine, PresentedTable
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


# --- the tables as the filing presents them (backlog #943) ---------------------------------

STD = "us-gaap/2019"
CUSTOM_VERSION = "0000000123-20-000015"
TOTAL_PCT = "EffectiveIncomeTaxRateContinuingOperations"
CUSTOM_TAG = "EffectiveIncomeTaxRateReconciliationTestOneOff"


def pline(tag, value, negating=False, version=STD, label="a line"):
    return PresentedLine(tag, version, label, negating, value)


def ptable(statutory, lines_, kind="amount", total=None, **kw):
    return PresentedTable(
        END, "A-1", "10-K", date(2020, 2, 15), 1, "Income Taxes (Details)", kind, statutory, total,
        tuple(lines_), 0.5, **kw,
    )  # fmt: skip


def fyear(tax, table_, pretax=100.0, period_end=END):
    return FsnYear(2019, period_end, pretax, tax, table_, True)


def test_the_three_readings_of_a_credit_that_the_label_negates():
    # statutory 21 + state 4 - research credit 2 (the label prints it negative; stored positive)
    credit = pline(RESEARCH, 2.0, negating=True)
    y = fyear(23.0, ptable(21.0, [pline(STATE, 4.0), credit]))
    assert READINGS == ("presented", "taxonomy", "as_filed")
    assert y.signed(credit, "presented") == -2.0
    assert y.signed(credit, "taxonomy") == -2.0  # a credit-balance tag: sign -1
    assert y.signed(credit, "as_filed") == 2.0
    assert y.rest("presented") == pytest.approx(0.0)
    assert y.rest("taxonomy") == pytest.approx(0.0)
    assert y.rest("as_filed") == pytest.approx(-4.0)
    assert [y.status(r) for r in READINGS] == ["closes", "closes", "open"]
    assert y.rest_points("as_filed") == pytest.approx(-0.04)


def test_the_taxonomy_signs_a_credit_balance_tag_minus_one_whatever_the_filer_typed():
    y = fyear(25.0, ptable(21.0, []))
    typed_negative = pline(RESEARCH, -2.0)
    assert y.signed(typed_negative, "taxonomy") == 2.0
    assert y.signed(pline(STATE, 4.0), "taxonomy") == 4.0


def test_a_custom_line_makes_the_taxonomy_reading_incomplete():
    custom = pline("OneOffCharge", 10.0, version=CUSTOM_VERSION)
    y = fyear(35.0, ptable(21.0, [pline(STATE, 4.0), custom]))
    assert y.signed(custom, "taxonomy") is None
    assert y.rest("taxonomy") is None and y.rest_points("taxonomy") is None
    assert y.status("taxonomy") == "incomplete"
    assert (y.status("presented"), y.status("as_filed")) == ("closes", "closes")


def test_a_standard_tag_missing_from_the_tag_table_is_incomplete_too():
    y = fyear(25.0, ptable(21.0, [pline("IncomeTaxReconciliationSomethingNew", 4.0)]))
    assert y.status("taxonomy") == "incomplete" and y.status("presented") == "closes"


def test_a_percent_table_is_scaled_by_pretax():
    # (21% + 4% - 1%) of 200 is 48
    credit = pline(RESEARCH, 0.01, negating=True)
    y = fyear(48.0, ptable(0.21, [pline(STATE_PCT, 0.04), credit], kind="percent"), pretax=200.0)
    assert y.scale == 200.0 and y.rate == pytest.approx(0.24)
    assert y.rest("presented") == pytest.approx(0.0)
    assert y.rest_points("presented") == pytest.approx(0.0)
    assert y.status("presented") == "closes"
    assert fyear(48.0, ptable(21.0, [], kind="amount"), pretax=200.0).scale == 1.0
    assert fyear(48.0, None).scale == 1.0


def test_no_table_has_no_rest_and_no_own_total():
    y = fyear(25.0, None)
    assert y.rest("presented") is None and y.status("presented") == "no_table"
    assert not y.adds_up and y.candidates() == []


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
def test_a_presented_table_closes_within_half_a_point_of_the_engines_tax(tax, status):
    y = fyear(tax, ptable(21.0, [pline(STATE, 4.0)]))
    assert y.status("presented") == status
    assert y.rest_points("presented") == pytest.approx((tax - 25.0) / 100)


def test_the_own_total_check_is_the_tables_not_the_engines():
    # adds up to its own total (21 + 4 = 25) but the engine's tax is 30: a base difference
    y = fyear(30.0, ptable(21.0, [pline(STATE, 4.0)], total=25.0))
    assert y.adds_up and y.status("presented") == "open"
    # tolerance 0.5: 0.5 off is inside, 0.6 off is not
    assert fyear(25.0, ptable(21.0, [pline(STATE, 4.0)], total=25.5)).adds_up
    assert not fyear(25.0, ptable(21.0, [pline(STATE, 4.0)], total=25.6)).adds_up
    assert not fyear(25.0, ptable(21.0, [pline(STATE, 4.0)])).adds_up  # no total line


@pytest.mark.parametrize(
    ("end", "new"),
    [
        (date(2025, 12, 31), True),
        (date(2025, 9, 27), False),
        (date(2026, 1, 31), True),
        (date(2024, 12, 31), False),
    ],
)
def test_the_first_tables_under_asu_2023_09(end, new):
    assert fyear(25.0, None, period_end=end).asu_2023_09 is new


def test_candidates_are_custom_lines_and_one_off_roles_from_the_list_margin():
    custom = pline("OneOffCharge", 0.02, version=CUSTOM_VERSION, label="State Aid")
    tiny_custom = pline("TinyCharge", 0.005, version=CUSTOM_VERSION)
    impairment = pline(IMPAIRMENT_PCT, 0.03)
    small_impairment = pline(IMPAIRMENT_PCT, 0.005)
    plain = pline(STATE_PCT, 0.09)  # standard, no one-off role: never a candidate
    y = fyear(
        40.0,
        ptable(0.21, [custom, tiny_custom, impairment, small_impairment, plain], kind="percent"),
    )
    found = [(line.tag, round(share, 6), why) for line, share, why in y.candidates()]
    assert found == [("OneOffCharge", 0.02, "custom"), (IMPAIRMENT_PCT, 0.03, "one_off:impairment")]
    assert LIST_FROM == 0.01


def test_a_candidate_is_listed_from_one_point_and_not_below():
    on = pline("OnTheEdge", 1.0, version=CUSTOM_VERSION)
    under = pline("UnderTheEdge", 0.99, version=CUSTOM_VERSION)
    y = fyear(25.0, ptable(21.0, [on, under]))
    assert [line.tag for line, _, _ in y.candidates()] == ["OnTheEdge"]


def test_a_candidate_share_is_as_printed_and_of_pretax():
    credit = pline("OneOffCredit", 5.0, negating=True, version=CUSTOM_VERSION)
    (found,) = fyear(16.0, ptable(21.0, [credit])).candidates()
    assert found[1] == pytest.approx(-0.05)
    # a percent table: 3% of 200 pretax is 3 points of... 3% of pretax
    pct = pline(IMPAIRMENT_PCT, 0.03)
    (found,) = fyear(27.0, ptable(0.21, [pct], kind="percent"), pretax=200.0).candidates()
    assert found[1] == pytest.approx(0.03) and found[2] == "one_off:impairment"


@given(
    kind=st.sampled_from(["amount", "percent"]),
    statutory=st.floats(0, 50),
    values=st.lists(st.tuples(st.floats(-30, 30), st.booleans()), max_size=6),
    pretax=st.floats(50, 500),
    tax=st.floats(0, 200),
)
def test_the_presented_rest_is_the_tax_less_the_statutory_and_printed_lines(
    kind, statutory, values, pretax, tax
):
    items = [pline(STATE, v, negating=n) for v, n in values]
    table_ = ptable(statutory, items, kind=kind)
    y = fyear(tax, table_, pretax=pretax)
    scale = pretax if kind == "percent" else 1.0
    printed = sum(-v if n else v for v, n in values)
    expected = tax - (statutory + printed) * scale
    assert y.rest("presented") == pytest.approx(expected, abs=1e-6)
    assert y.rest_points("presented") == pytest.approx(expected / pretax, abs=1e-9)
    assert table_.presented_sum == pytest.approx(statutory + printed, abs=1e-9)


# the command on Test Corp: FY2019 pretax 109.128, tax 27.282 (25%)

TAX_FILING = "0000000123-20-000015"


def tst_files(*tags_values, filed="20200215"):
    """One FSN file with a percent table for Test Corp's FY2019 in the filing of its tax figure."""
    from tests.fundamentals.test_fsn_tax import Build

    b = Build()
    adsh = b.filing(TAX_FILING, filed, cik="123")
    specs = (
        [(STAT_PCT, False, STD)] + [spec[:3] for spec in tags_values] + [(TOTAL_PCT, False, STD)]
    )
    b.report(adsh, 3, "Income Taxes (Details)", *specs)
    for tag, value, version in [(STAT_PCT, 0.21, STD)] + [
        (spec[0], spec[3], spec[2]) for spec in tags_values
    ]:
        b.num(adsh, tag, value, version=version, ddate="20191231", uom="pure", dcml="3")
    total = 0.21 + sum(spec[3] for spec in tags_values)
    b.num(adsh, TOTAL_PCT, total, version=STD, ddate="20191231", uom="pure", dcml="3")
    return [b.build()]


class Same:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *exc):
        return False


def test_the_report_reads_test_corps_presented_table(company):
    files = tst_files((STATE_PCT, False, STD, 0.04))
    (c,) = all_fsn(company, AS_OF, "TST", files)
    y = {y.fiscal_year: y for y in c.years}[2019]
    assert y.table is not None and y.same_filing and y.adds_up
    assert [y.status(r) for r in READINGS] == ["closes"] * 3
    assert c.count("closes") == 1 and c.count("no_table") == len(c.years) - 1
    text = fsn_lines(c)
    assert text[0].startswith("TST   ") and "presented 1, taxonomy 1, as_filed 1" in text[0]
    assert any("percent table, 10-K 2020-02-15 (the tax figure's filing)" in t for t in text)


def test_a_table_from_a_filing_after_as_of_is_not_read(company):
    files = tst_files((STATE_PCT, False, STD, 0.04), filed="20200715")
    (c,) = all_fsn(company, AS_OF, "TST", files)
    assert c.count("no_table") == len(c.years)
    (later,) = all_fsn(company, date(2020, 12, 31), "TST", files)
    assert {y.fiscal_year: y for y in later.years}[2019].status("presented") == "closes"


def test_the_fsn_command(company, monkeypatch, capsys):
    import domains.analysis.__main__ as cli
    import domains.fundamentals.fsn_tax as fsn_tax

    files = tst_files(
        (STATE_PCT, False, STD, 0.01), (CUSTOM_TAG, False, CUSTOM_VERSION, 0.03)
    )  # fmt: skip
    monkeypatch.setattr(cli, "get_db_connection", lambda: Same(company))
    monkeypatch.setattr(fsn_tax, "load_cached", lambda: files)
    argv = ["tax-reconciliation", "--source", "fsn", "--ticker", "tst"]
    assert main([*argv, "--as-of", AS_OF.isoformat()]) == 0
    out = capsys.readouterr().out.splitlines()
    text = "\n".join(out)
    assert out[0] == (
        "Tax reconciliation as the 10-K presents it (SEC notes data sets, 1 files), known on "
        f"{AS_OF.isoformat()}; a year closes within 0.5 pts of the engine's tax"
    )
    (fy,) = [t for t in out if t.startswith("      FY2019")]
    assert (
        "percent table, 10-K 2020-02-15 (the tax figure's filing), adds up to its own total" in fy
    )
    assert "presented closes +0.0" in fy and "taxonomy incomplete n/a" in fy
    assert "as_filed closes +0.0" in fy
    assert f"[custom +3.0: {CUSTOM_TAG} label]" in fy
    assert (
        "All companies, 6 profitable years, close: presented 1 of 6, taxonomy 0 of 6, "
        "as_filed 1 of 6; 1 add up to their own total as printed; 5 without a table; "
        "0 read from another filing's table; 0 ambiguous; 0 two-axis values"
    ) in text
    assert "Close as printed on both checks (own total and the engine's tax): 1" in text
    assert "Under ASU 2023-09 (years from 2024-12-16): 0 of 0 close as printed" in text
    assert "before it: 1 of 6, 1" in text
    assert "close as printed on both checks" in text and "1 of 3 close" in text
    assert "Candidate lines (custom tags or one-off roles, from 1 pt):" in text
    (candidate,) = [t for t in out if t.startswith("      TST")]
    assert "FY2019" in candidate and "25.0%" in candidate and "custom +3.0 pts" in candidate
    assert f"({CUSTOM_TAG})" in candidate


def test_the_fsn_command_without_cached_files_says_how_to_fetch(company, monkeypatch, capsys):
    import domains.analysis.__main__ as cli
    import domains.fundamentals.fsn_tax as fsn_tax

    monkeypatch.setattr(cli, "get_db_connection", lambda: Same(company))
    monkeypatch.setattr(fsn_tax, "load_cached", lambda: [])
    assert main(["tax-reconciliation", "--source", "fsn", "--as-of", AS_OF.isoformat()]) == 1
    assert capsys.readouterr().out.strip() == (
        "no tax tables fetched: run python -m domains.fundamentals tax-tables fetch"
    )


def test_the_default_source_stays_company_facts(company, monkeypatch, capsys):
    import domains.analysis.__main__ as cli
    import domains.analysis.tax_reconciliation as module

    doc = with_table({STAT_PCT: (0.21, "pure"), STATE_PCT: (0.04, "pure")})
    monkeypatch.setattr(cli, "get_db_connection", lambda: Same(company))
    monkeypatch.setattr(module, "company_facts_document", lambda cik: doc)
    assert main(["tax-reconciliation", "--ticker", "tst", "--as-of", AS_OF.isoformat()]) == 0
    assert capsys.readouterr().out.startswith("Tax reconciliation as tagged, known on")
    with pytest.raises(SystemExit):
        main(["tax-reconciliation", "--source", "nonsense"])

"""Backlog #939: the income tax reconciliation a 10-K files, read from company facts."""

from datetime import date

import pytest

from domains.fundamentals.tax_reconciliation import (
    ONE_OFF_KINDS,
    TaxReconciliationError,
    cause,
    company_facts_document,
    filed_tables,
    load_tags,
)

STAT = "IncomeTaxReconciliationIncomeTaxExpenseBenefitAtFederalStatutoryIncomeTaxRate"
STAT_PCT = "EffectiveIncomeTaxRateReconciliationAtFederalStatutoryIncomeTaxRate"
STATE = "IncomeTaxReconciliationStateAndLocalIncomeTaxes"
RESEARCH = "IncomeTaxReconciliationTaxCreditsResearch"


def fact(val, end="2019-12-31", start="2019-01-01", form="10-K", filed="2020-02-15", accn="A-1"):
    return {"start": start, "end": end, "val": val, "form": form, "filed": filed, "accn": accn}


def document(rows: dict[str, list[dict]], unit="USD") -> dict:
    return {"facts": {"us-gaap": {tag: {"units": {unit: r}} for tag, r in rows.items()}}}


# the tag table


def test_every_row_of_the_tag_table_loads():
    rules = load_tags()
    assert len(rules) == 73
    assert {r.tag for r in rules.values() if r.role == "statutory"} == {STAT, STAT_PCT}
    assert {r.one_off for r in rules.values()} - {None} == set(ONE_OFF_KINDS)


def test_signs_follow_the_taxonomy():
    rules = load_tags()
    assert rules[STATE].sign == 1  # a state tax raises the tax: debit
    assert rules[RESEARCH].sign == -1  # a credit lowers it, though filed positive
    assert rules["IncomeTaxReconciliationDeductionsQualifiedProductionActivities"].sign == -1
    assert rules["EffectiveIncomeTaxRateReconciliationFdiiAmount"].sign == -1


def test_a_percent_tag_takes_its_amount_twins_sign():
    rules = load_tags()
    twins = [r for r in rules.values() if r.balance_from.startswith("twin:")]
    assert twins
    for rule in twins:
        twin = rules.get(rule.balance_from.removeprefix("twin:"))
        if twin is not None:  # a twin the universe's filings never use is not in the table
            assert twin.balance == rule.balance, rule.tag
        assert rule.kind == "percent"


def test_both_forms_of_a_line_share_its_cause():
    assert cause("EffectiveIncomeTaxRateReconciliationTaxCreditsResearch") == cause(RESEARCH)
    assert cause("EffectiveIncomeTaxRateReconciliationFdiiAmount") == cause(
        "EffectiveIncomeTaxRateReconciliationFdiiPercent"
    )
    assert load_tags()[STAT].cause == load_tags()[STAT_PCT].cause == "statutory"


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("Revenues,amount,debit,table,line", "not a tax reconciliation tag"),
        (f"{STATE},share,debit,table,line", "kind"),
        (f"{STATE},amount,up,table,line", "balance"),
        (f"{STATE},amount,debit,,line", "where its balance came from"),
        (f"{STATE},amount,debit,table,one_off:weather", "role"),
    ],
)
def test_a_malformed_tag_table_is_refused(tmp_path, row, message):
    path = tmp_path / "tags.csv"
    path.write_text("tag,kind,balance,balance_from,role\n" + row + "\n")
    with pytest.raises(TaxReconciliationError, match=message):
        load_tags(path)


def test_a_tag_listed_twice_is_refused(tmp_path):
    path = tmp_path / "tags.csv"
    row = f"{STATE},amount,debit,table,line\n"
    path.write_text("tag,kind,balance,balance_from,role\n" + row + row)
    with pytest.raises(TaxReconciliationError, match="listed twice"):
        load_tags(path)


# reading a company facts document


def test_tables_are_point_in_time_and_full_years_only():
    doc = document(
        {
            STAT: [
                fact(21.0),
                fact(22.0, accn="A-2", filed="2021-02-15"),  # filed after the date
                fact(5.0, start="2019-10-01", accn="Q-1"),  # a quarter
                fact(6.0, form="10-Q", accn="Q-2"),  # a 10-Q
                fact(7.0, form="8-K", accn="E-1"),  # an 8-K
            ],
        }
    )
    tables = filed_tables(doc, date(2020, 6, 30))
    ((end, found),) = tables.items()
    assert end == date(2019, 12, 31)
    assert [(t.accession_no, [x.value for x in t.lines]) for t in found] == [("A-1", [21.0])]


def test_a_53_week_year_is_a_full_year():
    doc = document({STAT: [fact(21.0, start="2019-01-01", end="2020-01-05")]})
    assert list(filed_tables(doc, date(2020, 6, 30))) == [date(2020, 1, 5)]


def test_tables_are_grouped_by_filing_oldest_first():
    doc = document(
        {
            STAT: [fact(21.0, accn="A-2", filed="2021-02-15"), fact(20.0)],
            STATE: [fact(4.0, accn="A-2", filed="2021-02-15"), fact(3.0)],
        }
    )
    (found,) = filed_tables(doc, date(2021, 6, 30)).values()
    assert [t.accession_no for t in found] == ["A-1", "A-2"]
    assert [x.tag for x in found[1].lines] == [STAT, STATE]  # by tag
    assert found[1].filed_at == date(2021, 2, 15)


def test_a_tag_the_table_does_not_list_has_no_rule():
    tag = "IncomeTaxReconciliationSomethingNew"
    (found,) = filed_tables(document({tag: [fact(1.0)]}), date(2020, 6, 30)).values()
    assert found[0].lines[0].rule is None


def test_a_percent_line_is_read_as_a_share():
    doc = document({STAT_PCT: [fact(0.21)]}, unit="pure")
    (found,) = filed_tables(doc, date(2020, 6, 30)).values()
    assert found[0].lines[0].percent
    doc = document({STAT_PCT: [fact(0.21)]}, unit="Rate")
    (found,) = filed_tables(doc, date(2020, 6, 30)).values()
    assert found[0].lines[0].percent


def test_a_linked_successors_filings_are_merged(monkeypatch):
    from domains.fundamentals import universe

    old = document({STAT: [fact(21.0)]})
    new = document({STAT: [fact(22.0, end="2026-12-31", start="2026-01-01", filed="2027-02-15")]})

    class Client:
        def get_company_facts(self, cik, refresh=False):
            return new if cik == "0000000002" else old

    company = universe.UniverseCompany(
        "XYZ",
        cik="0000000001",
        history_ends=date(2026, 8, 3),
        successor_cik="0000000002",
        successor_linked=True,
    )
    monkeypatch.setattr(universe, "load_universe", lambda: [company])
    merged = company_facts_document("0000000001", client=Client())  # type: ignore[arg-type]
    rows = merged["facts"]["us-gaap"][STAT]["units"]["USD"]
    assert sorted(r["val"] for r in rows) == [21.0, 22.0]
    # another company's document is read as it is
    assert company_facts_document("0000000003", client=Client()) is old  # type: ignore[arg-type]

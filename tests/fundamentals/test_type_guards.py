"""The guards the wider type check added to `domains/fundamentals` (backlog #917 part 3): each
names what is missing instead of failing later on `None`."""

from datetime import date

import pytest

from domains.fundamentals import facts, quality, revenue_parts
from domains.fundamentals.schemas import Fact


def _fact(**update) -> Fact:
    base = {
        "canonical_name": "revenue",
        "xbrl_concept": "us-gaap:Revenues",
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 3, 31),
        "fiscal_year": 2024,
        "fiscal_period": "Q1",
        "value": 100.0,
        "unit": "USD",
        "accession_no": "0000000000-24-000001",
        "filed_at": date(2024, 5, 1),
    }
    return Fact(**{**base, **update})


def test_a_reported_fact_names_its_own_filing():
    assert facts._sources(_fact()) == ["0000000000-24-000001"]


def test_a_derived_fact_names_its_inputs():
    derived = _fact(accession_no=None, derived=True, inputs=["a", "b"])
    assert facts._sources(derived) == ["a", "b"]


def test_a_fact_with_neither_inputs_nor_accession_is_named():
    with pytest.raises(ValueError, match="revenue 2024-03-31 has neither inputs nor an accession"):
        facts._sources(_fact(accession_no=None))


def test_filing_dates_default_to_none():
    dates = facts.FilingDates()
    assert dict(dates) == {} and dates.later == frozenset()


def test_lease_inclusive_reads_none_as_false():
    assert facts.lease_inclusive(None) is False
    assert facts.lease_inclusive(_fact(xbrl_concept="us-gaap:FinanceLeaseLiability")) is True


def test_a_kept_line_needs_a_kept_quarter():
    with pytest.raises(ValueError, match="was not kept on its own tag"):
        quality._kept_line(_fact())


def test_a_derived_part_needs_its_filing():
    with pytest.raises(ValueError, match="has no filing to name"):
        revenue_parts._filing_dict(None, "0000320193")


def test_a_view_that_was_not_derived_has_no_cutoff():
    view = revenue_parts.AxisView("ProductOrService", "us-gaap:Revenues", None, -6, {}, None)
    with pytest.raises(ValueError, match="ProductOrService split was not derived"):
        revenue_parts._cutoff(view)


def test_parse_segments_keeps_pairs():
    assert revenue_parts.parse_segments("A=x;B=y=z;junk;") == [("A", "x"), ("B", "y=z")]

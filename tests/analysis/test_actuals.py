"""The actuals reader the AI's proposals and the harness share (backlog #751, Step 2)."""

from datetime import date

import pytest

from domains.analysis import actuals
from domains.analysis.actuals import ActualsError, ebit_alternative, first_reported
from domains.evaluation import harness
from domains.evaluation.harness import EvaluationError
from domains.fundamentals.schemas import Fact


def fact(name: str, value: float, filed: date = date(2021, 5, 1)) -> Fact:
    return Fact(
        canonical_name=name, xbrl_concept=f"us-gaap:{name}", period_start=date(2021, 1, 1),
        period_end=date(2021, 3, 31), fiscal_year=2021, fiscal_period="Q1", value=value,
        unit="USD", accession_no="0000000000-21-000001", filed_at=filed,
    )  # fmt: skip


def facts(*rows: Fact) -> dict[tuple, Fact]:
    return {(f.canonical_name, f.fiscal_year, f.fiscal_period): f for f in rows}


def test_a_quarter_not_reported_yet_is_none():
    assert first_reported(facts(fact("operating_income", 5.0)), 2021, 1, 0) is None


def test_ebit_is_the_runs_own_alternative():
    rows = facts(
        fact("revenue", 100.0),
        fact("operating_income", 9.0),
        fact("pretax_income", 7.0, date(2021, 5, 3)),
        fact("interest_expense", 1.5),
    )
    primary = first_reported(rows, 2021, 1, 0)
    assert primary.ebit == 9.0 and primary.filed_at == date(2021, 5, 1)
    fallback = first_reported(rows, 2021, 1, 1)
    assert fallback.ebit == 8.5 and fallback.filed_at == date(2021, 5, 3)
    assert [f.canonical_name for f in fallback.ebit_facts] == ["pretax_income", "interest_expense"]


def test_reported_only_under_another_definition_fails_naming_it():
    rows = facts(fact("revenue", 100.0), fact("operating_income", 9.0))
    with pytest.raises(ActualsError, match=r"FY2021Q1 .* is reported only as operating_income"):
        first_reported(rows, 2021, 1, 1)
    with pytest.raises(ActualsError, match="is not reported"):
        first_reported(facts(fact("revenue", 100.0)), 2021, 1, 0)


def test_the_ebit_alternative_from_a_method():
    assert ebit_alternative("operating_income: us-gaap:OperatingIncomeLoss") == 0
    assert ebit_alternative("fallback: pretax_income + interest_expense = 7 + 1.5") == 1
    with pytest.raises(ActualsError, match="unrecognised EBIT method"):
        ebit_alternative("fallback: revenue + cogs = 1 + 2")


def test_the_harness_keeps_its_own_error_with_the_same_message():
    rows = facts(fact("revenue", 100.0), fact("operating_income", 9.0))
    with pytest.raises(ActualsError) as engine:
        first_reported(rows, 2021, 1, 1)
    with pytest.raises(EvaluationError) as scorer:
        harness.first_reported(rows, 2021, 1, 1)
    assert str(scorer.value) == str(engine.value)
    assert not isinstance(scorer.value, ActualsError)
    with pytest.raises(EvaluationError, match="unrecognised EBIT method"):
        harness._alternative("fallback: revenue + cogs = 1 + 2")
    assert harness.first_reported(rows, 2021, 1, 0) == first_reported(rows, 2021, 1, 0)


def test_the_harness_names_are_the_engines():
    assert harness.ITEMS is actuals.ITEMS
    assert harness.Actual is actuals.Actual
    assert harness.label is actuals.label

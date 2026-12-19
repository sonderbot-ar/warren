"""Backlog #405: where the tax rate's year screen fires, and where it comes close."""

from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domains.analysis import math_engine
from domains.analysis.__main__ import main
from domains.analysis.tax_screen import (
    NEAR_BOUND,
    CompanyTaxYears,
    TaxYear,
    _windows,
    all_tax_years,
    closest_to_bound,
    largest_gaps,
    lines,
    near_bound,
)
from tests.analysis.conftest import AS_OF, CHOICES, TAX_YEARS
from tests.analysis.test_loss_year_tax import years_set

LOW, HIGH = math_engine.TAX_RATE_BOUNDS
REVENUE = 1000.0


def year(fy: int, rate: float | None, pretax: float = 100.0) -> TaxYear:
    """A year with its own rate (None: a loss of `pretax`, with no tax)."""
    if rate is None:
        return TaxYear(fy, -pretax, 0.0, REVENUE)
    return TaxYear(fy, pretax, rate * pretax, REVENUE)


def company_of(*years: TaxYear) -> CompanyTaxYears:
    ys = list(years)
    return CompanyTaxYears("TST", AS_OF, ys, [], _windows(ys))


@pytest.mark.parametrize(
    ("rate", "kind"),
    [
        (None, "loss"),
        (-0.01, "outside"),
        (LOW, "near_bound"),
        (LOW + NEAR_BOUND, "near_bound"),
        (0.0501, "inside"),
        (0.25, "inside"),
        (0.4499, "inside"),
        (HIGH - NEAR_BOUND, "near_bound"),
        (HIGH, "near_bound"),
        (0.5001, "outside"),
        (1.381, "outside"),
    ],
)
def test_each_year_is_sorted_by_its_own_rate(rate, kind):
    assert year(2019, rate).kind == kind


def test_a_zero_pretax_year_is_a_loss_year_as_the_engine_reads_it():
    assert TaxYear(2019, 0.0, 5.0, REVENUE).kind == "loss"
    assert TaxYear(2019, 0.0, 5.0, REVENUE).rate is None


@given(st.floats(min_value=-2, max_value=2, allow_nan=False))
def test_the_report_agrees_with_the_engine_on_what_is_left_out(rate):
    """`outside` is exactly what `math_engine.tax_years` leaves out of a window whose other
    years are ordinary, and a near-bound year is always kept."""
    window = {2017: (100.0, 25.0), 2018: (100.0, 25.0), 2019: (100.0, rate * 100.0)}
    kept = math_engine.tax_years(window).kept
    kind = year(2019, rate).kind
    assert (2019 not in kept) == (kind == "outside")
    assert near_bound(rate) == (kind == "near_bound")


def test_a_window_keeping_a_near_bound_year_shows_the_rate_without_it():
    c = company_of(year(2017, 0.20), year(2018, 0.22), year(2019, 0.48), year(2020, 0.21))
    assert [(w.years, w.near) for w in c.windows] == [
        ((2017, 2018, 2019), (2019,)),
        ((2018, 2019, 2020), (2019,)),
    ]
    first = c.windows[0]
    assert first.rate_today == pytest.approx((20 + 22 + 48) / 300)
    assert first.rate_without_near == pytest.approx((20 + 22) / 200)


def test_a_window_without_a_near_bound_year_is_not_listed():
    c = company_of(year(2017, 0.20), year(2018, 0.92), year(2019, 0.21))
    assert c.windows == []  # the outside year is the screen's, not a near miss


def test_a_window_whose_only_kept_years_are_near_a_bound_has_no_rate_without_them():
    c = company_of(year(2017, None), year(2018, 0.47), year(2019, 0.49))
    (w,) = c.windows
    assert w.near == (2018, 2019)
    assert w.rate_without_near is None


def test_a_gap_in_the_years_breaks_a_window():
    c = company_of(year(2016, 0.48), year(2017, 0.20), year(2019, 0.21), year(2020, 0.22))
    assert c.windows == []


def test_a_window_on_the_statutory_rate_is_not_listed():
    # pretax 1 on revenue 1000 a year: below the floor, so the run reads the statutory rate
    tiny = [TaxYear(y, 1.0, 0.48, REVENUE) for y in (2017, 2018, 2019)]
    assert math_engine.uses_statutory_tax(3.0, 3 * REVENUE)
    assert company_of(*tiny).windows == []


def test_the_distance_from_the_median_leaves_the_year_itself_out():
    c = company_of(year(2017, 0.20), year(2018, 0.22), year(2019, 0.34), year(2020, 0.92))
    # the outside year is in no median; FY2019 is read against FY2017 and FY2018 only
    assert c.median == pytest.approx(0.22)
    assert c.from_median(c.years[2]) == pytest.approx(0.34 - 0.21)
    assert c.from_median(c.years[3]) == pytest.approx(0.92 - 0.22)
    assert largest_gaps([c])[0][1].fiscal_year == 2019  # inside years only
    assert [g[1].fiscal_year for g in largest_gaps([c])] == [2019, 2017, 2018]


def test_the_earlier_years_median_reads_only_years_filed_before():
    c = company_of(year(2016, 0.35), year(2017, 0.33), year(2018, 0.20), year(2019, 0.21))
    assert c.from_prior_median(c.years[0]) is None  # no earlier year
    assert c.from_prior_median(c.years[2]) == pytest.approx(0.20 - 0.34)
    assert c.from_prior_median(c.years[3]) == pytest.approx(0.21 - 0.33)
    # the other years' median looks ahead: FY2016 against FY2017-FY2019
    assert c.from_median(c.years[0]) == pytest.approx(0.35 - 0.21)
    assert [g[1].fiscal_year for g in largest_gaps([c], n=2, prior=True)] == [2018, 2019]


def test_a_loss_year_has_no_distance_and_a_lone_year_no_median():
    c = company_of(year(2017, None), year(2018, 0.25))
    assert c.from_median(c.years[0]) is None
    assert c.from_median(c.years[1]) is None
    assert company_of(year(2017, None)).median is None


def test_the_years_closest_to_a_bound_are_listed_by_distance():
    a = company_of(year(2017, 0.43), year(2018, 0.25), year(2019, 0.92))
    b = company_of(year(2017, 0.07), year(2018, None))
    found = [(t, y.fiscal_year, round(d, 4)) for t, y, d in closest_to_bound([a, b], n=3)]
    assert found == [("TST", 2017, 0.07), ("TST", 2017, 0.07), ("TST", 2018, 0.25)]


def test_a_company_whose_normal_rate_sits_near_a_bound_is_a_flip_risk():
    assert company_of(year(2017, 0.03), year(2018, 0.04), year(2019, 0.06)).flip_risk
    assert not company_of(year(2017, 0.20), year(2018, 0.21), year(2019, 0.48)).flip_risk
    assert not company_of(year(2017, None)).flip_risk


def test_lines_name_every_year_that_is_not_plainly_inside():
    c = company_of(year(2016, None), year(2017, 0.20), year(2018, 0.92), year(2019, 0.48))
    text = lines(c)
    assert text[0] == "TST   FY2016-FY2019, 4 years, median own rate 34.0%"
    assert text[1] == "      FY2016    loss  loss"
    assert text[2] == "      FY2018   92.0%  outside, +58.0 pts from the others' median"
    assert text[3] == "      FY2019   48.0%  near_bound, +28.0 pts from the others' median"
    assert "FY2017" not in "".join(text[1:4])
    assert text[4] == (
        "      window FY2017-FY2019 keeps FY2019 near a bound: 34.0% today, 20.0% without it"
    )


# Test Corp: the report reads the same figures a run reads, as known on the date


def test_the_report_reads_the_years_a_run_reads(company, tax_years):
    (c,) = all_tax_years(company, AS_OF, "TST")
    by_year = {y.fiscal_year: y for y in c.years}
    for fy in TAX_YEARS:
        assert (by_year[fy].pretax, by_year[fy].tax) == pytest.approx(tax_years[fy])
    run = math_engine.build_inputs(company, "TST", AS_OF, choices=CHOICES, today=AS_OF)
    assert by_year[2019].revenue == pytest.approx(run.value_of("history:revenue", "FY2019"))
    assert all(y.kind == "inside" for y in c.years)
    assert c.windows == []
    assert not c.flip_risk


def test_a_near_bound_year_in_the_filings_is_listed(make_company, tax_years):
    p19, _ = tax_years[2019]
    conn = make_company(years_set({2019: (p19, 0.47 * p19)}))
    (c,) = all_tax_years(conn, AS_OF, "TST")
    assert {y.fiscal_year: y.kind for y in c.years}[2019] == "near_bound"
    assert [w.near for w in c.windows] == [(2019,)]
    # the run still reads FY2019 (inside the bounds): the report only shows it
    run = math_engine.build_inputs(conn, "TST", AS_OF, choices=CHOICES, today=AS_OF)
    assert not {"tax_rate_outside_year_left_out"} & {n.code for n in run.notes}


def test_a_year_filed_after_the_date_is_not_read(company):
    (now,) = all_tax_years(company, AS_OF, "TST")
    (before,) = all_tax_years(company, date(2019, 6, 30), "TST")
    assert max(y.fiscal_year for y in before.years) < max(y.fiscal_year for y in now.years)


def test_the_command_prints_the_report(company, monkeypatch, capsys):
    import domains.analysis.__main__ as cli

    class Same:
        def __enter__(self):
            return company

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(cli, "get_db_connection", lambda: Same())
    assert main(["tax-screen", "--ticker", "tst", "--as-of", AS_OF.isoformat()]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == (
        f"Tax rate year screen as known on {AS_OF.isoformat()} "
        "(near a bound: inside the bounds, within 5 points of one)"
    )
    assert out[1].startswith("TST   FY")
    assert "Inside years furthest from their company's other years' median:" in out
    assert "Inside years closest to a bound:" in out

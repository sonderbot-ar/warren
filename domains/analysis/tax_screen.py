"""Where the tax rate's year screen fires, and where it comes close (backlog #405).

Since #400 a profitable year whose own tax rate (its tax / its pretax) is outside
`TAX_RATE_BOUNDS` (0% to 50%) is left out of the three-year tax rate. The #400 review found three
gaps the fixed screen does not close: a one-off inside the bounds passes through, the cut-off is
sharp, and a filer whose normal rate sits near a bound could see ordinary years flip in and out.
This report measures all three on the filings, as known on `as_of`, for every fiscal year Warren
can read:

- each profitable year's own rate, whether the screen leaves it out (`outside`), whether it sits
  within `NEAR_BOUND` of a bound and stays in (`near_bound`), and its distance from the
  company's own median rate over its other profitable inside years (shown, never judged: a
  relative screen would need a constant with a source, #405);
- for every three-year window (the run's `HISTORY_YEARS`) that keeps a near-bound year, the rate
  the run reads today and the rate without that year, so a reader sees what the sharp cut-off
  is worth;
- whether a company's own median rate is itself within `NEAR_BOUND` of a bound (the flip case).

Read-only and point-in-time: every figure is one public on `as_of`, read through the engine's own
`load_history` and `resolve`, so the years are exactly the ones a run would read. For the engine
team's measurements, not for the app. Nothing is stored and no rule changes.
"""

import sqlite3
import statistics
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date

from domains.analysis.math_engine import (
    HISTORY_YEARS,
    TAX_RATE_BOUNDS,
    EngineError,
    load_history,
    resolve,
    tax_years,
    uses_statutory_tax,
)

# The issue's own margin ("years within 5 points of either bound"), for this report only: it
# chooses which years are listed, never which years a run reads.
NEAR_BOUND = 0.05


@dataclass(frozen=True)
class TaxYear:
    fiscal_year: int
    pretax: float
    tax: float
    revenue: float

    @property
    def rate(self) -> float | None:
        """The year's own rate; None for a loss year (pretax ≤ 0), which #393 leaves out."""
        return self.tax / self.pretax if self.pretax > 0 else None

    @property
    def kind(self) -> str:
        """`loss`, `outside` (outside the bounds: left out unless every profitable year of a
        window is), `near_bound` (inside, within `NEAR_BOUND` of a bound) or `inside`."""
        rate = self.rate
        if rate is None:
            return "loss"
        if not inside(rate):
            return "outside"
        return "near_bound" if near_bound(rate) else "inside"


def inside(rate: float) -> bool:
    low, high = TAX_RATE_BOUNDS
    return low <= rate <= high


def near_bound(rate: float) -> bool:
    """Inside the bounds and within `NEAR_BOUND` of one of them (both ends included)."""
    low, high = TAX_RATE_BOUNDS
    return inside(rate) and (rate <= low + NEAR_BOUND or rate >= high - NEAR_BOUND)


@dataclass(frozen=True)
class Window:
    """A three-year window that keeps a near-bound year: the rate a run reads today (`tax_years`,
    before the clip) and the rate if the near-bound years were left out too."""

    years: tuple[int, ...]
    near: tuple[int, ...]
    rate_today: float
    rate_without_near: float | None  # None when the near-bound years are all it keeps


@dataclass(frozen=True)
class CompanyTaxYears:
    ticker: str
    as_of: date
    years: list[TaxYear]
    unreadable: list[int]  # fiscal years with revenue but no pretax or tax Warren can read
    windows: list[Window]

    @property
    def median(self) -> float | None:
        """The median own rate over profitable years inside the bounds; None with none."""
        rates = [y.rate for y in self.years if y.rate is not None and inside(y.rate)]
        return statistics.median(rates) if rates else None

    def from_median(self, year: TaxYear) -> float | None:
        """A profitable year's own rate less the median of the company's *other* profitable
        inside years (so a one-off does not pull its own yardstick); None for a loss year or
        when no other year is inside."""
        if year.rate is None:
            return None
        others = [
            y.rate
            for y in self.years
            if y.fiscal_year != year.fiscal_year and y.rate is not None and inside(y.rate)
        ]
        return year.rate - statistics.median(others) if others else None

    def from_prior_median(self, year: TaxYear) -> float | None:
        """A profitable year's own rate less the median of the company's *earlier* profitable
        inside years: what a screen could have known when the year was filed (the #405 analyst:
        the other years' median looks ahead, so a later regime makes earlier years look odd).
        None for a loss year or when no earlier year is inside."""
        if year.rate is None:
            return None
        earlier = [
            y.rate
            for y in self.years
            if y.fiscal_year < year.fiscal_year and y.rate is not None and inside(y.rate)
        ]
        return year.rate - statistics.median(earlier) if earlier else None

    @property
    def flip_risk(self) -> bool:
        """The company's own median rate is within `NEAR_BOUND` of a bound: an ordinary year
        could cross it and be left out on the bound, not on its profits (#405's third gap)."""
        median = self.median
        return median is not None and near_bound(median)


def company_tax_years(
    conn: sqlite3.Connection, ticker: str, cik: str, as_of: date
) -> CompanyTaxYears:
    history = load_history(conn, cik, as_of)
    years: list[TaxYear] = []
    unreadable: list[int] = []
    revenue_years = sorted({y for (name, y) in history.annual if name == "revenue"})
    for fiscal_year in revenue_years:
        get = history.year(fiscal_year)
        where = f"FY{fiscal_year}"
        try:
            pretax = resolve("pretax", get, where).value
            tax = resolve("tax", get, where).value
            revenue = resolve("revenue", get, where).value
        except EngineError:
            unreadable.append(fiscal_year)
            continue
        years.append(TaxYear(fiscal_year, pretax, tax, revenue))
    return CompanyTaxYears(ticker, as_of, years, unreadable, _windows(years))


def _windows(years: list[TaxYear]) -> list[Window]:
    """Each run of `HISTORY_YEARS` consecutive readable fiscal years above the statutory floor
    that keeps a near-bound year (the windows a run could read; a gap in the years breaks one)."""
    out = []
    for i in range(len(years) - HISTORY_YEARS + 1):
        window = years[i : i + HISTORY_YEARS]
        labels = [y.fiscal_year for y in window]
        if labels != list(range(labels[0], labels[0] + HISTORY_YEARS)):
            continue
        if uses_statutory_tax(sum(y.pretax for y in window), sum(y.revenue for y in window)):
            continue
        kept = tax_years({y.fiscal_year: (y.pretax, y.tax) for y in window}).kept
        by_year = {y.fiscal_year: y for y in window}
        near = [y for y in kept if by_year[y].kind == "near_bound"]
        if not near:
            continue
        rest = [y for y in kept if y not in near]
        out.append(
            Window(
                years=tuple(labels),
                near=tuple(near),
                rate_today=_rate(by_year, kept),
                rate_without_near=_rate(by_year, rest) if rest else None,
            )
        )
    return out


def _rate(by_year: dict[int, TaxYear], kept: list[int]) -> float:
    return sum(by_year[y].tax for y in kept) / sum(by_year[y].pretax for y in kept)


def all_tax_years(
    conn: sqlite3.Connection, as_of: date, ticker: str | None = None
) -> Iterator[CompanyTaxYears]:
    rows = conn.execute("SELECT ticker, cik FROM companies ORDER BY ticker").fetchall()
    for name, cik in rows:
        if ticker is None or name == ticker:
            yield company_tax_years(conn, name, cik, as_of)


def lines(company: CompanyTaxYears) -> list[str]:
    """The report for one company: a header, then one line per year that is not plainly inside
    (a loss, outside, near a bound), then one per window that keeps a near-bound year."""
    median = company.median
    first = company.years[0].fiscal_year if company.years else None
    last = company.years[-1].fiscal_year if company.years else None
    head = (
        f"{company.ticker:5} FY{first}-FY{last}, {len(company.years)} years"
        + (f", median own rate {median:.1%}" if median is not None else ", no median")
        + ("  FLIP RISK" if company.flip_risk else "")
    )
    out = [head]
    if company.unreadable:
        out.append("      unreadable: " + ", ".join(f"FY{y}" for y in company.unreadable))
    for year in company.years:
        if year.kind == "inside":
            continue
        rate = year.rate
        gap = company.from_median(year)
        own = f"{rate:7.1%}" if rate is not None else "   loss"
        away = f", {gap * 100:+.1f} pts from the others' median" if gap is not None else ""
        out.append(f"      FY{year.fiscal_year} {own}  {year.kind}{away}")
    for w in company.windows:
        without = f"{w.rate_without_near:.1%}" if w.rate_without_near is not None else "-"
        out.append(
            f"      window FY{w.years[0]}-FY{w.years[-1]} keeps "
            + ", ".join(f"FY{y}" for y in w.near)
            + f" near a bound: {w.rate_today:.1%} today, {without} without it"
        )
    return out


def largest_gaps(
    companies: list[CompanyTaxYears], n: int = 10, prior: bool = False
) -> list[tuple[str, TaxYear, float]]:
    """The `n` profitable inside years furthest from their company's other years' median (with
    `prior`, its earlier years' median): candidates for the one-offs inside the bounds that #405's
    first gap says pass through (shown, never judged)."""
    gaps = []
    for company in companies:
        for year in company.years:
            if year.rate is None or not inside(year.rate):
                continue
            gap = company.from_prior_median(year) if prior else company.from_median(year)
            if gap is not None:
                gaps.append((company.ticker, year, gap))
    return sorted(gaps, key=lambda g: (-abs(g[2]), g[0], g[1].fiscal_year))[:n]


def closest_to_bound(
    companies: list[CompanyTaxYears], n: int = 5
) -> list[tuple[str, TaxYear, float]]:
    """The `n` profitable inside years closest to a bound, with their distance in fractions (how
    sharp the cut-off is on real filings, even when no year is within `NEAR_BOUND`)."""
    low, high = TAX_RATE_BOUNDS
    out = [
        (company.ticker, year, min(year.rate - low, high - year.rate))
        for company in companies
        for year in company.years
        if year.rate is not None and inside(year.rate)
    ]
    return sorted(out, key=lambda g: (g[2], g[0], g[1].fiscal_year))[:n]

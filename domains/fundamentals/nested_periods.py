"""A shorter period larger than the longer period it sits in, inside one filing (backlog #649).

A flow that cannot be negative in any part of a period only grows as the period gets longer: a
quarter's revenue can never be larger than the year to date or the year that contains it. When
one filing gives the shorter figure larger, one of the two carries the wrong period or the wrong
value: a full-year context on a quarter's figure, a year-to-date figure under a quarter's dates,
or a scale typo. XBRL US names the check DQC_0108 ("Fact Value Consistency Over Time"): inside
one filing, for the same concept and dimensions, a fact whose period lies inside a longer one is
not larger, on elements that cannot be negative. Warren keeps the SEC's companyfacts, which has
facts without dimensions only, so "same dimensions" holds by construction.

Only the items in NON_NEGATIVE_ITEMS are compared: mapped flows that cannot be negative in any
sub-period by their nature. Items that can be a loss or a benefit (operating or pretax income,
tax, net income, discontinued operations, a gain on paying off debt, other interest) are left
out, and so is `diluted_shares`, a weighted average, where a quarter's average can rightly
exceed the year's. When both figures are negative, the filing most likely entered the item with
its sign flipped (a cost as a negative, Caterpillar's 10-Q/A 0000018230-09-000331), and the pair
is compared by absolute value: the shorter's must not be larger than the longer's (backlog #653).
When only one side is negative, the pair is a sign question, not a period one, and is skipped;
the sign-flip check (backlog #280) catches it only when another filing gives the same period.
Two tags read here are net (`DepreciationAmortizationAndAccretionNet`, `InterestPaidNet`): a
quarter of either could in principle go negative, so a clash on one is read with that in mind:
there two negative figures need not be a flip (Q1 +5 and Q2 -20 give a half year of -15).

DQC_0108 allows a tolerance from the facts' `decimals`; companyfacts has none, so this has none
(every excess is listed, a small one in full dollars).

This only lists. It changes no figure, and no run reads it.
"""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

NON_NEGATIVE_ITEMS = (
    "revenue",
    "cost_of_revenue",
    "operating_expenses",
    "depreciation_amortization",
    "depreciation",
    "amortization_intangibles",
    "capex",
    "interest_expense",
    "interest_paid",
    "interest_paid_on_debt",
    "interest_capitalized",
    "finance_lease_interest",
)

# Reads a 10-Q's FY figures too, though the facts layer leaves them out (backlog #648): this check
# audits the pairs one filing gives as stored, whatever is read later (#649, #655).
QUERY = f"""
SELECT f.xbrl_concept, f.fiscal_year, f.fiscal_period, f.period_start, f.period_end, f.value,
       f.unit, f.accession_no, f.form, f.filed_at, c.canonical_name
FROM financial_facts f JOIN concepts c USING (xbrl_concept)
WHERE f.cik = ? AND f.filed_at <= ? AND c.period_type = 'duration'
  AND f.period_start IS NOT NULL
  AND c.canonical_name IN ({", ".join("?" for _ in NON_NEGATIVE_ITEMS)})
"""


@dataclass(frozen=True)
class Period:
    start: str
    end: str
    fiscal_year: int | None
    fiscal_period: str | None
    value: float

    def label(self) -> str:
        placed = (
            f"FY{self.fiscal_year} {self.fiscal_period}"
            if self.fiscal_year is not None and self.fiscal_period
            else "not placed"
        )
        return f"{self.start} to {self.end} ({placed})"


@dataclass(frozen=True)
class NestedClash:
    ticker: str
    canonical_name: str
    xbrl_concept: str
    unit: str
    accession_no: str
    form: str
    filed_at: str
    shorter: Period  # lies inside `longer`, and is larger (in size, when both are negative)
    longer: Period

    @property
    def both_negative(self) -> bool:
        """Both figures are below zero as filed, so they were compared by size (backlog #653)."""
        return self.shorter.value < 0 and self.longer.value < 0

    @property
    def multiple(self) -> float | None:
        """The shorter period's figure as a multiple of the longer's (None when that is zero)."""
        return self.shorter.value / self.longer.value if self.longer.value else None


def nested_period_clashes(
    conn: sqlite3.Connection, cik: str, as_of: date | str
) -> list[NestedClash]:
    """Every pair of facts one filing filed on or before `as_of` gives one tag and unit of a
    NON_NEGATIVE_ITEMS item, where the shorter period lies inside the longer, both figures are on
    the same side of zero (zero or above, or both below), and the shorter's is larger in size
    (module docstring). Sorted by item, filing date, accession and periods."""
    as_of = as_of.isoformat() if isinstance(as_of, date) else as_of
    company = conn.execute("SELECT ticker FROM companies WHERE cik = ?", (cik,)).fetchone()
    ticker = company[0] if company else cik
    groups: dict[tuple, list[sqlite3.Row]] = defaultdict(list)
    for row in conn.execute(QUERY, (cik, as_of, *NON_NEGATIVE_ITEMS)):
        key = (row["accession_no"], row["canonical_name"], row["xbrl_concept"], row["unit"])
        groups[key].append(row)
    found = []
    for (accession_no, name, concept, unit), rows in groups.items():
        for short in rows:
            for long in rows:
                if not _inside(short, long) or not _same_side(short["value"], long["value"]):
                    continue
                if abs(short["value"]) > abs(long["value"]):
                    found.append(
                        NestedClash(
                            ticker=ticker,
                            canonical_name=name,
                            xbrl_concept=concept,
                            unit=unit,
                            accession_no=accession_no,
                            form=short["form"],
                            filed_at=short["filed_at"],
                            shorter=_period(short),
                            longer=_period(long),
                        )
                    )
    found.sort(
        key=lambda c: (
            c.canonical_name,
            c.filed_at,
            c.accession_no,
            c.xbrl_concept,
            c.unit,
            c.longer.start,
            c.longer.end,
            c.shorter.start,
            c.shorter.end,
        )
    )
    return found


def _same_side(a: float, b: float) -> bool:
    """Both zero or above, or both below zero; a pair with one side below zero is the sign-flip
    check's (backlog #280)."""
    return (a < 0) == (b < 0)


def _inside(short: sqlite3.Row, long: sqlite3.Row) -> bool:
    """`short`'s period lies inside `long`'s and the two differ."""
    return (
        long["period_start"] <= short["period_start"]
        and short["period_end"] <= long["period_end"]
        and (short["period_start"], short["period_end"])
        != (long["period_start"], long["period_end"])
    )


def _period(row: sqlite3.Row) -> Period:
    return Period(
        start=row["period_start"],
        end=row["period_end"],
        fiscal_year=row["fiscal_year"],
        fiscal_period=row["fiscal_period"],
        value=row["value"],
    )
